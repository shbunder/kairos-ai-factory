"""Kairos has no gates: done means reviewed and on the main branch. Nobody makes a gate any more, and what an
earlier version left of them ends when the hub starts."""

from pathlib import Path

import pytest

from kairos import bring, projects, tickets, tickets_gate, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Row, Store, now
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
ON_MAIN = {'id': 'landed', 'title': 'On main', 'column': 'active'}
GONE = 'Kairos has no gates any more.'


def earlier(store: Store, **marks: object) -> None:
    """The flow of a project from the version with gates: a state for work that is on the main branch, where
    no role works."""
    states = projects.get(store, 'thing')['settings']['states']
    projects.update(
        store, OWNER, 'thing', settings={'states': [*states[:4], {**ON_MAIN, **marks}, *states[4:]]}
    )


def stands(store: Store, key: str, state: str, branch: bool = True) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Work', key=key, branch=f'story/{key}' if branch else '')
    tickets_move.move(store, OWNER, 'thing', key, state)


def gate(store: Store, *covers: str, state: str = 'landed', key: str = 'G-1') -> None:
    """A gate as an earlier version kept it: no way in makes one today."""
    stands(store, key, state, branch=False)
    store.set('tickets', {'project': 'thing', 'key': key}, type='gate', covers=list(covers))


def sees(store: Store, **ahead: int) -> None:
    """What a machine tells of the branches: how many commits of each are not on the main branch."""
    one = {'at': 1, 'behind': 0, 'files': [], 'remote': True, 'dirty': False}
    seen = [{**one, 'name': f'story/{key.replace("_", "-")}', 'ahead': n} for key, n in ahead.items()]
    floor_sessions.report(store, 'box', {**BOX, 'setup': {'thing': {}}, 'branches': {'thing': seen}})


def state(store: Store, key: str) -> str:
    return tickets.get(store, 'thing', key)['state']


def last(store: Store, key: str) -> Row:
    return store.all("SELECT * FROM activity WHERE ticket = ? AND kind = 'move' ORDER BY id", key)[-1]


def session(store: Store, id: str, key: str, role: str, **more: object) -> None:
    store.add(
        'sessions', id=id, project='thing', ticket=key, machine='box', role=role, name=f'{role} {key}',
        state='working', ours=1, started=now(), updated=now(), **more,
    )  # fmt: skip
    store.set('tickets', {'project': 'thing', 'key': key}, session=id)


