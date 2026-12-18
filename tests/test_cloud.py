"""A session in Claude's cloud: started, read, spoken to and stopped by a runner, with no key of the hub."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git, until

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.runner.agents import Order, claude_cloud
from kairos.runner.agents.claude_cloud import ClaudeCloud, turn
from kairos.store import Row, Store
from kairos.who import OWNER, Who

tmux = pytest.mark.skipif(shutil.which('tmux') is None, reason='the cloud is reached through tmux')


def builder_in_the_cloud(store: Store, runs: str = 'claude-cloud') -> None:
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, 'runs': runs} if one['id'] == 'builder' else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})


@pytest.fixture
def cloud(go: Callable[..., Floor], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Floor:
    monkeypatch.setattr(ClaudeCloud, 'look', 0.2)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    it = go(agents=('claude-code', 'claude-cloud'))
    builder_in_the_cloud(it.store)
    return it


@tmux
def test_a_ticket_is_built_in_the_cloud(cloud: Floor, repo: Path, tmp_path: Path) -> None:
    tickets.add(cloud.store, OWNER, 'thing', 'Make it blue', key='T-1')
    id = floor.start(cloud.store, OWNER, 'thing', 'T-1')['id']
    one = cloud.reaches(id, 'ended')
    assert one['said'].startswith('cloud heard:') and 'Make it blue' in one['said']
    assert (one['address'], one['seen_as']) == ('https://claude.ai/code/session_01Fake', 'Make it blue')
    lines = cloud.lines(id)
    assert 'I begin' in lines and 'No response requested.' not in lines
    arrived = git(repo, 'rev-parse', 'story/T-1')
    assert any(arrived[:7] in line and 'story/T-1' in line for line in lines)
    # The folder on this machine has it too: the next role works on from there.
    assert git(cloud.root / 'thing' / 'work' / 'story--T-1', 'rev-parse', 'HEAD') == arrived

    seen = cloud.started()[0]
    assert seen['args'][seen['args'].index('--permission-mode') + 1] == 'auto'
    told = seen['args'][seen['args'].index('--cloud') + 1]
    assert 'push to story/T-1 on origin' in told and 'Open no pull request' in told
    assert not [a for a in seen['args'] if 'dangerously' in a or 'bypass' in a]
    assert not [name for name in seen['env'] if name.startswith('KAIROS') or name == 'ANTHROPIC_API_KEY']
    assert list((tmp_path / 'home').rglob('*.jsonl')) == []  # the copies it read are gone

    floor.say(cloud.store, OWNER, id, 'One more coat')
    until(lambda: cloud.session(id)['said'] == 'cloud heard: One more coat')
    cloud.reaches(id, 'ended')
    assert cloud.lines(id).count('I begin') == 2  # what was told before is not told again


@tmux
def test_a_cloud_that_refuses_is_told_on_the_ticket(cloud: Floor) -> None:
    tickets.add(cloud.store, OWNER, 'thing', 'please refuse', key='T-1')
    id = floor.start(cloud.store, OWNER, 'thing', 'T-1')['id']
    assert 'no access to this repository' in cloud.reaches(id, 'failed')['waiting']


@tmux
def test_stop_reaches_the_cloud(cloud: Floor, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ClaudeCloud, 'look', 60.0)
    tickets.add(cloud.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(cloud.store, OWNER, 'thing', 'T-1')['id']
    until(lambda: cloud.session(id)['address'])
    floor.stop(cloud.store, OWNER, id)
    cloud.reaches(id, 'ended')
    assert cloud.started()[-1]['args'][:3] == ['-p', '--cloud', 'session_01Fake']
    assert any('Nothing can force it' in line for line in cloud.lines(id))


def test_a_machine_offers_the_cloud_only_when_its_owner_says_so(go: Callable[..., Floor]) -> None:
    it = go()
    builder_in_the_cloud(it.store)
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    with pytest.raises(Refused, match='No machine with claude-cloud is on'):
        floor.start(it.store, OWNER, 'thing', 'T-1')


def test_only_the_owner_says_which_coding_agent_an_agent_runs(store: Store, project: str) -> None:
    agents = projects.get(store, project)['settings']['agents']
    moved = [{**one, 'runs': 'claude-cloud'} for one in agents]
    with pytest.raises(Refused):
        projects.update(store, Who('agent', 'a laptop'), project, settings={'agents': moved})
    with pytest.raises(Refused, match='coding agent'):
        projects.update(
            store, OWNER, project, settings={'agents': [{**one, 'runs': 'a b'} for one in agents]}
        )


@pytest.mark.parametrize('more', [{'permission_mode': 'manual'}, {'role': 'orchestrator'}])
def test_what_the_cloud_cannot_do_is_refused_before_it_starts(tmp_path: Path, more: Row) -> None:
    given = {'role': 'builder', **more}
    order = Order('1', 'x', given.pop('role'), 'text', tmp_path, tmp_path, 'http://h', 'k', {}, {}, **given)
    with pytest.raises(Refused):
        ClaudeCloud().command(order)


# The conversation, as a copy of it shows it


def user(text: str, **more: object) -> Row:
    return {'type': 'user', 'uuid': text, 'message': {'content': text}, **more}


def claude(text: str, stop: str, **more: object) -> Row:
    content = [{'type': 'text', 'text': text}]
    return {
        'type': 'assistant',
        'uuid': text,
        'message': {'content': content, 'stop_reason': stop, **more},
    }


MADE_UP = claude('No response requested.', 'stop_sequence', model='<synthetic>')
CUT = user(f'{claude_cloud.COPIED} Application state may have changed.', isMeta=True)
RESULT = {
    'type': 'user',
    'uuid': 'r',
    'message': {'content': [{'type': 'tool_result', 'content': 'not in this copy'}]},
}


def over(*lines: Row, sent: tuple[str, ...] = ('Go',)) -> bool:
    return turn([json.dumps(line) for line in lines], list(sent))[1]


def test_a_turn_is_over_when_claude_ended_it_and_not_where_the_copy_was_cut() -> None:
    assert over(user('Go'), claude('Done', 'end_turn'), CUT, user('<command-name>/export</command-name>'))
    assert not over(user('Go'), claude('Wait', 'tool_use'), RESULT, MADE_UP, CUT)
    assert not over(user('Go'), CUT)
    assert over(user('Go'), claude('Wait', 'tool_use'), user('[Request interrupted by user]'))


def test_words_that_did_not_arrive_yet_keep_the_turn_open() -> None:
    first = (user('Go'), claude('Done', 'end_turn'))
    assert not over(*first, sent=('Go', 'More'))
    assert not over(*first, sent=('Go', 'Go'))
    queued = {'type': 'attachment', 'uuid': 'q', 'attachment': {'type': 'queued_command', 'prompt': 'More'}}
    assert not over(*first, queued, sent=('Go', 'More'))
    assert over(*first, queued, claude('Done more', 'end_turn'), sent=('Go', 'More'))
