"""The page's API: the routes that the web page and a signed-in person use."""

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from kairos import (
    __version__,
    asks,
    bring,
    byhand,
    changeover,
    clock,
    crew,
    decisions,
    docs,
    history,
    pace,
    projects,
    push,
    schedule,
    screens,
    shares,
    summary,
    tickets,
    tickets_move,
    tickets_write,
    timeline,
)
from kairos.door import COOKIE, STAYS, Door
from kairos.errors import Refused, missing
from kairos.floor import board as floor_board
from kairos.floor import cards, ceilings, groups, orchestrator, rules, scene, shared, yes
from kairos.floor import commands as floor_commands
from kairos.floor import finished as floor_finished
from kairos.floor import handout as floor_handout
from kairos.floor import machines as floor_machines
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.floor import standstill as floor_standstill
from kairos.floor import words as floor_words
from kairos.given import only
from kairos.hub_common import TEXT, Json, _may_hear, _owner, _person
from kairos.settings import Settings
from kairos.store import Row, Store, now
from kairos.who import Who, end_key, key_for, keys_of

NEWS_WAIT = 15.0  # seconds without a change after which an open page is told that the hub is still here


def _door_routes(hub: FastAPI, door: Door, settings: Settings) -> None:
    person = _person(door)

    @hub.get('/api/health')
    def health() -> Row:
        # The version says the commit it runs (build_version.py): `make deploy-dev` checks it.
        return {'ok': True, 'version': __version__}

    @hub.post('/api/sign-in')
    def sign_in(told: Json, request: Request) -> JSONResponse:
        answer = JSONResponse({'ok': True})
        secure = request.headers.get('x-forwarded-proto', request.url.scheme) == 'https'
        key = only(told, {'key': str}).get('key', '')
        answer.set_cookie(
            COOKIE, door.sign_in(key), max_age=STAYS, httponly=True, samesite='strict',
            secure=secure,
        )  # fmt: skip
        return answer

    @hub.post('/api/sign-out')
    def sign_out() -> JSONResponse:
        answer = JSONResponse({'ok': True})
        answer.delete_cookie(COOKIE)
        return answer

    @hub.get('/api/keys')
    def keys(who: Who = person) -> list[Row]:
        return keys_of(door.store, who)

    @hub.post('/api/keys')
    def new_key(told: Json, who: Who = person) -> Row:
        given = only(told, {'kind': str, 'name': str, 'project': str})
        key = key_for(
            door.store, who, given.get('kind', ''), given.get('name', ''), given.get('project') or None
        )
        door.store.tell('', 'keys')
        return {'key': key, 'address': settings.address}

    @hub.delete('/api/keys/{id}')
    def ends(id: str, who: Who = person) -> Row:
        ended = end_key(door.store, who, id)
        if ended and ended['kind'] == 'machine':
            floor_sessions.leave(door.store, ended['name'])
        door.store.tell('', 'keys')
        return {'ended': 1 if ended else 0}


def _people_routes(hub: FastAPI, store: Store, door: Door, settings: Settings) -> None:
    owner = _owner(door)

    @hub.get('/api/people')
    def everybody(who: Who = owner) -> Row:
        """`can_come`: without Cloudflare Access in front, only the owner's key signs anybody in."""
        return {'people': crew.invited(store, who), 'can_come': settings.access}

    @hub.post('/api/people')
    def invite(told: Json, who: Who = owner) -> Row:
        given = only(told, {'address': str, 'name': str})
        return crew.invite(store, who, given.get('address', ''), given.get('name', ''), settings.owner_email)

    @hub.put('/api/people/{id}/projects/{project}')
    def let_into(id: str, project: str, told: Json, who: Who = owner) -> Row:
        crew.let_into(store, who, id, project, only(told, {'role': str}).get('role', ''))
        return {'ok': True}

    @hub.delete('/api/people/{id}')
    def let_go(id: str, who: Who = owner) -> Row:
        crew.let_go(store, who, id)
        return {'ok': True}


