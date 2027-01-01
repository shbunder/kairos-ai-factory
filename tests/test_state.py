"""Whether a session works, waits for a person or is quiet: one opened by hand, whose plugin says so, and one
Kairos started that somebody answers where the app shows it."""

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from conftest import AGENT, PATIENT, Floor, Hub, People, git, patient_plugin, until
from test_behind import bearer, theirs
from test_places import BOX, answer, begin, jobs, may_it, state

from kairos import asks, byhand, crew, tickets, tickets_claim, tickets_move, tickets_write
from kairos.floor import orchestrator, scene, shared
from kairos.floor import sessions as floor_sessions
from kairos.runner.agents import claude_window
from kairos.store import Row, Store, now
from kairos.who import OWNER, make_key, who_has

PLUGIN = Path(__file__).parents[1] / 'plugin'
REPO = 'github.com/someone/thing'


def tell(hub: Hub, what: str, **more: Any) -> bool:
    told = {'id': 'mine', 'state': what, 'repo': REPO, 'folder': '/code/thing', 'branch': 'main', **more}
    return hub.web.post('/api/agent/session', json=told, headers=hub.key('agent')).json()['ok']


def sees(store: Store, what: str, **more: Any) -> None:
    """The report of a runner."""
    one = {'id': 'mine', 'name': 'my work', 'state': what, 'waiting': '', 'repo': REPO}
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [one], **more})


# Opened by hand: what the hub makes of it


def test_one_opened_by_hand_says_itself_that_it_waits(hub: Hub, project: str) -> None:
    before = hub.store.count
    assert tell(hub, 'waiting', waiting='permission prompt')
    assert (project, 'sessions') in hub.store.news(before, 0)[1]  # an open page hears it at once
    (one,) = hub.web.get(f'/api/projects/{project}/sessions').json()
    assert (one['state'], one['waiting'], one['ours']) == ('waiting', 'permission prompt', 0)
    assert (one['folder'], one['branch']) == ('/code/thing', 'main')
    assert tell(hub, 'working')
    assert state(hub.store, 'mine') == 'working'
    assert tell(hub, 'ended')
    assert state(hub.store, 'mine') == 'ended'


def test_what_a_runner_saw_earlier_does_not_undo_it(hub: Hub, project: str) -> None:
    store = hub.store
    sees(store, 'working', looked=now())
    at = now() + 0.001
    assert tell(hub, 'waiting', waiting='permission prompt', at=at)
    sees(store, 'working', looked=at - 5)
    sees(store, 'working')  # a runner from before this does not say when it looked
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [], 'looked': at - 5})
    assert state(store, 'mine') == 'waiting'
    store.run('UPDATE sessions SET told_at = ?', now() - 60)
    sees(store, 'working', looked=now())
    assert state(store, 'mine') == 'working'
    sees(store, 'idle')
    assert state(store, 'mine') == 'idle'


def test_a_runner_says_later_which_machine_and_name_it_has(hub: Hub, project: str) -> None:
    tell(hub, 'working')
    sees(hub.store, 'working')
    one = shared.session(hub.store, 'mine')
    assert (one['machine'], one['name'], one['state']) == ('box', 'my work', 'working')


def test_older_news_comes_too_late(hub: Hub, project: str) -> None:
    at = now() - 10
    assert tell(hub, 'working', at=at)
    assert not tell(hub, 'waiting', at=at - 1)
    assert state(hub.store, 'mine') == 'working'
    assert tell(hub, 'idle', at=at + 9999)  # a clock that is ahead does not close the way
    assert tell(hub, 'working')
    assert tell(hub, 'idle', at=int(now()) + 1)  # a whole number is a number too


