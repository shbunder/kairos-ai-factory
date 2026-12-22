"""What the orchestrator is told where Kairos hands out the work: what happened on the board, once, when
there is news that wakes it. What wakes it and what does not is in test_hands_out.py."""

import pytest

from kairos import projects, spoken, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, sessions
from kairos.floor import orchestrator as floor_orchestrator
from kairos.store import Store, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
AGENT = Who('agent', 'a laptop')


def coordinated(store: Store) -> None:
    sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Before it was switched on', key='T-1')
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})
    assert floor_orchestrator.wake(store) == []  # what was there before is not news


def told(store: Store) -> list[str]:
    return [m['text'] for m in floor_orchestrator.thread(store, OWNER, 'thing') if m['who'] == 'Kairos']


def answer(store: Store) -> None:
    """The orchestrator did its turn."""
    for job in jobs.take(store, 'box'):
        jobs.finished(store, 'box', job['id'])
    one = floor_orchestrator.orchestrator(store, 'thing')
    assert one is not None
    sessions.heard(store, 'box', one['id'], {'state': 'idle'})


def news(store: Store, key: str = 'T-2') -> None:
    """News that wakes the orchestrator and holds nobody's words: a session adds a ticket."""
    tickets_write.add(store, AGENT, 'thing', 'Found on the way', key=key, type='finding')


def test_only_the_owner_lets_the_orchestrator_coordinate(store: Store, project: str) -> None:
    with pytest.raises(Refused, match="Only the owner can change a project's settings"):
        projects.update(store, AGENT, 'thing', settings={'coordinator': True})


def test_the_orchestrator_hears_what_happened_once(store: Store, project: str) -> None:
    coordinated(store)
    tickets_move.move(store, AGENT, 'thing', 'T-1', 'ready', 'It is clear now')
    assert floor_orchestrator.wake(store) == []  # a session that moves a ticket wakes nobody
    news(store)
    assert floor_orchestrator.wake(store) == ['thing']
    assert (
        'Session "a laptop" | moved a ticket | ticket: "T-1" | state: "Ready" | text: "It is clear now"'
        in told(store)[0]
    )
    assert spoken.OWNERS not in told(store)[0]
    one = floor_orchestrator.orchestrator(store, 'thing')
    assert one is not None and one['role'] == 'orchestrator'
    answer(store)
    assert floor_orchestrator.wake(store) == [] and len(told(store)) == 1


def test_it_is_not_told_while_it_works_and_hears_it_all_afterwards(store: Store, project: str) -> None:
    coordinated(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert floor_orchestrator.wake(store) == ['thing']
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now() - floor_orchestrator.QUIET - 1)
    news(store)
    assert floor_orchestrator.wake(store) == []  # it is at work
    answer(store)
    tickets_write.comment(store, AGENT, 'thing', 'T-2', 'Seen twice')
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now())
    assert floor_orchestrator.wake(store) == []  # told a moment ago
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now() - floor_orchestrator.QUIET - 1)
    assert floor_orchestrator.wake(store) == ['thing']
    assert 'Found on the way' in told(store)[1] and 'Seen twice' in told(store)[1]


def test_what_the_orchestrator_did_itself_is_not_news_to_it(store: Store, project: str) -> None:
    coordinated(store)
    tickets_move.move(store, Who('agent', 'orchestrator', 'thing'), 'thing', 'T-1', 'ready')
    tickets_write.add(store, Who('agent', 'orchestrator', 'thing'), 'thing', 'Split off', key='T-2')
    tickets_write.edit(store, AGENT, 'thing', 'T-1', body='A longer text')
    assert floor_orchestrator.wake(store) == []


def test_it_is_told_no_more_than_so_often_and_not_on_a_full_plan(store: Store, project: str) -> None:
    coordinated(store)
    for _ in range(floor_orchestrator.TOLD_AN_HOUR):
        store.add('messages', project='thing', who='Kairos', text='Earlier', at=now() - 600)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert floor_orchestrator.wake(store) == []
    store.run("DELETE FROM messages WHERE who = 'Kairos'")
    sessions.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 95}]})
    assert floor_orchestrator.wake(store) == []
    sessions.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 10}]})
    assert floor_orchestrator.wake(store) == ['thing']


def test_it_hears_that_a_session_stopped_and_what_it_said_last(store: Store, project: str) -> None:
    coordinated(store)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    id = sessions.start(store, OWNER, 'thing', 'T-1')['id']
    floor_orchestrator.wake(store)
    answer(store)
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now() - floor_orchestrator.QUIET - 1)
    sessions.heard(store, 'box', id, {'lines': [{'kind': 'said', 'text': 'Built, 12 tests pass.'}]})
    sessions.heard(store, 'box', id, {'state': 'idle'})
    assert floor_orchestrator.wake(store) == [
        'thing'
    ]  # it stopped and did not move its ticket: that needs somebody
    (line,) = [one for one in told(store)[-1].splitlines() if one.startswith('Session "builder T-1"')]
    assert line.startswith('Session "builder T-1" | stopped and did not hand its ticket on')
    assert line.endswith('| ticket: "T-1" | role: "builder" | text: "Built, 12 tests pass."')


def test_without_a_machine_the_news_waits(store: Store, project: str) -> None:
    coordinated(store)
    store.run('UPDATE machines SET seen = 0')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert floor_orchestrator.wake(store) == []
    sessions.hello(store, 'box', BOX)
    assert floor_orchestrator.wake(store) == ['thing']