def _share_routes(hub: FastAPI, store: Store, door: Door) -> None:
    """The owner's pie: the share of each project (see shares.py)."""
    owner = _owner(door)

    @hub.put('/api/shares')
    def divide(told: Json, who: Who = owner) -> Row:
        shares.divide(store, who, only(told, {'shares': dict}).get('shares'))
        return {'shares': floor_handout.report(store)}

    @hub.put('/api/outside-places')
    def outside_places(told: Json, who: Who = owner) -> Row:
        """How many sessions a place outside the machines takes at once."""
        return {'places': scene.set_outside_room(store, who, only(told, {'places': int}).get('places'))}


def _changeover_routes(hub: FastAPI, store: Store, door: Door) -> None:
    """The change-over of a project to phases of steps: the table the owner sees, the switch on it, and its
    undo (changeover.py)."""
    owner = _owner(door)

    @hub.get('/api/projects/{project}/changeover')
    def changeover_table(project: str, who: Who = owner) -> Row:
        """What the change-over of the project would be now, state by state, with its digest."""
        return changeover.table(store, project)

    @hub.post('/api/projects/{project}/changeover')
    def changeover_do(project: str, told: Json, who: Who = owner) -> Row:
        """The owner switches the project on the table it was shown (`shown`: its digest), or takes it back
        (`do`: switch or undo)."""
        given = only(told, {'do': str, 'shown': str})
        if given.get('do') == 'undo':
            return changeover.undo(store, who, project)
        if given.get('do') == 'switch':
            return changeover.switch(store, who, project, given.get('shown', ''))
        raise Refused('do is switch or undo.')


def _command_routes(hub: FastAPI, store: Store, door: Door) -> None:
    """The owner's commands of a project: run once, and what they gave (floor/commands.py)."""
    owner, person = _owner(door), _person(door)

    @hub.post('/api/projects/{project}/commands')
    def run_command(project: str, told: Json, who: Who = owner) -> Row:
        """The owner runs a command of the project once, on a machine that takes it (floor/commands.py)."""
        given = only(told, {'command': str, 'minutes': int, 'tickets': str, 'branches': str})
        return floor_commands.ask(
            store, project, given.get('command', ''), given.get('minutes'), given.get('tickets', ''),
            given.get('branches', ''),
        )  # fmt: skip

    @hub.get('/api/projects/{project}/commands')
    def commands_run(project: str, who: Who = owner) -> list[Row]:
        """What the commands of a project gave, newest first. Only the owner sees them."""
        return floor_commands.listed(store, project)

    @hub.get('/api/projects/{project}/branches/removed')
    def removed_branches(project: str, who: Who = person) -> list[Row]:
        return floor_finished.removed(store, who, project)

    @hub.get('/api/projects/{project}/commands/waited')
    def commands_waited(project: str, who: Who = owner) -> list[Row]:
        """For each command of a phase: its runs, how many tickets waited at once, how many runs failed."""
        return groups.counted(store, project)