def test_it_says_nothing_of_sessions_the_board_does_not_show(hub: Hub, project: str) -> None:
    store = hub.store
    assert not tell(hub, 'working', repo='github.com/somebody/else')
    (ours,) = begin(store, 'T-1')
    assert not tell(hub, 'waiting', id=ours)
    assert [one['id'] for one in floor_sessions.sessions(store, OWNER)] == [ours]
    assert state(store, ours) == 'working'
    other = hub.key('agent', project='other')
    told = {'id': 'mine', 'state': 'working', 'repo': REPO}
    assert hub.web.post('/api/agent/session', json=told, headers=other).json() == {'ok': False}
    own = {'Authorization': f'Bearer {floor_sessions.new_key(store, "box", ours)}'}
    for key in (own, hub.key('machine')):
        assert hub.web.post('/api/agent/session', json=told, headers=key).status_code == 403
    assert (
        hub.web.post('/api/agent/session', json={**told, 'state': 'held'}, headers=other).status_code == 400
    )


def test_without_a_runner_one_that_fell_silent_gives_its_ticket_back(hub: Hub, project: str) -> None:
    store = hub.store
    tickets_write.add(store, OWNER, project, 'Work', key='T-1')
    tickets_claim.claim(store, AGENT, project, 'T-1', 'mine')
    tell(hub, 'working')
    assert shared.session(store, 'mine')['ticket'] == 'T-1'
    byhand.tidy(store)
    assert state(store, 'mine') == 'working'
    store.run('UPDATE sessions SET told_at = ?', now() - 3 * 3600)  # an afternoon away is not too long
    byhand.tidy(store)
    assert state(store, 'mine') == 'working'
    store.run('UPDATE sessions SET told_at = ?', now() - 2 * 86400)
    byhand.tidy(store)
    assert state(store, 'mine') == 'ended'
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_one_that_never_told_its_state_is_kept_by_its_ticket(people: People, project: str) -> None:
    """Such as with a plugin from before it did."""
    store = people.store
    people.invite('bob', thing='member')
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, project, 'Work', key=key)
    who = who_has(store, theirs(people, 'bob')) or OWNER
    tickets_claim.claim(store, who, project, 'T-1', 'mine')
    byhand.tidy(store)
    assert state(store, 'mine') == 'working'
    told = {'id': 'mine', 'state': 'working', 'repo': REPO}
    assert byhand.heard(store, who, told)
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    assert state(store, 'mine') == 'working'  # it says itself when it is over


def test_a_key_of_a_member_tells_only_of_their_own_sessions(people: People, project: str) -> None:
    store, web = people.store, people.web('nobody')
    people.invite('bob', thing='member')
    people.invite('carol', thing='member')
    people.invite('gus', thing='guest')

    def says(name: str, id: str, what: str = 'waiting') -> bool:
        told = {'id': id, 'state': what, 'repo': REPO}
        key = theirs(people, name) if name else make_key(store, 'agent', 'desk')
        return web.post('/api/agent/session', json=told, headers=bearer(key)).json()['ok']

    assert says('bob', 'his')
    one = shared.session(store, 'his')
    assert (one['state'], one['person']) == ('waiting', people.ids['bob'])
    sees(store, 'working')  # a machine of the owner's tells of this one
    tickets_write.add(store, OWNER, project, 'Work', key='T-1')
    tickets_claim.claim(store, AGENT, project, 'T-1', 'early')  # no machine told about that one
    assert says('', 'owners', 'working')
    for name, id in (
        ('carol', 'his'), ('bob', 'mine'), ('bob', 'early'), ('bob', 'owners'), ('gus', 'hers'),
    ):  # fmt: skip
        assert not says(name, id, 'ended' if id != 'hers' else 'working'), (name, id)
    assert state(store, 'his') == 'waiting'
    assert {state(store, id) for id in ('mine', 'owners')} == {'working'}
    crew.let_into(store, OWNER, people.ids['bob'], project, '')
    assert not says('bob', 'his', 'working')
    assert state(store, 'his') == 'ended'


# Opened by hand: what the plugin sends


