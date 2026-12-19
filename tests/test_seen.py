"""A session its owner also sees in the Claude app: what stands between the runner and the window."""

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from kairos.runner.agents import Order
from kairos.runner.agents import claude_seen as seen
from kairos.runner.agents.claude_code import ClaudeCode


def order(tmp_path: Path, **more: object) -> Order:
    return Order(
        '1234567890', 'builder T-1', 'builder', 'text', tmp_path, tmp_path, 'http://h', 'k', {}, {}, **more
    )  # type: ignore[arg-type]


def test_a_shown_session_is_the_ordinary_program_with_the_same_guards(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv('CLAUDE_CODE_SOMETHING', 'left behind')
    agent = ClaudeCode()
    monkeypatch.setattr(agent, 'shows', lambda: True)
    given = agent.command(replace(order(tmp_path, show=True), name='Thing - Builder - T-1'))
    assert given[1:] == [
        '-I',
        '-m',
        'kairos.runner.agents.claude_seen',
        'kairos-12345678',
        str(tmp_path),
        str(tmp_path),
    ]
    start = (tmp_path / 'start.sh').read_text()
    assert "--remote-control 'Thing - Builder - T-1'" in start and '--print' not in start
    assert '"disableBypassPermissionsMode": "disable"' in start and 'dangerously' not in start
    assert 'kairos.runner.approve' in start and 'export CLAUDE_CODE_SOMETHING' not in start
    assert (tmp_path / 'start.sh').stat().st_mode & 0o077 == 0  # it holds the session's key


def test_without_a_window_to_run_in_it_stays_hidden(tmp_path: Path, monkeypatch) -> None:
    agent = ClaudeCode()
    monkeypatch.setattr(agent, 'shows', lambda: False)
    assert agent.command(order(tmp_path, show=True))[:2] == ['claude', '--print']
    monkeypatch.setattr(agent, 'shows', lambda: True)
    assert agent.command(order(tmp_path))[:2] == ['claude', '--print']


def test_the_start_forgets_what_a_surrounding_session_left(tmp_path: Path) -> None:
    start = tmp_path / 'start.sh'
    start.write_text(
        seen.script({'KEPT': "it's here"}, ['sh', '-c', 'echo "$KEPT|$CLAUDE_X|$ANTHROPIC_API_KEY"'])
    )
    env = {'PATH': '/usr/bin:/bin', 'CLAUDE_X': 'a', 'ANTHROPIC_API_KEY': 'b'}
    assert (
        subprocess.run(['sh', str(start)], capture_output=True, text=True, env=env).stdout == "it's here||\n"
    )


def test_the_question_about_the_folder_is_answered_with_yes_only_when_yes_is_chosen() -> None:
    asks = ' Quick safety check\n ❯ No, exit\n   Yes, I trust this folder\n enter to confirm'
    assert seen.trust_step(asks) == 'Down'
    assert seen.trust_step(asks.replace('❯ No', '  No').replace('   Yes', ' ❯ Yes')) == 'Enter'
    assert seen.trust_step('❯ \n auto mode on') is None


def test_only_what_claude_itself_said_goes_to_the_runner() -> None:
    line = {
        'type': 'assistant',
        'isSidechain': False,
        'message': {'content': [{'type': 'text', 'text': 'Hi'}]},
    }
    assert ClaudeCode().read(seen.said(json.dumps(line)) or '').lines == [{'kind': 'said', 'text': 'Hi'}]
    assert seen.said(json.dumps({**line, 'isSidechain': True})) is None
    assert seen.said(json.dumps({**line, 'type': 'user'})) is None
    assert seen.said('half a li') is None


def test_a_turn_ends_after_everything_said_in_it_and_old_words_are_not_told_twice(tmp_path: Path) -> None:
    talk = tmp_path / 'talk.jsonl'
    line = {'type': 'assistant', 'uuid': 'a', 'message': {'content': [{'type': 'text', 'text': 'One'}]}}
    window = seen.Window('w', tmp_path, told='')
    assert window.heard() == []
    hook = [
        sys.executable,
        '-m',
        'kairos.runner.agents.claude_seen',
        '--note',
        str(tmp_path / 'events.jsonl'),
    ]
    told = json.dumps({'hook_event_name': 'SessionStart', 'transcript_path': str(talk)}, indent=1)
    subprocess.run(hook, input=told, text=True, check=True)
    talk.write_text(json.dumps(line) + '\n' + json.dumps(line)[:20])  # the second is still being written
    assert [json.loads(x)['type'] for x in window.heard()] == ['assistant']
    talk.write_text(json.dumps(line) + '\n' + json.dumps(line) + '\n')
    waits = {'hook_event_name': 'Stop', 'transcript_path': str(talk), 'background_tasks': [{'id': 'b1'}]}
    subprocess.run(hook, input=json.dumps(waits), text=True, check=True)
    assert [json.loads(x)['type'] for x in window.heard()] == ['assistant']  # it goes on by itself
    talk.write_text(talk.read_text() + json.dumps(line) + '\n')
    subprocess.run(
        hook,
        input=json.dumps({'hook_event_name': 'Stop', 'transcript_path': str(talk)}),
        text=True,
        check=True,
    )
    assert [json.loads(x)['type'] for x in window.heard()] == ['assistant', 'result']
    again = seen.Window('w', tmp_path, told='a')  # it opens again later, for the same conversation
    subprocess.run(hook, input=told, text=True, check=True)
    assert again.heard() == []


def test_the_address_in_the_app_is_told_once_and_again_when_it_changes(tmp_path: Path) -> None:
    talk, events = tmp_path / 'talk.jsonl', tmp_path / 'events.jsonl'

    def status(url: str) -> str:
        return json.dumps({'type': 'system', 'subtype': 'bridge_status', 'url': url}) + '\n'

    def told(window: seen.Window) -> list[tuple[str, str]]:
        heard = [ClaudeCode().read(line) for line in window.heard()]
        return [(h.address, h.seen_as) for h in heard if h.address]

    name = json.dumps({'type': 'custom-title', 'customTitle': 'Thing - Builder - T-1'}) + '\n'
    talk.write_text(name + status('https://app/one'))
    window = seen.Window('w', tmp_path)
    events.write_text(json.dumps({'hook_event_name': 'SessionStart', 'transcript_path': str(talk)}) + '\n')
    assert told(window) == [('https://app/one', 'Thing - Builder - T-1')]
    talk.write_text(talk.read_text() + name + status('https://app/one'))
    assert told(window) == []
    # It wakes up in a new window. What it said is not told twice, but where it is now is.
    again = seen.Window('w', tmp_path)
    talk.write_text(talk.read_text() + status('https://app/two'))
    events.write_text(events.read_text() * 2)
    assert told(again) == [('https://app/two', 'Thing - Builder - T-1')]