def _project_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/overview')
    def overview(who: Who = person) -> Row:
        kept = floor_commands.kept_by_machine(store, who)  # the hours command lines keep on each machine
        machines = [
            {**one, 'kept': kept.get(one['id'], [])} for one in floor_machines.machines_for(store, who)
        ]
        return {
            'me': {'owner': who.owner, 'name': who.name, 'id': who.people[0] if who.people else ''},
            'projects': [
                {
                    **p,
                    'team': crew.team(store, p),
                    'role': who.roles.get(p['id'], 'owner'),
                    'week': decisions.week(store, p['id']),
                    'glance': pace.glance(store, p['id']),
                    'yesterday': summary.counted(store, p['id']) if who.owner else None,
                    'given': summary.given(store, p['id']) if who.owner else [],
                    'reserve_gap': rules.reserve_gap(store, p['settings']) if who.owner else '',
                    # Told once when it stands still for half an hour, and why (KAI-362): for the owner.
                    'standstill': floor_standstill.current(store, p['id']) if who.owner else None,
                    'held_by_off': floor_standstill.held_by_off(store, p['id'], machines),
                }
                for p in projects.overview(store, who)
            ],
            'asks': [
                {
                    **a,
                    'yours': asks.may_answer(store, who, a),
                    'owners': asks.owners_alone(a),
                    'named': yes.named(store, a['asked']) if a['asked'] else '',  # whom a step asks
                    'chat': who.owner,
                }
                for a in cards.waiting(store, who)
            ],
            'on_its_way': [{**a, 'on_its_way': True} for a in orchestrator.on_its_way(store, who)],
            'shares': floor_handout.report(store) if who.owner else [],  # the owner's pie, with what each got
            'machines': machines,
            'outside_places': scene.outside_room(store),  # sessions at once outside the machines (scene.py)
            'plans': floor_machines.plans_of(
                machines
            ),  # the Claude plans, each once, with the machines that use it
            'version': __version__,
            # Open ones, and the last that finished: each listed short, its page has the rest (sessions.py).
            'sessions': floor_sessions.sessions(
                store, who, ended=floor_sessions.LISTED_ENDED, since=now() - floor_sessions.LISTED_SINCE
            ),
            'at': now(),
        }

    @hub.post('/api/projects')
    def create(told: Json, who: Who = owner) -> Row:
        made = projects.create(store, who, **only(told, projects.NEW))
        asks.tell_sign_ins(store)
        return made

    @hub.patch('/api/projects/{project}')
    def update(project: str, told: Json, who: Who = owner) -> Row:
        changed = projects.update(store, who, project, **only(told, projects.CHANGE))
        asks.tell_sign_ins(store)
        ceilings.tell_ceilings(store)  # a raised number takes its questions away at once
        return changed

    @hub.get('/api/projects/{project}/activity')
    def activity(project: str, who: Who = person, before: int = 0) -> list[Row]:
        who.may_use(project)
        return store.all(
            'SELECT * FROM activity WHERE project = ? AND (? = 0 OR id < ?) ORDER BY id DESC LIMIT 100',
            project,
            before,
            before,
        )

    @hub.get('/api/search')
    def search(words: str, project: str = '', who: Who = person) -> list[Row]:
        """What Kairos's field finds: the pages a project made, and its tickets and documents."""
        return [*screens.find(store, who, words, project), *docs.search(store, who, words, project)]

    @hub.get('/api/news')
    async def news(request: Request, who: Who = person) -> StreamingResponse:
        """Tells an open page which version is here, and what to fetch again. Never the data itself.
        The id of each is how far the news is with it: what was read before that may be old."""

        async def stream() -> AsyncGenerator[str]:
            after = store.count
            yield f'event: open\ndata: {json.dumps({"version": hub.state.version})}\nid: {after}\n\n'
            while not (store.over or await request.is_disconnected()):
                after, topics = await asyncio.to_thread(store.news, after, NEWS_WAIT)
                try:  # they may have been taken out of a project, or let go, while this page was open
                    now_is = await asyncio.to_thread(door.who, request)
                except Refused:
                    return
                theirs = [(project, topic) for project, topic in topics if _may_hear(now_is, project)]
                yield f'data: {json.dumps(theirs)}\nid: {after}\n\n' if theirs else ': still here\n\n'

        return StreamingResponse(
            stream(),
            media_type='text/event-stream',
            headers={'X-Accel-Buffering': 'no', 'Cache-Control': 'no-store'},
        )


def _ticket_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)
    base = '/api/projects/{project}/tickets'

    @hub.get(base)
    def board(project: str, who: Who = person) -> list[Row]:
        return floor_board.board(store, who, project, drawn=True)

    @hub.post(base)
    def add(project: str, told: Json, who: Who = person) -> Row:
        return tickets_write.add(store, who, project, **{'title': '', **only(told, tickets.NEW)})

    @hub.get(base + '/{key}')
    def one(project: str, key: str, who: Who = person) -> Row:
        return floor_board.ticket(store, who, project, key)

    @hub.patch(base + '/{key}')
    def edit(project: str, key: str, told: Json, who: Who = person) -> Row:
        return tickets_write.edit(store, who, project, key, **only(told, tickets.CHANGE))

    @hub.post(base + '/{key}/move')
    def move(project: str, key: str, told: Json, who: Who = person) -> Row:
        given = only(told, {'state': str, 'why': str, 'before': str})
        with store.change():
            if given.get('state'):
                tickets_move.move(store, who, project, key, given['state'], given.get('why', ''))
            if 'before' in told:  # null puts it last
                tickets_write.place(store, who, project, key, given.get('before'))
        return floor_board.ticket(store, who, project, key)

    @hub.post(base + '/{key}/comment')
    def comment(project: str, key: str, told: Json, who: Who = person) -> Row:
        tickets_write.comment(store, who, project, key, only(told, TEXT).get('text', ''))
        return floor_board.ticket(store, who, project, key)

    @hub.post(base + '/{key}/start')
    def start(project: str, key: str, told: Json, who: Who = person) -> Row:
        return floor_sessions.start(
            store, who, project, key, **only(told, {'role': str, 'machine': str, 'words': str})
        )