class Hook:
    """The plugin's hook, run as Claude Code runs it. `lists`: what Claude's own list says now."""

    def __init__(self, folder: Path, address: str, key: str) -> None:
        self.folder, self.list = folder, folder.parent / 'list.json'
        # a copy, so that what this one starts is known by its path
        self.plugin = patient_plugin(folder.parent / 'plugin')
        bin = folder.parent / 'bin'
        bin.mkdir()
        (bin / 'claude').write_text(f'#!/bin/sh\ncat "{self.list}"\necho >> "{self.list}.looks"\n')
        (bin / 'claude').chmod(0o755)
        self.env = {**os.environ, 'PATH': f'{bin}:{os.environ["PATH"]}', 'CLAUDE_CODE_ENTRYPOINT': 'cli'}
        self.env |= {'CLAUDE_PLUGIN_OPTION_ADDRESS': address, 'CLAUDE_PLUGIN_OPTION_KEY': key}
        self.lists('busy')

    def lists(self, status: str, waits: str = '') -> None:
        """`status` empty: it is not in the list."""
        fresh = self.list.with_suffix('.new')
        one = {'sessionId': 'mine', 'status': status, 'waitingFor': waits}
        fresh.write_text(json.dumps([one] if status else []))
        fresh.replace(self.list)

    def slow_git(self, seconds: float) -> None:
        """From here on the plugin is as it ships, with its own limits, and git takes this long to answer."""
        shutil.copytree(PLUGIN / 'bin', self.plugin, dirs_exist_ok=True)
        slow = self.folder.parent / 'bin' / 'git'
        real = shutil.which('git')
        slow.write_text(
            f'#!{sys.executable}\nimport os, sys, time\n'
            f'time.sleep({seconds})\nos.execv({real!r}, [{real!r}, *sys.argv[1:]])\n'
        )
        slow.chmod(0o755)

    def looks(self) -> int:
        looked = Path(f'{self.list}.looks')
        return len(looked.read_text().splitlines()) if looked.exists() else 0

    def __call__(self, event: str, **more: Any) -> float:
        told = {'session_id': 'mine', 'cwd': str(self.folder), 'hook_event_name': event, **more}
        command = [sys.executable, str(self.plugin / 'state.py')]
        began = time.monotonic()
        done = subprocess.run(command, input=json.dumps(told), capture_output=True, text=True, env=self.env)
        assert (done.returncode, done.stdout, done.stderr) == (0, '', '')
        return time.monotonic() - began

    def beside(self) -> list[int]:
        """The programs it started that are still there."""
        all = subprocess.run(['ps', '-ww', '-eo', 'pid=,args='], capture_output=True, text=True).stdout
        return [int(line.split()[0]) for line in all.splitlines() if str(self.plugin) in line]

    def end(self) -> None:
        for pid in self.beside():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        until(lambda: not self.beside())


@pytest.fixture
def hook(address: str, store: Store, project: str, tmp_path: Path) -> Generator[Hook]:
    folder = tmp_path / 'checkout'
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'remote', 'add', 'origin', 'git@github.com:Someone/Thing.git')
    one = Hook(folder, address, make_key(store, 'agent', 'laptop'))
    yield one
    one.end()


def is_now(store: Store, what: str) -> Row:
    def there() -> Row | None:
        one = store.one("SELECT * FROM sessions WHERE id = 'mine'")
        return one if one and one['state'] == what else None

    return until(there)


def test_the_plugin_tells_what_a_session_does(hook: Hook, store: Store) -> None:
    hook('SessionStart')
    assert is_now(store, 'idle')['branch'] == 'main'
    hook('UserPromptSubmit', prompt='a secret')
    is_now(store, 'working')
    hook.lists('waiting', 'permission prompt')
    hook('PermissionRequest', tool_name='Bash', tool_input={'command': 'rm a secret'})
    assert is_now(store, 'waiting')['waiting'] == 'permission prompt'
    hook.lists('busy')  # somebody said yes, and it still runs: no hook tells that
    is_now(store, 'working')
    # The one that followed the prompt can have seen the question too. On a busy machine it says only after
    # the Stop below that the work goes on, as this list still says so; the hub then takes no older news.
    until(lambda: not hook.beside())
    hook('Stop', background_tasks=[{'id': 'b'}])
    time.sleep(0.3)
    assert state(store, 'mine') == 'working'
    hook('Stop', background_tasks=[], last_assistant_message='a secret')
    is_now(store, 'idle')
    hook('SessionEnd')
    one = is_now(store, 'ended')
    assert 'secret' not in json.dumps(one)


