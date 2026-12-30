"""The runners' calls: what a machine takes, reports and answers, and the hooks of a session."""

import asyncio
import json
import time
import unicodedata
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, Request

from kairos import asks, landed, projects
from kairos.door import Door
from kairos.errors import Refused
from kairos.floor import commands, shared
from kairos.floor import finished as floor_finished
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import sessions as floor_sessions
from kairos.hub_common import LONGEST_ASK, Json, _runner
from kairos.store import Row, Store, now
from kairos.who import Who

ANSWER_WAIT = 20.0  # seconds one call for the owner's answer stays open; the session then asks again


class Takes:
    """Per machine, the one call for work that counts. A runner that starts (hello) or asks again gives up the
    calls before it: one still open would take a job and answer nowhere, and the job would wait for the next
    offer (KAI-64)."""

    def __init__(self) -> None:
        self._newest: dict[str, str] = {}

    def begin(self, name: str) -> Callable[[], bool]:
        """A new call of the machine: what it returns says whether that call still counts."""
        call = self._newest[name] = uuid.uuid4().hex
        return lambda: self._newest.get(name) == call

    def give_up(self, name: str) -> None:
        self._newest.pop(name, None)


def _stamp(told: Json) -> float | None:
    """The stamp of a take a runner leaves (`left`), or None when it leaves none. Any other value is refused:
    it must never read as a job that was done."""
    if 'left' not in told:
        return None
    if isinstance(told['left'], bool) or not isinstance(told['left'], (int, float)):
        raise Refused('A job a runner leaves names the time it was taken.', 400)
    return float(told['left'])


def _commands_held(told: dict[str, Any]) -> list[str] | None:
    """The ids of the commands a runner holds, sent with its take (`commands`), or None when it sends none: a
    take of an older runner says nothing of them. Anything else is refused."""
    if 'commands' not in told:
        return None
    held = told['commands']
    if type(held) is not list or not all(type(one) is str for one in held):
        raise Refused('The commands a runner holds are a list of job ids.', 400)
    return held


def _over_route(hub: FastAPI, takes: Takes, known: Any) -> None:
    """A runner that is over takes no more work: its open call for work gives up now."""

    @hub.post('/api/runner/over')
    def over(name: str = known) -> Row:
        takes.give_up(name)
        return {'ok': True}


def _runner_routes(hub: FastAPI, store: Store, door: Door) -> None:
    known = _runner(door)
    takes = Takes()

    def check(name: str = known) -> str:
        floor_machines.check_version(store, name)
        return name

    machine = Depends(check)
    _over_route(hub, takes, known)

    @hub.post('/api/runner/hello')
    def hello(told: Json, name: str = known) -> Row:
        floor_machines.check_version(store, name, told)
        takes.give_up(name)  # a runner that starts: the calls of the one before it give up
        floor_sessions.hello(store, name, told)
        return {'name': name}

    @hub.post('/api/runner/report')
    def report(told: Json, name: str = known) -> Row:
        floor_machines.check_version(store, name, told)
        floor_sessions.report(store, name, told)
        return {
            'repos': _repos(store),
            'words': floor_machines.ask_words(store, name),
            'busy': floor_sessions.busy(store, name),  # what an install on this machine waits for
        }

    @hub.post('/api/runner/take')
    async def take(
        request: Request, told: Annotated[dict[str, Any] | None, Body()] = None, name: str = machine
    ) -> list[Row]:
        """Waits up to twenty seconds for work, so a job starts at once without asking all the time. Only the
        newest call of a machine gets work: an older one gives up (see `Takes`). `commands`: the commands the
        runner holds; a take without it holds none known, so no command taken before is offered again."""
        until = time.monotonic() + 20
        mine = takes.begin(name)
        held = _commands_held(told or {})
        while mine():  # looks again at least once a second: a newer call of the machine gives this one up
            after = store.count
            await asyncio.to_thread(door.who, request)  # its key may have ended while it waited
            jobs = await asyncio.to_thread(floor_jobs.take, store, name, mine, held)
            if jobs or store.over or time.monotonic() > until or not mine():
                return jobs
            await asyncio.to_thread(store.wait, after, min(1.0, max(0.1, until - time.monotonic())))
        return []

    @hub.post('/api/runner/jobs/{id}')
    def finished(id: str, told: Json, name: str = machine) -> Row:
        reason = str(told.get('reason') or '')
        left = _stamp(told)  # a runner over before the job would start: the stamp of the take it leaves
        result = commands.checked(told.get('result'))  # a command's outcome, when it ran
        floor_jobs.finished(
            store,
            name,
            id,
            str(told.get('error', '')),
            told.get('away') is True,
            reason,
            left,
            result=result,
            server=commands.looked(told.get('server')),  # a runner before KAI-382 says none
        )
        return {'ok': True}

    @hub.post('/api/runner/sessions/{id}')
    def heard(id: str, told: Json, name: str = machine) -> Row:
        return {'state': floor_sessions.heard(store, name, id, told)}

    @hub.post('/api/runner/sessions/{id}/key')
    def session_key(id: str, name: str = machine) -> Row:
        return {'key': floor_sessions.new_key(store, name, id)}