def _ask_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)

    @hub.post('/api/asks/{id}')
    def answer(id: str, told: Json, who: Who = person) -> Row:
        """The first valid answer wins, and it wakes exactly the session that asked. Where nobody can hear it,
        nothing is kept, and the question stays open with the reason."""
        ask = orchestrator.answer_card(store, who, id, only(told, {'answer': str}).get('answer', ''))
        if ask['kind'] == 'permission':
            floor_place.let_on(store, shared.session(store, ask['session'])['machine'])
        return ask

    @hub.post('/api/asks/{id}/away')
    def put_away(id: str, who: Who = person) -> Row:
        orchestrator.put_away(store, who, id)
        return {'ok': True}


def _push_routes(hub: FastAPI, store: Store, door: Door) -> None:
    """The owner's devices that turned the switch on: see push.py. Only the owner's browser has a switch."""
    owner = _owner(door)
    # The page's worker is found at the root, not under web/: the page's own files are loaded by version.
    worker = Path(__file__).parent / 'sw.js'

    @hub.get('/sw.js', include_in_schema=False)
    def page_worker() -> FileResponse:
        """The page's worker: it shows the notices that push sends, and caches nothing."""
        return FileResponse(worker, media_type='text/javascript', headers={'Cache-Control': 'no-cache'})

    @hub.get('/api/push/key')
    def key(who: Who = owner) -> Row:
        return {'key': push.public_key(store)}

    @hub.post('/api/push/devices')
    def turn_on(told: Json, who: Who = owner) -> Row:
        given = only(told, {'endpoint': str})
        keys = told.get('keys')
        if type(keys) is not dict:
            raise Refused('A device gives its keys with its address.')
        return push.subscribe(
            store, given.get('endpoint', ''), str(keys.get('p256dh', '')), str(keys.get('auth', ''))
        )

    @hub.post('/api/push/devices/off')
    def turn_off(told: Json, who: Who = owner) -> Row:
        push.unsubscribe(store, only(told, {'endpoint': str}).get('endpoint', ''))
        return {'ok': True}

    @hub.get('/api/push/devices/held')
    def is_held(endpoint: str = '', who: Who = owner) -> Row:
        return {'on': push.held(store, endpoint)}


def _decision_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/decisions')
    def every(project: str, who: Who = person, before: float = 0) -> list[Row]:
        return decisions.every(store, who, project, before)

    @hub.post('/api/decisions/{id}/overturn')
    def overturn(id: str, told: Json, who: Who = owner) -> Row:
        one = decisions.overturn(store, who, id, only(told, {'instead': str}).get('instead', ''))
        orchestrator.tell_overturned(store)
        return one

    @hub.get('/api/projects/{project}/history')
    def days(project: str, who: Who = person, show: str = history.ALL, before: str = '') -> Row:
        return history.days(store, who, project, show, before)

    @hub.get('/api/projects/{project}/at-work')
    def at_work(project: str, who: Who = person) -> Row:
        return timeline.at_work(store, who, project)

    @hub.get('/api/projects/{project}/finished')
    def finished(project: str, who: Who = person, days: int = history.WALL) -> Row:
        return history.wall(store, who, project, days)

    @hub.get('/api/projects/{project}/history/{day}')
    def one_day(project: str, day: str, who: Who = person, show: str = history.ALL) -> Row:
        return history.one_day(store, who, project, day, show)