def test_a_question_that_is_still_open_stays(hook: Hook, store: Store) -> None:
    hook.lists('waiting', 'input needed')
    hook('PermissionRequest', tool_name='AskUserQuestion')
    assert is_now(store, 'waiting')['waiting'] == 'input needed'
    hook('UserPromptSubmit')  # something in the background was ready, while the question is open
    is_now(store, 'working')
    assert is_now(store, 'waiting')['waiting'] == 'input needed'
    hook.lists('idle')  # stopped with Escape
    is_now(store, 'idle')


def test_by_hand_one_of_two_questions_is_answered(hook: Hook, store: Store) -> None:
    hook.lists('waiting', 'permission prompt')
    hook('PermissionRequest', tool_name='Bash')
    hook('PermissionRequest', tool_name='Bash', agent_id='a')
    is_now(store, 'waiting')
    hook.lists('busy')  # for a moment, before it shows the next one
    is_now(store, 'working')
    hook.lists('waiting', 'permission prompt')
    is_now(store, 'waiting')


def test_one_that_is_cut_off_with_a_question_open_is_over(hook: Hook, store: Store) -> None:
    hook.lists('waiting', 'permission prompt')
    hook('PermissionRequest', tool_name='Bash')
    is_now(store, 'waiting')
    until(lambda: hook.looks() > 0)
    hook.lists('')
    is_now(store, 'ended')


def test_one_that_claude_never_lists_keeps_its_question(hook: Hook, store: Store) -> None:
    hook.lists('')
    hook('PermissionRequest', tool_name='Bash')
    is_now(store, 'waiting')
    until(lambda: hook.looks() > 0)
    time.sleep(1.5)
    assert (state(store, 'mine'), hook.looks()) == ('waiting', 1)


def test_nobody_looks_for_a_factory_that_does_not_want_to_hear(hook: Hook, store: Store) -> None:
    hook.lists('waiting', 'permission prompt')
    hook.env['CLAUDE_PLUGIN_OPTION_KEY'] = 'wrong'
    hook('PermissionRequest', tool_name='Bash')
    time.sleep(2)
    assert hook.looks() == 0


@pytest.mark.parametrize(
    ('address', 'sent'),
    [
        ('https://me:TOKEN@github.com/me/private.git', 'https://github.com/me/private.git'),
        ('https://TOKEN@github.com/me/private', 'https://github.com/me/private'),
        ('HTTPS://me:TO@KEN@github.com/me/private', 'HTTPS://github.com/me/private'),
        ('https://github.com/me/private.git?token=TOKEN', 'https://github.com/me/private.git'),
        ('git@github.com:me/private.git', 'github.com:me/private.git'),
        ('ssh://git@github.com/me/pri@vate.git', 'ssh://github.com/me/pri@vate.git'),
    ],
)
def test_no_key_in_the_address_of_a_repository_leaves_the_machine(
    hook: Hook, monkeypatch: pytest.MonkeyPatch, address: str, sent: str
) -> None:
    git(hook.folder, 'remote', 'set-url', 'origin', address)
    got: list[str] = []

    def both() -> bool:
        return all(
            any(one.startswith(path) for one in got) for path in ('/api/agent/session', '/api/agent/project')
        )

    class Listens(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            length = int(self.headers.get('Content-Length') or 0)
            got.append(unquote(self.path) + self.rfile.read(length).decode())
            self.send_response(404)
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *_: Any) -> None:
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Listens) as hub:
        threading.Thread(target=hub.serve_forever, daemon=True).start()
        hook.env['CLAUDE_PLUGIN_OPTION_ADDRESS'] = f'http://127.0.0.1:{hub.server_port}'
        hook('SessionStart')
        told = json.dumps({'session_id': 'mine', 'cwd': str(hook.folder)})
        subprocess.run([sys.executable, str(hook.plugin / 'start.py')], input=told, text=True, env=hook.env)
        # Not a count: the plugin sends its state again when the answer takes long, as on a busy machine.
        with contextlib.suppress(AssertionError):
            until(both)
        hub.shutdown()
    assert both(), f'Not both programs called: {got}'
    for one in got:
        assert 'KEN' not in one, f'The key was sent: {got}'
        assert sent in one, f'The address is not in it: {got}'


