"""A ticket on main under no gate: no tester starts on it, so the board names it and the orchestrator is told
once of each. Only a project that uses gates has this: one that has a gate ticket."""

from kairos import floor, spoken, tickets
from kairos.store import Store, now
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def gates_here(store: Store) -> None:
    for key in ('T-1', 'L-1', 'D-1', 'R-1'):
        tickets.add(store, OWNER, 'thing', 'Something', key=key, state='ready')
    tickets.add(store, OWNER, 'thing', 'The gate over T-1', key='G-1', type='gate', covers=['T-1'])


def heard(store: Store) -> list[str]:
    return [m['text'] for m in floor.thread(store, OWNER, 'thing') if m['who'] == 'Kairos']


def test_a_ticket_on_main_under_no_gate_is_named_and_only_that_one(store: Store, project: str) -> None:
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    tickets.move(store, OWNER, 'thing', 'T-1', 'landed')  # under the open gate G-1: tested with it
    tickets.move(store, OWNER, 'thing', 'D-1', 'done', 'Proven by its test')
    assert tickets.without_gate(store, 'thing') == ['L-1']
    board = {row['key']: row for row in tickets.board(store, OWNER, 'thing')}
    assert [key for key, row in board.items() if row['no_gate']] == ['L-1']
    assert tickets.full(store, OWNER, 'thing', 'L-1')['no_gate'] is True
    assert tickets.full(store, OWNER, 'thing', 'T-1')['no_gate'] is False


def test_a_gate_on_main_is_never_named(store: Store, project: str) -> None:
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'T-1', 'landed')
    tickets.move(store, OWNER, 'thing', 'G-1', 'landed')
    assert tickets.without_gate(store, 'thing') == []


def test_a_project_without_a_gate_has_no_such_rule(store: Store, project: str) -> None:
    tickets.add(store, OWNER, 'thing', 'Something', key='L-1', state='ready')
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    assert tickets.without_gate(store, 'thing') == []
    assert tickets.board(store, OWNER, 'thing')[0]['no_gate'] is False


def test_putting_it_under_a_gate_or_marking_it_done_clears_the_warning(store: Store, project: str) -> None:
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    tickets.edit(store, OWNER, 'thing', 'G-1', covers=['T-1', 'L-1'])
    assert tickets.without_gate(store, 'thing') == []
    tickets.edit(store, OWNER, 'thing', 'G-1', covers=['T-1'])
    assert tickets.without_gate(store, 'thing') == ['L-1']
    tickets.move(store, OWNER, 'thing', 'L-1', 'done', 'Checked by hand')
    assert tickets.without_gate(store, 'thing') == []


def test_the_orchestrator_is_told_once_of_each_ticket(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    floor.tell_no_gate(store)
    (first,) = heard(store)
    assert f'{spoken.SAYS["no_gate"]} | ticket: "L-1"' in first
    for _ in range(2):  # a later round, and a restart: nothing is said again
        store.run("UPDATE sessions SET state = 'idle'")
        store.run('UPDATE messages SET at = ?', now() - floor.QUIET - 1)
        floor.tell_no_gate(store)
    assert heard(store) == [first]
    tickets.move(store, OWNER, 'thing', 'R-1', 'landed')
    store.run("UPDATE sessions SET state = 'idle'")
    store.run('UPDATE messages SET at = ?', now() - floor.QUIET - 1)
    floor.tell_no_gate(store)
    assert len(heard(store)) == 2 and 'ticket: "R-1"' in heard(store)[-1]
    assert 'ticket: "L-1"' not in heard(store)[-1]


def test_tickets_that_stood_on_main_before_are_told_in_one_message(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    gates_here(store)
    for key in ('L-1', 'R-1'):
        tickets.move(store, OWNER, 'thing', key, 'landed')
    floor.tell_no_gate(store)
    (text,) = heard(store)
    assert 'ticket: "L-1"' in text and 'ticket: "R-1"' in text