def _document_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)
    base = '/api/projects/{project}/docs'

    @hub.get(base)
    def tree(project: str, who: Who = person) -> list[Row]:
        return docs.tree(store, who, project)

    @hub.get(base + '/{path:path}')
    def one(project: str, path: str, who: Who = person) -> Row:
        return {**docs.get(store, who, project, path), 'history': docs.history(store, who, project, path)}

    @hub.get('/api/projects/{project}/doc-versions/{version}/{path:path}')
    def old(project: str, version: int, path: str, who: Who = person) -> Row:
        """One version of a document, with its text: the list of `history` has none."""
        return docs.version(store, who, project, path, version)

    @hub.get('/api/projects/{project}/doc-name')
    def name(project: str, path: str = '', who: Who = person) -> Row:
        """Whether a new document may have this path. Not under `docs/`, where every word is a document.
        `path` may be missing: who may come in is answered first, then that '' is no name."""
        docs.may_save(store, who, project, path)
        return {'ok': True}

    @hub.put(base + '/{path:path}')
    def save(project: str, path: str, told: Json, who: Who = person) -> Row:
        given = only(told, {'body': str, 'title': str, 'version': int})
        return docs.save(store, who, project, path, **{'body': '', **given})

    @hub.delete(base + '/{path:path}')
    def remove(project: str, path: str, who: Who = owner) -> Row:
        docs.remove(store, who, project, path)
        return {'ok': True}


def _removed_screen_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/removed-screens')
    def removed(project: str, who: Who = person) -> list[Row]:
        return screens.removed(store, who, project)

    @hub.post('/api/projects/{project}/removed-screens/{id}')
    def bring_back(project: str, id: str, who: Who = owner) -> Row:
        return screens.bring_back(store, who, project, id)


def _screen_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/screens')
    def all(project: str, who: Who = person) -> list[Row]:
        return screens.every(store, who, project)

    @hub.get('/api/projects/{project}/screens/{id}')
    def one(project: str, id: str, who: Who = person) -> Row:
        return screens.get(store, who, project, id)

    # The order of the pages, and a page of a finished ticket put back: both are one page's change, so that
    # two people who change them at once lose nothing.
    @hub.post('/api/projects/{project}/screens/{id}/move')
    def move(project: str, id: str, body: Json, who: Who = person) -> Row:
        screens.move(store, who, project, id, str(body.get('before') or ''))
        return {'ok': True}

    @hub.post('/api/projects/{project}/screens/{id}/stays')
    def stays(project: str, id: str, body: Json, who: Who = person) -> Row:
        screens.keep(store, who, project, id, bool(body.get('stays')))
        return {'ok': True}

    @hub.delete('/api/projects/{project}/screens/{id}')
    def remove(project: str, id: str, who: Who = owner) -> Row:
        screens.remove(store, who, project, id)
        return {'ok': True}

    @hub.post('/api/projects/{project}/screens/{id}/entries')
    def add_entry(project: str, id: str, body: Json, who: Who = person) -> Row:
        return {'id': screens.put_entry(store, who, project, id, body)}

    # an entry's id may hold slashes, such as a link's address (KAI-140)
    @hub.delete('/api/projects/{project}/screens/{id}/entries/{entry:path}')
    def remove_entry(project: str, id: str, entry: str, who: Who = owner) -> Row:
        screens.remove_entry(store, who, project, id, entry)
        return {'ok': True}

    @hub.post('/api/projects/{project}/files')
    def upload(project: str, file: Annotated[UploadFile, File()], who: Who = person) -> Row:
        data = file.file.read(bring.LARGEST + 1)
        return {'id': bring.picture(store, who, project, file.filename or '', file.content_type or '', data)}

    @hub.get('/api/files/{id}')
    def download(id: str, who: Who = person) -> FileResponse:
        row = bring.picture_file(store, who, id)
        headers = {'Cache-Control': 'private, max-age=86400'}
        return FileResponse(store.files / row['id'], media_type=row['type'], headers=headers)