def test_the_plugin_never_holds_a_session_up(hook: Hook, store: Store) -> None:
    with socket.socket() as silent:  # takes the call and never answers
        silent.bind(('127.0.0.1', 0))
        silent.listen()
        hook.env['CLAUDE_PLUGIN_OPTION_ADDRESS'] = f'http://127.0.0.1:{silent.getsockname()[1]}'
        assert hook('PermissionRequest', tool_name='Bash') < 2
    hook.env['CLAUDE_PLUGIN_OPTION_ADDRESS'] = ''
    hook('Stop')


def test_a_session_is_on_the_board_when_git_is_slow(hook: Hook, store: Store, project: str) -> None:
    hook.slow_git(4)
    assert hook('UserPromptSubmit') < 4  # and the session does not wait for it
    one = is_now(store, 'working')
    assert (one['project'], one['branch'], one['folder']) == (project, 'main', str(hook.folder))
    assert 'mine' in {shown['id'] for shown in floor_sessions.sessions(store, OWNER, project)}


def test_a_slow_git_does_not_hold_up_the_start_of_a_session(hook: Hook) -> None:
    hook.slow_git(PATIENT)
    told = json.dumps({'session_id': 'mine', 'cwd': str(hook.folder)})
    began = time.monotonic()
    done = subprocess.run(
        [sys.executable, str(hook.plugin / 'start.py')],
        input=told, capture_output=True, text=True, env=hook.env,
    )  # fmt: skip
    assert time.monotonic() - began < 10  # git gets 3 seconds; the rest is for a busy machine
    assert (done.returncode, done.stdout, done.stderr) == (0, '', '')


def test_a_script_that_runs_claude_is_nobodys_session(hook: Hook, store: Store) -> None:
    hook.env['CLAUDE_CODE_ENTRYPOINT'] = 'sdk-cli'
    hook('UserPromptSubmit')
    time.sleep(0.5)
    assert store.all('SELECT id FROM sessions') == []


def test_every_hook_of_the_plugin_runs_beside_the_session() -> None:
    hooks = json.loads((PLUGIN / 'hooks/hooks.json').read_text())['hooks']
    ours = {
        e: h for e, all in hooks.items() for one in all for h in one['hooks'] if 'state.py' in h['command']
    }
    assert set(ours) == {
        'SessionStart', 'UserPromptSubmit', 'PermissionRequest', 'Stop', 'StopFailure', 'SessionEnd',
    }  # fmt: skip
    assert all(h['async'] and h['timeout'] <= 5 for h in ours.values())


# Started by Kairos


def test_with_two_questions_open_it_waits_until_both_are_answered(hub: Hub, project: str) -> None:
    store = hub.store
    (id,) = begin(store, 'T-1')
    first, key = may_it(hub, id)
    may_it(hub, id)
    answer(hub, id, 'Allow')
    assert state(store, id) == 'waiting'
    where = f'/api/hook/permission/{first["id"]}'
    assert hub.web.get(where, headers=key).json() == {'answer': 'Allow'}
    orchestrator.say(store, OWNER, id, 'And use blue')  # it hears this, and still cannot go on
    assert jobs(store) == [('say', id)]
    assert floor_sessions.heard(store, 'box', id, {'state': 'working'}) == 'waiting'
    assert shared.session(store, id)['waiting'] == 'May builder T-1 use Bash?'
    answer(hub, id, 'Allow')
    jobs(store)
    assert state(store, id) == 'working'


