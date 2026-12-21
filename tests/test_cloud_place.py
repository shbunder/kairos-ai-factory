"""Claude's cloud is a place an agent runs, through a machine that offers it. Each machine says, for each of
its programs, whether it works outside the machine and what that place is called. The hub keeps that, checks
its types and sizes, and never starts the orchestrator in such a place. No real cloud session starts here."""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.runner import config
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.run import Runner
from kairos.store import Store
from kairos.who import OWNER

PLACE = "Claude's cloud"
WHERE = {
    'claude-code': {'far': False, 'place': ''},
    'claude-cloud': {'far': True, 'place': PLACE},
}
BOX = {'name': 'Box', 'agents': ['claude-code', 'claude-cloud'], 'where': WHERE, 'room': 5}
OLD = {'name': 'Old', 'agents': ['claude-code', 'claude-cloud'], 'room': 5}  # a runner from before the places


def _box(store: Store, machine: str = 'box') -> dict:
    return next(m for m in floor.machines_for(store, OWNER) if m['id'] == machine)


def _saved(store: Store, project: str, **settings: object) -> None:
    projects.update(store, OWNER, project, settings=settings)


def _builder_runs(store: Store, project: str, runs: str) -> None:
    agents = projects.get(store, project)['settings']['agents']
    _saved(
        store, project, agents=[{**one, 'runs': runs} if one['id'] == 'builder' else one for one in agents]
    )


def test_a_machine_says_for_each_program_whether_it_works_outside_it(store: Store) -> None:
    floor.hello(store, 'box', BOX)
    assert _box(store)['report']['where'] == WHERE


def test_a_place_of_the_wrong_type_refuses_the_report(store: Store) -> None:
    told = {**BOX, 'where': {'claude-cloud': {'far': 'yes', 'place': PLACE}}}
    with pytest.raises(Refused, match='wrong type: where'):
        floor.hello(store, 'box', told)
    assert not any(m['id'] == 'box' for m in floor.machines(store))


def test_a_place_too_large_refuses_the_report(store: Store) -> None:
    told = {**BOX, 'where': {'claude-cloud': {'far': True, 'place': 'x' * 300}}}
    with pytest.raises(Refused, match='too large: where'):
        floor.hello(store, 'box', told)


def test_a_place_of_another_shape_is_refused(store: Store) -> None:
    with pytest.raises(Refused):
        floor.hello(store, 'box', {**BOX, 'where': {'claude-cloud': {'far': True}}})


def test_a_runner_from_before_the_places_says_nothing_of_them_and_its_machine_is_as_before(
    store: Store, project: str
) -> None:
    floor.hello(store, 'old', OLD)
    assert 'where' not in _box(store, 'old')['report']
    _builder_runs(store, project, 'claude-cloud')
    settings = projects.get(store, project)['settings']
    # Nothing is known to be outside it, so the program is the one that was asked for, as it was.
    assert floor._agent_on(_box(store, 'old'), settings, 'builder') == ('claude-cloud', '')


def test_the_orchestrator_is_never_started_in_the_cloud_whatever_the_project_agent_is(
    store: Store, project: str
) -> None:
    floor.hello(store, 'box', BOX)
    _saved(store, project, agent='claude-cloud')  # the project's own agent is the cloud
    settings = projects.get(store, project)['settings']
    box = _box(store)
    assert floor._agent_on(box, settings, 'orchestrator') == ('claude-code', '')
    able, why = floor._able_machines(floor.machines(store), settings, '', 'orchestrator')
    assert why == '' and [m['id'] for m in able] == ['box']
    assert floor._running_agent(store, {'machine': 'box', 'role': 'orchestrator'}, settings) == 'claude-code'
    # A worker takes the project's agent, the cloud, as it always did.
    assert floor._agent_on(box, settings, 'builder') == ('claude-cloud', '')


def test_the_orchestrator_is_refused_where_the_only_program_is_outside_the_machine(
    store: Store, project: str
) -> None:
    only_cloud = {**BOX, 'agents': ['claude-cloud'], 'where': {'claude-cloud': WHERE['claude-cloud']}}
    floor.hello(store, 'box', only_cloud)
    _saved(store, project, agent='claude-cloud')
    settings = projects.get(store, project)['settings']
    able, why = floor._able_machines(floor.machines(store), settings, 'box', 'orchestrator')
    assert able == [] and why.startswith(
        "The orchestrator needs the factory's tools, and Claude's cloud has none"
    )
    with pytest.raises(Refused, match='has none'):
        floor._pick_machine(store, settings, 'box', 'orchestrator')