def test_nobody_makes_a_gate(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    with pytest.raises(Refused, match='A ticket is one of: story, bug, finding, task\\.'):
        tickets_write.add(store, OWNER, project, 'Together', type='gate')
    with pytest.raises(Refused, match='A ticket is one of: story, bug, finding, task\\.'):
        tickets_write.edit(store, OWNER, project, 'T-1', type='gate')
    assert [(t['key'], t['type']) for t in tickets.board(store, OWNER, project)] == [('T-1', 'story')]


def test_nobody_says_what_a_ticket_covers(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2', covers=['T-1'])
    tickets_write.edit(store, OWNER, project, 'T-1', covers=['T-2'])
    bring.take(
        store, Who('agent', 'x', project), {'tickets': [{'key': 'T-3', 'title': 'Three', 'covers': ['T-1']}]}
    )
    assert store.all("SELECT key FROM tickets WHERE covers != '[]'") == []
    card = tickets.board(store, OWNER, project)[0]
    assert not {'covers', 'gate', 'no_gate'} & set(card)


def test_a_new_project_goes_from_idea_to_done_with_a_builder_and_a_reviewer(
    store: Store, project: str
) -> None:
    settings = projects.get(store, project)['settings']
    assert [s['id'] for s in settings['states']] == ['idea', 'ready', 'building', 'built', 'done', 'dropped']
    assert [one['id'] for one in settings['agents']] == ['orchestrator', 'builder', 'reviewer']
    assert settings['workers'] == {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'}


def test_who_works_on_a_gate_is_no_setting_any_more(store: Store, project: str) -> None:
    kept = store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']
    store.set('projects', {'id': project}, settings={**kept, 'gate_workers': {'landed': 'tester'}})
    assert 'gate_workers' not in projects.get(store, project)['settings']
    with pytest.raises(Refused, match='Unknown settings: gate_workers'):
        projects.update(store, OWNER, project, settings={'gate_workers': {'landed': 'tester'}})
    projects.update(store, OWNER, project, settings={'check': 'make check'})  # what it kept is not kept on
    assert 'gate_workers' not in store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']


def test_a_project_from_before_keeps_its_states_and_agents(store: Store, project: str) -> None:
    earlier(store)
    agents = projects.get(store, project)['settings']['agents']
    projects.update(store, OWNER, project, settings={'agents': [*agents, {'id': 'tester', 'name': 'QA'}]})
    settings = projects.get(store, project)['settings']
    assert ON_MAIN in settings['states'] and 'tester' in [one['id'] for one in settings['agents']]


def test_a_reviewer_closes_its_ticket_once_its_branch_is_on_main(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='ready')
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    reviewer = who_has(store, make_key(store, 'agent', 'a session', project, id))
    assert reviewer is not None and shared.session(store, id)['role'] == 'reviewer'
    sees(store, T_1=2)
    with pytest.raises(tickets.Unproven, match='T-1 does not close: 2 commits of story/T-1 not on main'):
        tickets_move.move(store, reviewer, project, 'T-1', 'done', 'The check passed on main.')
    assert state(store, 'T-1') == 'built'
    sees(store, T_1=0)
    assert (
        tickets_move.move(store, reviewer, project, 'T-1', 'done', 'The check passed on main.')['state']
        == 'done'
    )


def test_what_waited_under_a_gate_on_main_is_done_when_the_gates_end(store: Store, project: str) -> None:
    earlier(store)
    stands(store, 'T-1', 'landed')
    stands(store, 'T-2', 'landed')
    stands(store, 'T-3', 'built')  # on main, but a reviewer is still to look at it
    stands(store, 'T-4', 'landed', branch=False)  # nothing to compare: as on main
    stands(store, 'T-5', 'landed')  # under no gate: it never waited for one
    gate(store, 'T-1', 'T-2', 'T-3', 'T-4', 'T-99')
    sees(store, T_1=0, T_2=2, T_3=0, T_5=0)
    assert floor_orchestrator.end_gates(store) == 1
    assert [state(store, f'T-{n}') for n in range(1, 6)] == ['done', 'landed', 'built', 'done', 'landed']
    told = last(store, 'T-1')
    assert told['text'] == f'Done: reviewed and on the main branch. {GONE}'
    assert (told['by'], told['speaker'], told['words']) == ('Kairos', 'kairos', '')
    over = tickets.get(store, project, 'G-1')
    assert (over['state'], over['type'], over['covers']) == ('done', 'task', [])
    assert last(store, 'G-1')['text'] == f'Done: {GONE}'
    assert tickets.open_blockers(store, project, over) == []


def test_ending_the_gates_a_second_time_does_nothing(store: Store, project: str) -> None:
    earlier(store)
    stands(store, 'T-1', 'landed')
    stands(store, 'T-2', 'landed')
    gate(store, 'T-1', 'T-2')
    sees(store, T_1=0, T_2=2)
    assert floor_orchestrator.end_gates(store) == 1
    before = (store.all('SELECT * FROM tickets ORDER BY key'), store.all('SELECT * FROM activity'))
    sees(store, T_1=0, T_2=0)  # T-2 lands later: its reviewer closes it, no gate does
    assert floor_orchestrator.end_gates(store) == 0
    assert (store.all('SELECT * FROM tickets ORDER BY key'), store.all('SELECT * FROM activity')) == before


@pytest.mark.parametrize('where', ['landed', 'done'])
def test_a_ticket_at_a_state_of_the_owners_stays_when_the_gates_end(
    store: Store, project: str, where: str
) -> None:
    """In a state that only the owner moves tickets to, or on its way into one."""
    earlier(store)
    stands(store, 'T-1', 'landed')
    gate(store, 'T-1')
    states = projects.get(store, project)['settings']['states']
    marked = [{**s, 'owner': True} if s['id'] == where else s for s in states]
    projects.update(store, OWNER, project, settings={'states': marked})
    sees(store, T_1=0)
    assert floor_orchestrator.end_gates(store) == 1
    assert state(store, 'T-1') == 'landed'
    over = tickets.get(store, project, 'G-1')
    assert (over['state'], over['type'], over['covers']) == ('done', 'task', [])


def test_a_gate_in_the_backlog_is_given_up(store: Store, project: str) -> None:
    earlier(store)
    stands(store, 'T-1', 'building')
    stands(store, 'T-2', 'landed')
    gate(store, 'T-1', 'T-2', state='ready')
    sees(store, T_1=3, T_2=1)
    assert floor_orchestrator.end_gates(store) == 1
    assert (state(store, 'T-1'), state(store, 'T-2')) == ('building', 'landed')
    over = tickets.get(store, project, 'G-1')
    assert (over['state'], over['type'], over['covers']) == ('dropped', 'task', [])
    assert last(store, 'G-1')['text'] == f'Dropped: {GONE}'


def test_a_gate_that_was_closed_becomes_a_task_and_moves_nothing(store: Store, project: str) -> None:
    earlier(store)
    stands(store, 'T-1', 'landed')
    gate(store, 'T-1', state='dropped')
    sees(store, T_1=0)
    moves = len(store.all("SELECT id FROM activity WHERE kind = 'move'"))
    assert floor_orchestrator.end_gates(store) == 1
    over = tickets.get(store, project, 'G-1')
    assert (state(store, 'T-1'), over['state'], over['type'], over['covers']) == (
        'landed',
        'dropped',
        'task',
        [],
    )
    assert len(store.all("SELECT id FROM activity WHERE kind = 'move'")) == moves


def test_a_session_on_a_gate_is_over_when_the_hub_starts(store: Store, project: str, tmp_path: Path) -> None:
    earlier(store)
    stands(store, 'T-1', 'landed')
    stands(store, 'T-2', 'landed')
    gate(store, 'T-1', 'T-2')
    session(store, 'tests', 'G-1', 'tester')
    session(store, 'looks', 'T-1', 'reviewer')
    session(store, 'far', 'T-2', 'reviewer', away=1)  # its work may go on outside its machine
    key = make_key(store, 'agent', 'tester', project, 'tests')
    sees(store, T_1=0, T_2=0)
    make_hub(Settings(data=tmp_path / 'data', address='http://testserver'), store, ticks=3600)
    assert shared.session(store, 'tests')['state'] == 'ended'
    assert shared.session(store, 'tests')['waiting'] == GONE
    assert who_has(store, key) is None
    assert store.all("SELECT key FROM tickets WHERE type = 'gate'") == []
    # A ticket that closes lets its session go, as any close does: the session itself is not ended.
    assert [tickets.get(store, project, k)['session'] for k in ('G-1', 'T-1', 'T-2')] == [None, None, 'far']
    assert [state(store, k) for k in ('G-1', 'T-1', 'T-2')] == ['done', 'done', 'done']
    assert shared.session(store, 'looks')['state'] == 'working'


def test_a_gate_that_cannot_be_ended_leaves_the_others_alone(store: Store, project: str) -> None:
    earlier(store)
    gate(store)
    store.add(
        'tickets', project='gone', key='G-0', title='Of a project that is not there', state='landed',
        type='gate', position=1, created=now(), updated=now(),
    )  # fmt: skip
    assert floor_orchestrator.end_gates(store) == 1
    assert store.all("SELECT project, key FROM tickets WHERE type = 'gate'") == [
        {'project': 'gone', 'key': 'G-0'}
    ]
    assert tickets.get(store, project, 'G-1')['type'] == 'task'


def left_behind(store: Store, project: str) -> list[str]:
    return [s['id'] for s in projects.get(store, project)['settings']['states']]


def agent_ids(store: Store, project: str) -> list[str]:
    return [one['id'] for one in projects.get(store, project)['settings']['agents']]


def with_agents(store: Store, project: str, *ids: str) -> None:
    """Agents as an earlier version kept them: the stored settings, as they were."""
    kept = store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']
    extra = [{'id': one, 'name': one.title()} for one in ids]
    store.set('projects', {'id': project}, settings={**kept, 'agents': [*kept['agents'], *extra]})


def with_workers(store: Store, project: str, workers: dict[str, str]) -> None:
    kept = store.one('SELECT settings FROM projects WHERE id = ?', project)['settings']
    store.set('projects', {'id': project}, settings={**kept, 'workers': workers})


def scheduled(store: Store, project: str, role: str) -> None:
    store.add(
        'schedule', project=project, id='S-1', name='Look', role=role, every='day', day=0, at='09:00',
        zone='UTC', machine='', minutes=0, cost=0, due=0, made=now(),
    )  # fmt: skip


def test_the_state_on_main_goes_when_no_ticket_and_no_worker_is_on_it(store: Store, project: str) -> None:
    earlier(store)
    assert tickets_gate.end_left_behind(store) == 1
    assert 'landed' not in left_behind(store, project)
    told = store.all("SELECT text FROM activity WHERE project = ? AND kind = 'project' ORDER BY id", project)
    assert (
        told[-1]['text'] == 'The state On main is taken out: no ticket stands in it and no worker is on it.'
    )


def test_the_state_on_main_stays_while_a_ticket_stands_in_it(store: Store, project: str) -> None:
    earlier(store)
    stands(store, 'T-1', 'landed')
    assert tickets_gate.end_left_behind(store) == 0
    assert 'landed' in left_behind(store, project)


def test_the_state_on_main_stays_while_a_worker_is_on_it(store: Store, project: str) -> None:
    earlier(store)
    with_workers(
        store, project, {'ready': 'builder', 'building': 'builder', 'built': 'reviewer', 'landed': 'builder'}
    )
    assert tickets_gate.end_left_behind(store) == 0
    assert 'landed' in left_behind(store, project)


def test_the_agents_tester_and_lander_go_when_no_state_or_schedule_names_them(
    store: Store, project: str
) -> None:
    with_agents(store, project, 'tester', 'lander')
    assert tickets_gate.end_left_behind(store) == 1
    assert agent_ids(store, project) == ['orchestrator', 'builder', 'reviewer']


def test_an_agent_a_state_names_stays(store: Store, project: str) -> None:
    with_agents(store, project, 'tester', 'lander')
    with_workers(store, project, {'ready': 'builder', 'building': 'lander', 'built': 'reviewer'})
    tickets_gate.end_left_behind(store)
    assert agent_ids(store, project) == ['orchestrator', 'builder', 'reviewer', 'lander']


def test_an_agent_a_schedule_line_names_stays(store: Store, project: str) -> None:
    with_agents(store, project, 'tester', 'lander')
    scheduled(store, project, 'tester')
    tickets_gate.end_left_behind(store)
    assert agent_ids(store, project) == ['orchestrator', 'builder', 'reviewer', 'tester']


def test_an_agent_a_ticket_is_for_stays(store: Store, project: str) -> None:
    with_agents(store, project, 'tester')
    stands(store, 'T-1', 'building')
    store.set('tickets', {'project': project, 'key': 'T-1'}, assignee='tester')
    tickets_gate.end_left_behind(store)
    assert agent_ids(store, project) == ['orchestrator', 'builder', 'reviewer', 'tester']


def test_the_hub_takes_them_out_when_it_starts(store: Store, project: str, tmp_path: Path) -> None:
    earlier(store)
    with_agents(store, project, 'tester', 'lander')
    make_hub(Settings(data=tmp_path / 'data', address='http://testserver'), store, ticks=3600)
    assert 'landed' not in left_behind(store, project)
    assert agent_ids(store, project) == ['orchestrator', 'builder', 'reviewer']


def test_a_second_start_changes_nothing(store: Store, project: str) -> None:
    earlier(store)
    with_agents(store, project, 'tester', 'lander')
    assert tickets_gate.end_left_behind(store) == 1
    before = (store.all('SELECT * FROM projects'), store.all('SELECT * FROM activity'))
    assert tickets_gate.end_left_behind(store) == 0
    assert (store.all('SELECT * FROM projects'), store.all('SELECT * FROM activity')) == before


def test_a_state_that_is_the_only_one_in_its_column_stays(store: Store, project: str) -> None:
    """A project needs a state in each column: where On main is the only active one, it is kept."""
    states = projects.get(store, project)['settings']['states']
    only = [s for s in states if s['column'] != 'active'] + [ON_MAIN]
    store.set('projects', {'id': project}, settings={'states': only})
    assert tickets_gate.end_left_behind(store) == 0
    assert 'landed' in left_behind(store, project)