def test_a_question_that_was_taken_back_gives_the_place_back(hub: Hub, project: str) -> None:
    store = hub.store
    (id,) = begin(store, 'T-1')
    ask, _ = may_it(hub, id)
    assert floor_sessions.heard(store, 'box', id, {'state': 'working', 'settled': [ask['id']]}) == 'working'
    row = store.one('SELECT * FROM asks WHERE id = ?', ask['id']) or {}
    assert row['answer'] == asks.ELSEWHERE
    assert scene._room(store, 'box')[1] == 1
    ask, _ = may_it(hub, id)
    begin(store, 'T-2', 'T-3')
    answer(hub, id, 'Allow')
    assert state(store, id) == 'held'
    assert floor_sessions.heard(store, 'box', id, {'state': 'working', 'settled': [ask['id']]}) == 'working'


def test_a_question_taken_back_closes_only_that_question(hub: Hub, project: str) -> None:
    store = hub.store
    (id, other) = begin(store, 'T-1', 'T-2')
    own, key = may_it(hub, id)
    side, _ = may_it(hub, id)
    elsewhere, _ = may_it(hub, other)
    assert floor_sessions.heard(store, 'box', id, {'state': 'working'}) == 'waiting'
    news = {'state': 'working', 'settled': [own['id'], elsewhere['id']]}
    assert floor_sessions.heard(store, 'box', id, news) == 'waiting'
    assert shared.session(store, id)['waiting'] == 'May builder T-1 use Bash?'
    assert {one['id'] for one in asks.waiting(store, OWNER)} == {side['id'], elsewhere['id']}
    answer(hub, id, 'Allow')  # and the one that stayed takes its answer
    jobs(store)
    where = f'/api/hook/permission/{side["id"]}'
    assert hub.web.get(where, headers=key).json() == {'answer': 'Allow'}
    assert state(store, id) == 'working'


type Asking = Callable[[str, Path], tuple[subprocess.Popen[str], Row]]


@pytest.fixture
def asking(store: Store, address: str) -> Generator[Asking]:
    """The hook of a session that asks for a permission, and the question as the hub has it. A session has one
    key as long as its program runs: a new one would end that of a hook that still waits."""
    keys: dict[str, str] = {}
    hooks: list[subprocess.Popen[str]] = []

    def ask(id: str, notes: Path) -> tuple[subprocess.Popen[str], Row]:
        keys[id] = keys.get(id) or floor_sessions.new_key(store, 'box', id)
        one = _asking(store, address, keys[id], notes)
        hooks.append(one[0])
        return one

    yield ask
    for hook in hooks:
        hook.kill()
        hook.wait()