def test_a_session_in_the_cloud_says_its_place_on_its_machine(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    _builder_runs(store, project, 'claude-cloud')
    tickets.add(store, OWNER, project, 'Paint', key='T-1', state='ready')
    cloud = floor.start(store, OWNER, project, 'T-1')
    shown = floor.session(store, cloud['id'])
    assert shown['machine'] == 'box'
    place = next(s for s in floor.sessions(store, OWNER) if s['id'] == cloud['id'])['place']
    assert place == f'{PLACE}, through Box'
    ticket = floor.ticket(store, OWNER, project, 'T-1')
    assert [s['place'] for s in ticket['sessions']] == [place]


def test_a_session_on_the_machine_itself_says_no_place(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    tickets.add(store, OWNER, project, 'Paint', key='T-1', state='ready')
    local = floor.start(store, OWNER, project, 'T-1')
    assert next(s for s in floor.sessions(store, OWNER) if s['id'] == local['id'])['place'] == ''


def test_the_hub_names_no_coding_agent_in_its_logic_or_on_the_page() -> None:
    """Which programs a machine has, and which of them works outside it, is what the machine reports."""
    web = Path(floor.__file__).parent / 'web' / 'js'
    for path in [
        Path(floor.__file__),
        Path(floor.__file__).parent / 'crew.py',
        Path(floor.__file__).parent / 'tools.py',
        Path(floor.__file__).parent / 'hub.py',
        web / 'places.js',
        web / 'settings.js',
        web / 'sessions.js',
    ]:
        text = path.read_text()
        assert 'claude-cloud' not in text, path
        assert PLACE not in text, path


def test_the_runner_reports_where_each_program_works_and_its_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ClaudeCode, 'there', lambda self: True)
    monkeypatch.setattr(ClaudeCloud, 'there', lambda self: True)
    known = {'claude-code': ClaudeCode(), 'claude-cloud': ClaudeCloud()}
    told = config.Config(
        'https://factory.example', 'key', name='Box', kind='server', agents=tuple(known), repos=()
    )
    about = Runner(told, known=known).about()
    assert about['agents'] == ['claude-cloud', 'claude-code']
    assert about['where'] == WHERE


def test_a_machine_with_a_session_user_offers_no_place_outside_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ClaudeCode, 'there', lambda self: True)
    monkeypatch.setattr(ClaudeCloud, 'there', lambda self: True)
    known = {'claude-code': ClaudeCode(), 'claude-cloud': ClaudeCloud()}
    told = config.Config(
        'https://factory.example',
        'key',
        name='Box',
        kind='server',
        agents=tuple(known),
        repos=(),
        session_user='kairos',
    )
    about = Runner(told, known=known).about()
    assert about['agents'] == ['claude-code']
    assert about['where'] == {'claude-code': WHERE['claude-code']}


@pytest.fixture
def runner_with_cloud(go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch) -> Floor:
    """A real runner, with its cloud offered, as its agents' stand-ins make it: no real cloud is reached."""
    monkeypatch.setattr(ClaudeCloud, 'look', 0.2)
    monkeypatch.delenv('KAIROS_RUNNER', raising=False)
    it = go(agents=('claude-code', 'claude-cloud'))
    agents = projects.get(it.store, 'thing')['settings']['agents']
    projects.update(it.store, OWNER, 'thing', settings={'agents': [
        {**one, 'runs': 'claude-cloud'} if one['id'] == 'builder' else one for one in agents]})  # fmt: skip
    return it


@pytest.mark.skipif(shutil.which('tmux') is None, reason='the cloud is reached through tmux')
def test_a_runner_reports_its_cloud_and_a_session_there_shows_that_place(runner_with_cloud: Floor) -> None:
    store = runner_with_cloud.store
    assert _box(store)['report']['where']['claude-cloud'] == {'far': True, 'place': PLACE}
    tickets.add(store, OWNER, 'thing', 'Paint', key='T-1', state='ready')
    id = floor.start(store, OWNER, 'thing', 'T-1')['id']
    runner_with_cloud.reaches(id, 'ended')
    shown = next(s for s in floor.sessions(store, OWNER) if s['id'] == id)
    assert shown['machine'] == 'box' and shown['place'] == f'{PLACE}, through Big Box'
