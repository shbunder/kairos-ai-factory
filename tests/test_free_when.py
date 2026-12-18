"""When a ticket is free of the one it waits for: once that is done, or where a project says so, on main."""

import pytest

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.store import Row, Store
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}


def two(store: Store, **settings: object) -> None:
    """T-2 waits for T-1, which is being built."""
    floor.hello(store, 'box', BOX)
    tickets.add(store, OWNER, 'thing', 'First', key='T-1', state='building')
    tickets.add(store, OWNER, 'thing', 'Second', key='T-2', state='ready', blocked_by=['T-1'])
    quiet = {'auto': True, 'workers': {'ready': 'builder', 'built': 'reviewer'}}
    projects.update(store, OWNER, 'thing', settings={**quiet, **settings})


def to(store: Store, key: str, state: str) -> Row:
    return tickets.move(store, OWNER, 'thing', key, state)


def waits(store: Store, key: str = 'T-2') -> list[str]:
    """As the board shows it. The ticket itself never says something else."""
    row = next(t for t in tickets.board(store, OWNER, 'thing') if t['key'] == key)
    assert tickets.full(store, OWNER, 'thing', key)['waits_for'] == row['waits_for']
    return row['waits_for']


def test_a_ticket_starts_by_itself_when_the_other_is_on_main(store: Store, project: str) -> None:
    two(store, free_when='landed')
    to(store, 'T-1', 'built')
    assert 'T-2' not in floor.dispatch(store) and waits(store) == ['T-1']
    to(store, 'T-1', 'landed')
    assert waits(store) == []
    assert floor.dispatch(store) == ['T-2']


def test_one_that_needs_the_test_waits_until_the_other_is_done(store: Store, project: str) -> None:
    two(store, free_when='landed')
    tickets.edit(store, OWNER, 'thing', 'T-2', needs_test=True)
    to(store, 'T-1', 'landed')
    assert floor.dispatch(store) == [] and waits(store) == ['T-1']
    with pytest.raises(Refused, match='T-2 waits for T-1'):
        floor.start(store, OWNER, 'thing', 'T-2')
    with pytest.raises(Refused, match='T-2 waits for T-1'):
        tickets.claim(store, OWNER, 'thing', 'T-2', 'by-hand')
    to(store, 'T-1', 'done')
    assert floor.dispatch(store) == ['T-2']


def test_without_the_setting_on_main_frees_nothing(store: Store, project: str) -> None:
    two(store)
    to(store, 'T-1', 'landed')
    assert floor.dispatch(store) == [] and waits(store) == ['T-1']
    to(store, 'T-1', 'done')
    to(store, 'T-2', 'building')
    to(store, 'T-1', 'building')
    with pytest.raises(Refused, match='T-2 waits for T-1'):
        to(store, 'T-2', 'built')


def test_one_that_goes_back_holds_only_what_did_not_start(store: Store, project: str) -> None:
    two(store, free_when='landed')
    tickets.add(store, OWNER, 'thing', 'Third', key='T-3', state='ready', blocked_by=['T-1'])
    to(store, 'T-1', 'landed')
    to(store, 'T-2', 'building')
    to(store, 'T-1', 'building')
    assert waits(store, 'T-3') == ['T-1'] and waits(store, 'T-2') == []
    to(store, 'T-2', 'built')
    assert floor.dispatch(store) == ['T-2']  # its reviewer
    to(store, 'T-2', 'ready')  # it begins again, so it waits again
    assert waits(store) == ['T-1']


def test_a_wait_added_to_a_ticket_at_work_holds_it(store: Store, project: str) -> None:
    two(store, free_when='landed')
    tickets.add(store, OWNER, 'thing', 'Third', key='T-3', state='ready')
    to(store, 'T-3', 'building')
    tickets.edit(store, OWNER, 'thing', 'T-3', blocked_by=['T-1'])
    assert waits(store, 'T-3') == ['T-1']
    with pytest.raises(Refused, match='T-3 waits for T-1'):
        to(store, 'T-3', 'built')


def test_a_gate_it_waits_for_counts_by_its_own_state(store: Store, project: str) -> None:
    two(store, free_when='landed')
    tickets.add(store, OWNER, 'thing', 'Both', key='G-1', type='gate', covers=['T-1'])
    tickets.edit(store, OWNER, 'thing', 'T-2', blocked_by=['G-1'])
    to(store, 'T-1', 'landed')
    assert waits(store) == ['G-1']
    to(store, 'G-1', 'landed')
    assert waits(store) == []


def test_the_setting_is_the_owners_and_needs_a_state_on_main(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='free_when'):
        projects.update(store, Who('agent', 'a laptop'), 'thing', settings={'free_when': 'landed'})
    with pytest.raises(Refused, match='free_when is done or landed'):
        projects.update(store, OWNER, 'thing', settings={'free_when': 'built'})
    states = [s for s in projects.DEFAULTS['states'] if s['id'] != 'landed']
    with pytest.raises(Refused, match='a state landed, in progress'):
        projects.update(store, OWNER, 'thing', settings={'free_when': 'landed', 'states': states})