def _asking(store: Store, address: str, key: str, notes: Path) -> tuple[subprocess.Popen[str], Row]:
    before = {one['id'] for one in asks.waiting(store, OWNER)}
    told = {'hook_event_name': 'PermissionRequest', 'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}
    env = {**os.environ, 'KAIROS_ADDRESS': address, 'KAIROS_KEY': key}
    hook = subprocess.Popen(
        [sys.executable, '-m', 'kairos.runner.approve', str(notes)], text=True, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    assert hook.stdin
    hook.stdin.write(json.dumps(told))
    hook.stdin.close()
    hook.stdin = None
    until(lambda: any(one['id'] not in before for one in asks.waiting(store, OWNER)))
    return hook, next(one for one in asks.waiting(store, OWNER) if one['id'] not in before)


def noted(notes: Path) -> list[tuple[str, str]]:
    return [(one['hook_event_name'], one['ask']) for one in map(json.loads, notes.read_text().splitlines())]


def test_a_question_that_needs_no_answer_any_more_gives_claude_none(
    store: Store, asking: Asking, project: str, tmp_path: Path
) -> None:
    (id,) = begin(store, 'T-1')
    hook, ask = asking(id, tmp_path / 'notes')
    floor_sessions.heard(store, 'box', id, {'state': 'working', 'settled': [ask['id']]})
    assert (hook.communicate(timeout=15)[0], hook.returncode) == ('', 0)
    assert noted(tmp_path / 'notes') == [
        (claude_window.ASKED, ask['id']),
        (claude_window.ANSWERED, ask['id']),
    ]


def test_each_question_tells_what_became_of_it(
    store: Store, asking: Asking, project: str, tmp_path: Path
) -> None:
    """Claude ends the hook of a question it wants no answer to any more."""
    (id,) = begin(store, 'T-1')
    said_no, first = asking(id, tmp_path / 'first')
    allowed, second = asking(id, tmp_path / 'second')
    said_no.terminate()
    assert (said_no.communicate(timeout=15)[0], said_no.returncode) == ('', 0)
    assert noted(tmp_path / 'first') == [
        (claude_window.ASKED, first['id']),
        (claude_window.WITHDRAWN, first['id']),
    ]
    asks.answer(store, OWNER, first['id'], 'Deny')
    asks.answer(store, OWNER, second['id'], 'Allow')
    jobs(store)
    assert '"allow"' in allowed.communicate(timeout=15)[0]
    assert noted(tmp_path / 'second') == [
        (claude_window.ASKED, second['id']),
        (claude_window.ANSWERED, second['id']),
    ]


@pytest.mark.usefixtures('asked_before')
def test_a_question_taken_back_after_the_turn_ends_the_session(hub: Hub, project: str) -> None:
    store = hub.store
    (id,) = begin(store, 'T-1')
    first, _ = may_it(hub, id)
    second, _ = may_it(hub, id)
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn'}) == 'waiting'
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn', 'settled': [first['id']]}) == 'waiting'
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn', 'settled': [second['id']]}) == 'closing'
    assert floor_sessions.heard(store, 'box', id, {'state': 'idle'}) == 'ended'


@pytest.mark.usefixtures('asked_before')
def test_one_that_was_allowed_just_before_it_was_taken_back(hub: Hub, project: str) -> None:
    store = hub.store
    (id,) = begin(store, 'T-1')
    ask, _ = may_it(hub, id)
    floor_sessions.heard(store, 'box', id, {'state': 'turn'})
    answer(hub, id, 'Allow')
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn', 'settled': [ask['id']]}) == 'closing'


@pytest.mark.parametrize('when', ['', 'at once', 'late'])
def test_hidden_a_question_of_a_part_that_was_stopped_is_closed(go: Callable[..., Floor], when: str) -> None:
    here = go()
    store = here.store
    tickets_write.add(store, OWNER, 'thing', f'please stop a part {when}', key='T-1', state='ready')
    id = floor_sessions.start(store, OWNER, 'thing', 'T-1')['id']
    # Not for `waiting`: the session only passes through it, and a busy machine looks too late.
    until(lambda: store.all('SELECT 1 FROM asks'))
    here.reaches(id, 'ended')
    (ask,) = store.all('SELECT answer FROM asks')
    assert ask['answer'] == asks.ELSEWHERE
    assert tickets.get(store, 'thing', 'T-1')['session'] is None
    assert 'stopped a part' in here.lines(id)


def test_hidden_the_other_question_stays_open(go: Callable[..., Floor]) -> None:
    here = go()
    store = here.store
    text = 'please stop a part, one of two'
    tickets_write.add(store, OWNER, 'thing', text, key='T-1', state='ready')
    id = floor_sessions.start(store, OWNER, 'thing', 'T-1')['id']
    until(lambda: len(store.all('SELECT 1 FROM asks WHERE answered IS NOT NULL')) == 1)
    until(lambda: 'stopped a part' in here.lines(id))
    (ask,) = asks.waiting(store, OWNER)
    assert (ask['advice'], state(store, id)) == ('rm', 'waiting')
    asks.answer(store, OWNER, ask['id'], 'Allow')
    here.reaches(id, 'ended')