def _hook_routes(hub: FastAPI, store: Store, door: Door) -> None:
    @hub.post('/api/hook/permission')
    def ask(told: Json, request: Request) -> Row:
        """Claude Code asks whether a session may do something. Only the owner says yes."""
        who = door.who(request)
        if who.session is None:
            raise Refused('Only a session Kairos started asks this way.', 403)
        return {'id': _permission_ask(store, who, told)['id']}

    @hub.get('/api/hook/permission/{id}')
    async def answer(id: str, request: Request) -> Row:
        """Waits a while (ANSWER_WAIT) for the owner's answer. The session asks again until there is one."""
        until = time.monotonic() + ANSWER_WAIT
        while True:
            after = store.count
            who = await asyncio.to_thread(door.who, request)  # its key may have ended while it waited
            row = asks.get(store, id)
            if who.session is None or row['session'] != who.session:
                raise Refused('That is not your question.', 403)
            who.may_add(row['project'])  # nor is it allowed anything once somebody behind it left
            held = shared.session(store, who.session)['state'] == 'held'  # there is no place for it yet
            if (row['answered'] is not None and not held) or store.over or time.monotonic() > until:
                settled = row['answer'] == asks.ELSEWHERE and not row['answered_by']
                if row['answered'] is not None and not held:
                    floor_sessions.handed(
                        store, row
                    )  # from now on the answer is the program's, not words for it
                return {'answer': None if held else row['answer'], **({'settled': True} if settled else {})}
            await asyncio.to_thread(store.wait, after, max(0.1, until - time.monotonic()))


def _repos(store: Store) -> list[Row]:
    """What a runner needs to know of each project. `closed`: branches whose tickets are finished, of which it
    may remove a folder. `finished`: those it may remove whole, on the server too (floor/finished.py)."""
    out = []
    for row in store.all("SELECT id FROM projects WHERE archived = 0 AND repo != ''"):
        project = projects.get(store, row['id'])
        closed, whole = floor_finished.for_machines(store, row['id'])
        listed = project['settings']['branches']
        if listed:  # its folder goes once all of its work is on main, not on where tickets start (KAI-208)
            closed = [
                name
                for name in closed
                if landed.is_on(store, row['id'], {'branch': name}, project['settings']['branch'])
            ]
        out.append(
            {
                'id': project['id'],
                'repo': project['repo'],
                'branch': project['settings']['branch'],
                'branches': listed,
                'closed': closed,
                'finished': whole,
            }
        )
    return out


def _shown(given: Row) -> tuple[str, list[str]]:
    """Everything a session wants to do, in words the owner can read. What is not shown cannot be allowed."""
    parts = [str(given['command'])] if 'command' in given else []
    for name, value in given.items():
        if name != 'command':
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            parts.append(f'{name}: {text}')
    # A character that shows nothing, or turns the text around, is written out.
    whole = ''.join(
        c if c in '\n\t' or unicodedata.category(c)[0] != 'C' else f'\\u{ord(c):04x}'
        for c in '\n\n'.join(parts)
    )
    if len(whole) <= LONGEST_ASK:
        return whole, ['Allow', 'Deny']
    said = f'This is too long to show: {len(whole)} characters. So it cannot be allowed here. It begins with:'
    return f'{said}\n\n{whole[:2000]}', ['Deny']


def _permission_ask(store: Store, who: Who, told: Row) -> Row:
    one = shared.session(store, who.session or '')
    tool, given = str(told.get('tool_name', 'a tool')), told.get('tool_input') or {}
    detail, options = _shown(given)
    question = f'May {one["name"]} use {tool}?'
    with store.change():
        ask = asks.add(
            store, who, one['project'], question, detail, options, one['ticket'],
            'permission',
        )  # fmt: skip
        if shared.session(store, one['id'])['state'] != 'held':
            store.set('sessions', {'id': one['id']}, state='waiting', waiting=question, updated=now())
    store.tell(one['project'], 'sessions')
    return ask