def _agent_routes(hub: FastAPI, store: Store, door: Door) -> None:
    """For programs beside a Claude session: the plugin's start and the files it sends."""

    @hub.get('/api/agent/project')
    def project(repo: str, request: Request) -> Row:
        who = door.program(request)
        found = projects.by_repo(store, repo)
        if found is None or (who.bound and not who.sees(found['id'])):
            raise missing('A project with that repository')
        who.may_use(found['id'])
        return {k: found[k] for k in ('id', 'name', 'about')}

    @hub.post('/api/agent/session')
    def state(told: Json, request: Request) -> Row:
        return {'ok': byhand.heard(store, door.program(request), told)}

    @hub.get('/api/agent/key')
    def fits(request: Request) -> Row:
        """May this key stay on a machine, for the sessions opened there by hand? With the owner's, every
        session would answer for the owner; one of a session ends with it."""
        who = door.program(request)
        if who.kind != 'agent' or who.session:
            raise Refused('It must be a key for Claude Code, made under Settings, Connect a computer.', 403)
        return {'project': who.project}

    @hub.post('/api/agent/bring/{word}')
    def take(word: str, told: Json) -> Row:
        return bring.take(store, bring.who_brings(store, word), told)

    @hub.post('/api/agent/bring/{word}/picture')
    def picture(word: str, file: Annotated[UploadFile, File()]) -> Row:
        who = bring.who_brings(store, word)
        data = file.file.read(bring.LARGEST + 1)
        kind = file.content_type or ''
        return {'id': bring.picture(store, who, who.project or '', file.filename or '', kind, data)}


def _pace_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)

    @hub.get('/api/projects/{project}/pace')
    def pace_of(project: str, who: Who = person) -> Row:
        """How fast the work goes, from the board's activity (see pace.py). Whoever may see the board."""
        who.may_use(project)
        return pace.flow(store, project)


def _floor_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/time')
    def time_per_week(project: str, who: Who = person) -> list[Row]:
        who.may_use(project)
        return clock.weeks(store, project)

    @hub.get('/api/projects/{project}/sessions')
    def all(project: str, who: Who = person) -> list[Row]:
        return floor_sessions.sessions(store, who, project)

    @hub.get('/api/projects/{project}/roles/{id}')
    def role(project: str, id: str, who: Who = person) -> Row:
        return floor_words.role(store, who, project, id)

    @hub.get('/api/sessions/{id}')
    def one(id: str, who: Who = person) -> Row:
        return floor_sessions.one_session(store, who, id)

    @hub.post('/api/sessions/{id}/say')
    def say(id: str, told: Json, who: Who = person) -> Row:
        orchestrator.say(store, who, id, only(told, TEXT).get('text', ''))
        return {'ok': True}

    @hub.post('/api/sessions/{id}/stop')
    def stop(id: str, who: Who = person) -> Row:
        floor_sessions.stop(store, who, id)
        return {'ok': True}

    @hub.get('/api/projects/{project}/branches')
    def branches(project: str, who: Who = person) -> list[Row]:
        return floor_machines.branches(store, who, project)

    @hub.get('/api/projects/{project}/thread')
    def thread(project: str, who: Who = owner) -> Row:
        return orchestrator.conversation(store, who, project)

    @hub.post('/api/projects/{project}/thread')
    def talk(project: str, told: Json, who: Who = owner) -> Row:
        orchestrator.talk(store, who, project, only(told, TEXT).get('text', ''))
        return {'ok': True}


def _retry_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)

    @hub.post('/api/sessions/{id}/retry')
    def retry(id: str, who: Who = person) -> Row:
        return floor_sessions.retry(store, who, id)


def _schedule_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)
    base = '/api/projects/{project}/schedule'

    @hub.get(base)
    def every(project: str, who: Who = person) -> Row:
        return schedule.every(store, who, project)

    @hub.post(base)
    def add(project: str, told: Json, who: Who = owner) -> Row:
        return schedule.add(store, who, project, only(told, schedule.SHAPE))

    @hub.patch(base + '/{id}')
    def change(project: str, id: str, told: Json, who: Who = owner) -> Row:
        return schedule.change(store, who, project, id, only(told, schedule.SHAPE))

    @hub.delete(base + '/{id}')
    def remove(project: str, id: str, who: Who = owner) -> Row:
        schedule.remove(store, who, project, id)
        return {'ok': True}

    @hub.post(base + '/{id}/again')
    def again(project: str, id: str, who: Who = owner) -> Row:
        return schedule.again(store, who, project, id)
