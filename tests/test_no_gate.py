"""A ticket on main under no gate: no tester starts on it, so the board names it and the orchestrator is told
once of each. Only a project that uses gates has this: one that has a gate ticket."""

import pytest

from kairos import floor, hub, projects, spoken, tickets
from kairos.errors import Refused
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


def coordinated(store: Store) -> None:
    floor.hello(store, 'box', BOX)
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})


def test_the_orchestrator_is_told_once_of_each_ticket(store: Store, project: str) -> None:
    coordinated(store)
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    floor.tell_no_gate(store)
    (first,) = heard(store)
    assert f'{spoken.SAYS["no_gate"]} | ticket: "L-1"' in first
    prompts = [str(job['payload']) for job in store.all('SELECT payload FROM jobs')]
    counts = [prompt.count('ticket: "L-1"') for prompt in prompts]  # what the lead reads: once, not twice
    assert counts == [1]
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
    coordinated(store)
    gates_here(store)
    for key in ('L-1', 'R-1'):
        tickets.move(store, OWNER, 'thing', key, 'landed')
    floor.tell_no_gate(store)
    (text,) = heard(store)
    assert 'ticket: "L-1"' in text and 'ticket: "R-1"' in text


def test_a_ticket_marked_done_under_no_gate_needs_a_reason(store: Store, project: str) -> None:
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    with pytest.raises(Refused, match='under no gate'):
        tickets.move(store, OWNER, 'thing', 'L-1', 'done')
    with pytest.raises(Refused, match='under no gate'):
        tickets.move(store, OWNER, 'thing', 'L-1', 'done', '   ')
    assert tickets.get(store, 'thing', 'L-1')['state'] == 'landed'
    tickets.move(store, OWNER, 'thing', 'L-1', 'done', 'Checked by hand')
    assert tickets.get(store, 'thing', 'L-1')['state'] == 'done'


def test_a_ticket_not_on_main_is_not_named_whatever_its_gate(store: Store, project: str) -> None:
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'built')
    assert tickets.without_gate(store, 'thing') == []


def test_the_clock_tells_the_orchestrator(store: Store, project: str) -> None:
    coordinated(store)
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')

    class OneRound:  # the clock's wait: one round, then it stops
        calls = 0

        def wait(self, every: float) -> bool:
            self.calls += 1
            return self.calls > 1

    hub._tick(store, OneRound(), 0)  # type: ignore[arg-type]
    assert any(spoken.SAYS['no_gate'] in text for text in heard(store))


def test_where_the_owner_does_not_coordinate_nothing_is_started_or_sent(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    floor.tell_no_gate(store)
    assert store.all('SELECT id FROM sessions') == []
    assert store.all('SELECT id FROM jobs') == []
    board = {row['key']: row for row in tickets.board(store, OWNER, 'thing')}
    assert board['L-1']['no_gate'] is True  # the board still shows it


def test_where_the_owner_does_not_coordinate_the_next_message_to_the_orchestrator_carries_it(
    store: Store, project: str
) -> None:
    floor.hello(store, 'box', BOX)
    gates_here(store)
    tickets.move(store, OWNER, 'thing', 'L-1', 'landed')
    floor.talk(store, OWNER, 'thing', 'Hello')
    (job,) = store.all('SELECT payload FROM jobs')
    assert f'{spoken.SAYS["no_gate"]} | ticket: "L-1"' in job['payload']['prompt']
    assert floor._told_no_gate(store, 'thing', 'L-1')
    store.run("UPDATE sessions SET state = 'idle'")
    floor.talk(store, OWNER, 'thing', 'Again')
    later = store.all('SELECT payload FROM jobs ORDER BY created')[-1]
    assert 'ticket: "L-1"' not in str(later['payload'])


def test_at_most_forty_tickets_are_named_and_the_rest_counted(store: Store, project: str) -> None:
    coordinated(store)
    tickets.add(store, OWNER, 'thing', 'The gate', key='G-1', type='gate', state='ready')
    for number in range(1, 46):
        key = f'L-{number}'
        tickets.add(store, OWNER, 'thing', 'Landed', key=key, state='ready')
        tickets.move(store, OWNER, 'thing', key, 'landed')
    floor.tell_no_gate(store)
    (text,) = heard(store)
    assert text.count('ticket: "L-') == floor.LAST
    assert f'{spoken.SAYS["no_gate_more"]} | number: "5"' in text
    store.run("UPDATE sessions SET state = 'idle'")
    store.run('UPDATE messages SET at = ?', now() - floor.QUIET - 1)
    floor.tell_no_gate(store)  # the five come in the next message, and only those
    later = heard(store)[-1]
    assert later.count('ticket: "L-') == 5 and 'ticket: "L-45"' in later
