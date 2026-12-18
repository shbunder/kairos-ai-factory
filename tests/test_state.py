"""Whether a session works, waits for a person or is quiet: one opened by hand, whose plugin says so, and one
Kairos started that somebody answers where the app shows it."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import AGENT, Hub, git, until
from test_lost_and_late import Lingers
from test_places import BOX, answer, begin, jobs, may_it, state

from kairos import byhand, floor, tickets
from kairos.runner.agents import Heard, Order, claude_seen
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.session import Running
from kairos.store import Row, Store, now
from kairos.who import OWNER, make_key

PLUGIN = Path(__file__).parents[1] / 'plugin'
REPO = 'github.com/someone/thing'


def tell(hub: Hub, what: str, **more: Any) -> bool:
    told = {'id': 'mine', 'state': what, 'repo': REPO, 'folder': '/code/thing', 'branch': 'main', **more}
    return hub.web.post('/api/agent/session', json=told, headers=hub.key('agent')).json()['ok']


def sees(store: Store, what: str, **more: Any) -> None:
    """The report of a runner."""
    one = {'id': 'mine', 'name': 'my work', 'state': what, 'waiting': '', 'repo': REPO}
    floor.report(store, 'box', {**BOX, 'sessions': [one], **more})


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
    floor.report(store, 'box', {**BOX, 'sessions': [], 'looked': at - 5})
    assert state(store, 'mine') == 'waiting'
    store.run('UPDATE sessions SET told_at = ?', now() - 60)
    sees(store, 'working', looked=now())
    assert state(store, 'mine') == 'working'
    sees(store, 'idle')
    assert state(store, 'mine') == 'idle'


def test_a_runner_says_later_which_machine_and_name_it_has(hub: Hub, project: str) -> None:
    tell(hub, 'working')
    sees(hub.store, 'working')
    one = floor.session(hub.store, 'mine')
    assert (one['machine'], one['name'], one['state']) == ('box', 'my work', 'working')


def test_older_news_comes_too_late(hub: Hub, project: str) -> None:
    at = now() - 10
    assert tell(hub, 'working', at=at)
    assert not tell(hub, 'waiting', at=at - 1)
    assert state(hub.store, 'mine') == 'working'
    assert tell(hub, 'idle', at=at + 9999)  # a clock that is ahead does not close the way
    assert tell(hub, 'working')


def test_it_says_nothing_of_sessions_the_board_does_not_show(hub: Hub, project: str) -> None:
    store = hub.store
    assert not tell(hub, 'working', repo='github.com/somebody/else')
    (ours,) = begin(store, 'T-1')
    assert not tell(hub, 'waiting', id=ours)
    assert [one['id'] for one in floor.sessions(store, OWNER)] == [ours]
    assert state(store, ours) == 'working'
    other = hub.key('agent', project='other')
    told = {'id': 'mine', 'state': 'working', 'repo': REPO}
    assert hub.web.post('/api/agent/session', json=told, headers=other).json() == {'ok': False}
    own = {'Authorization': f'Bearer {floor.new_key(store, "box", ours)}'}
    for key in (own, hub.key('machine')):
        assert hub.web.post('/api/agent/session', json=told, headers=key).status_code == 403
    assert (
        hub.web.post('/api/agent/session', json={**told, 'state': 'held'}, headers=other).status_code == 400
    )


def test_without_a_runner_one_that_fell_silent_gives_its_ticket_back(hub: Hub, project: str) -> None:
    store = hub.store
    tickets.add(store, OWNER, project, 'Work', key='T-1')
    tickets.claim(store, AGENT, project, 'T-1', 'mine')
    tell(hub, 'working')
    assert floor.session(store, 'mine')['ticket'] == 'T-1'
    byhand.tidy(store)
    assert state(store, 'mine') == 'working'
    store.run('UPDATE sessions SET told_at = ?', now() - 2 * 86400)
    byhand.tidy(store)
    assert state(store, 'mine') == 'ended'
    assert tickets.get(store, project, 'T-1')['session'] is None


# Opened by hand: what the plugin sends


class Hook:
    """The plugin's hook, run as Claude Code runs it. `lists`: what Claude's own list says now."""

    def __init__(self, folder: Path, address: str, key: str) -> None:
        self.folder, self.list = folder, folder.parent / 'list.json'
        bin = folder.parent / 'bin'
        bin.mkdir()
        (bin / 'claude').write_text(f'#!/bin/sh\ncat "{self.list}"\n')
        (bin / 'claude').chmod(0o755)
        self.env = {**os.environ, 'PATH': f'{bin}:{os.environ["PATH"]}', 'CLAUDE_CODE_ENTRYPOINT': 'cli'}
        self.env |= {'CLAUDE_PLUGIN_OPTION_ADDRESS': address, 'CLAUDE_PLUGIN_OPTION_KEY': key}
        self.lists('busy')

    def lists(self, status: str, waits: str = '') -> None:
        fresh = self.list.with_suffix('.new')
        fresh.write_text(json.dumps([{'sessionId': 'mine', 'status': status, 'waitingFor': waits}]))
        fresh.replace(self.list)

    def __call__(self, event: str, **more: Any) -> float:
        told = {'session_id': 'mine', 'cwd': str(self.folder), 'hook_event_name': event, **more}
        command = [sys.executable, str(PLUGIN / 'bin/state.py')]
        began = time.monotonic()
        done = subprocess.run(command, input=json.dumps(told), capture_output=True, text=True, env=self.env)
        assert (done.returncode, done.stdout, done.stderr) == (0, '', '')
        return time.monotonic() - began


@pytest.fixture
def hook(address: str, store: Store, project: str, tmp_path: Path) -> Hook:
    folder = tmp_path / 'checkout'
    folder.mkdir()
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'remote', 'add', 'origin', 'git@github.com:Someone/Thing.git')
    return Hook(folder, address, make_key(store, 'agent', 'laptop'))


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


def test_the_plugin_never_holds_a_session_up(hook: Hook, store: Store) -> None:
    with socket.socket() as silent:  # takes the call and never answers
        silent.bind(('127.0.0.1', 0))
        silent.listen()
        hook.env['CLAUDE_PLUGIN_OPTION_ADDRESS'] = f'http://127.0.0.1:{silent.getsockname()[1]}'
        assert hook('PermissionRequest', tool_name='Bash') < 2
    hook.env['CLAUDE_PLUGIN_OPTION_ADDRESS'] = ''
    hook('Stop')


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
    floor.say(store, OWNER, id, 'And use blue')  # it hears this, and still cannot go on
    assert jobs(store) == [('say', id)]
    assert floor.heard(store, 'box', id, {'state': 'working'}) == 'waiting'
    assert floor.session(store, id)['waiting'] == 'May builder T-1 use Bash?'
    answer(hub, id, 'Allow')
    jobs(store)
    assert state(store, id) == 'working'


def test_an_answer_where_the_app_shows_it_gives_the_place_back(hub: Hub, project: str) -> None:
    store = hub.store
    (id,) = begin(store, 'T-1')
    ask, _ = may_it(hub, id)
    assert floor.heard(store, 'box', id, {'state': 'working', 'settled': 0}) == 'working'
    row = store.one('SELECT * FROM asks WHERE id = ?', ask['id']) or {}
    assert row['answer'] == 'It was answered where the session is shown'
    assert floor._room(store, 'box')[1] == 1
    may_it(hub, id)
    begin(store, 'T-2', 'T-3')
    answer(hub, id, 'Allow')
    assert state(store, id) == 'held'
    assert floor.heard(store, 'box', id, {'state': 'working', 'settled': 0}) == 'working'


def test_a_question_asked_meanwhile_stays_open(hub: Hub, project: str) -> None:
    (id,) = begin(hub.store, 'T-1')
    may_it(hub, id)
    assert floor.heard(hub.store, 'box', id, {'state': 'working'}) == 'waiting'  # somebody typed something
    assert floor.heard(hub.store, 'box', id, {'state': 'working', 'settled': 5}) == 'waiting'
    assert floor.session(hub.store, id)['waiting'] == 'May builder T-1 use Bash?'


def test_what_was_answered_in_the_window_is_no_answer_to_claude(
    store: Store, address: str, project: str
) -> None:
    (id,) = begin(store, 'T-1')
    told = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}})
    env = {**os.environ, 'KAIROS_ADDRESS': address, 'KAIROS_KEY': floor.new_key(store, 'box', id)}
    hook = subprocess.Popen(
        [sys.executable, '-m', 'kairos.runner.approve'], text=True, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    assert hook.stdin
    hook.stdin.write(told)
    hook.stdin.close()
    hook.stdin = None
    until(lambda: state(store, id) == 'waiting')
    floor.heard(store, 'box', id, {'state': 'working', 'settled': 0})
    assert (hook.communicate(timeout=15)[0], hook.returncode) == ('', 0)


def test_the_window_tells_what_no_hook_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = {'now': 'busy'}
    monkeypatch.setattr(claude_seen, 'status', lambda _: said['now'])
    monkeypatch.setattr(claude_seen, 'LISTED', {True: 0.0, False: 0.0})
    window = claude_seen.Window('w', tmp_path)

    def hears(event: str = '', listed: str = '', **more: Any) -> list[str]:
        said['now'] = listed or said['now']
        if event:
            with (tmp_path / 'events.jsonl').open('a') as file:
                file.write(json.dumps({'hook_event_name': event, 'session_id': 's', **more}) + '\n')
        out = [ClaudeCode().read(line) for line in window.heard()]
        return ['over' if one.turn_over else {True: 'works', False: 'stopped'}[one.at_work] for one in out]

    assert hears('UserPromptSubmit', 'idle') == ['works']  # the list is a moment behind
    assert hears(listed='busy') == []
    assert hears('PermissionRequest') == []
    assert hears(listed='waiting') == []
    assert hears(listed='busy') == ['works']  # somebody said yes in the window
    assert hears('PermissionRequest', 'waiting') == []
    assert hears('UserPromptSubmit') == []  # another part of it was ready; the question is still open
    assert hears(listed='') == []  # it cannot be told now
    assert hears('Stop', 'idle') == ['works', 'over']
    assert hears() == []
    assert hears('UserPromptSubmit', 'busy') == ['works']
    assert hears(listed='idle') == []
    assert hears() == ['stopped']  # with Escape
    assert hears('UserPromptSubmit', 'busy') == ['works']
    assert hears('Stop', 'idle', background_tasks=[{'id': 'b'}]) == []
    assert [*hears(), *hears()] == []


class Window(Lingers):
    """One that somebody stops, and then speaks to, where its app shows it."""

    def command(self, order: object) -> list[str]:
        told = 'print("stopped", flush=True); print("spoken to", flush=True); print("turn", flush=True)'
        return [sys.executable, '-c', f'import sys; sys.stdin.readline(); {told}; sys.stdin.read()']

    def read(self, line: str) -> Heard:
        here = {'stopped': False, 'spoken to': True}.get(line.strip())
        return (
            Heard(at_work=here, settled=0 if here else time.time())
            if here is not None
            else super().read(line)
        )


def test_somebody_who_answers_at_once_is_not_missed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_seen, 'status', lambda _: 'waiting')
    turn = claude_seen.Turn()
    turn.event({'hook_event_name': 'PermissionRequest'})
    assert turn.look() == []
    monkeypatch.setattr(claude_seen, 'status', lambda _: 'busy')
    assert json.loads(turn.look()[0])['at_work']


def test_the_runner_passes_it_on(tmp_path: Path) -> None:
    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return ''

    order = Order('s', 'n', 'builder', 'text', tmp_path, tmp_path, 'http://127.0.0.1:9', 'k', {}, {})
    running = Running(Window(), order, tell)  # type: ignore[arg-type]
    running.say('Go')
    try:
        until(lambda: told and told[-1].get('state') == 'turn')  # the stopped turn does not count any more
        assert [one['state'] for one in told] == ['working', 'waiting', 'working', 'turn']
        assert 0 <= told[1]['settled'] < 60
        assert 'settled' not in told[2]  # words are no answer to what it asks
    finally:
        running.stop()
