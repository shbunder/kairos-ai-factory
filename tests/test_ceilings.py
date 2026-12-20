"""The most sessions on one ticket and in one day: whoever starts them, the hub stops there and says so."""

import pytest

from kairos import asks, floor, projects, tickets
from kairos.errors import Refused
from kairos.store import Row, Store, new_id, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 50}
AGENT = Who('agent', 'a laptop')


def had(store: Store, number: int, ticket: str | None = 'T-1', ours: int = 1, ago: float = 60) -> None:
    """Sessions that came and went."""
    for _ in range(number):
        store.add(
            'sessions', id=new_id(), project='thing', ours=ours,
            ticket=ticket, machine='box', role='reviewer', state='ended', started=now() - ago, updated=now(),
        )  # fmt: skip


def ready(store: Store, **settings: object) -> None:
    floor.hello(store, 'box', BOX)
    for key in ('T-1', 'T-2'):
        tickets.add(store, OWNER, 'thing', 'Work', key=key, state='ready')
    if settings:
        projects.update(store, OWNER, 'thing', settings=settings)


def orchestrator(store: Store) -> Who:
    store.add(
        'sessions', id='o', project='thing', machine='box', role='orchestrator', state='working', ours=1,
        lead_of='',
        started=now() - 2 * floor.DAY, updated=now(),
    )  # fmt: skip
    return Who('agent', 'orchestrator', 'thing', 'o')


def card(store: Store, key: str = 'T-1') -> Row:
    return next(t for t in tickets.board(store, OWNER, 'thing') if t['key'] == key)


def told(store: Store) -> list[Row]:
    floor.tell_ceilings(store)
    return asks.waiting(store, OWNER, 'thing')


def test_the_owner_decided_six_and_twenty(store: Store, project: str) -> None:
    settings = projects.get(store, project)['settings']
    assert (settings['sessions_per_ticket'], settings['sessions_per_day']) == (6, 20)


def test_a_ticket_gets_six_sessions_whoever_starts_them(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    had(store, 3, ours=0)  # opened by hand: Kairos did not start these
    assert card(store)['at_ceiling'] == 0
    boss = orchestrator(store)
    last = floor.start(store, boss, project, 'T-1')['id']
    floor.end(store, last, 'ended')
    assert card(store)['at_ceiling'] == 6
    for who in (OWNER, Who('agent', 'orchestrator', 'thing', 'o')):
        with pytest.raises(Refused, match='T-1 had 6 sessions'):
            floor.start(store, who, project, 'T-1')
        with pytest.raises(Refused, match='T-1 had 6 sessions'):
            floor.say(store, who, last, 'Go on')  # it would wake up and work again
    assert floor.start(store, boss, project, 'T-2')['state'] == 'queued'
    assert tickets.get(store, project, 'T-1')['session'] is None
    projects.update(store, OWNER, project, settings={'sessions_per_ticket': 7})
    assert card(store)['at_ceiling'] == 0
    assert floor.start(store, boss, project, 'T-1')['state'] == 'queued'


def test_a_session_at_work_still_hears_messages_at_the_ceiling(store: Store, project: str) -> None:
    ready(store, sessions_per_ticket=1, sessions_per_day=1)
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.say(store, OWNER, id, 'Blue, please')
    assert floor.session(store, id)['state'] == 'starting'


def test_a_project_gets_twenty_sessions_in_a_day_whoever_starts_them(store: Store, project: str) -> None:
    ready(store, coordinator=True)
    floor.wake(store)
    had(store, 20, ticket=None)
    for who in (OWNER, orchestrator(store)):
        with pytest.raises(Refused, match='20 sessions in the last 24 hours'):
            floor.start(store, who, project, 'T-1')
    floor.end(store, 'o', 'ended')
    tickets.move(store, AGENT, project, 'T-1', 'idea')
    assert floor.wake(store) == []  # a new orchestrator would be one more
    with pytest.raises(Refused, match='20 sessions in the last 24 hours'):
        floor.talk(store, OWNER, project, 'Hello')
    assert floor.thread(store, OWNER, project) == []
    store.run('UPDATE sessions SET started = started - ?', floor.DAY)
    assert floor.wake(store) == [project]
    assert floor.start(store, OWNER, project, 'T-2')['state'] == 'queued'


def test_the_owner_is_told_once_that_a_ticket_is_at_its_ceiling(store: Store, project: str) -> None:
    ready(store)
    had(store, 5)
    assert told(store) == []
    id = floor.start(store, OWNER, project, 'T-1')['id']
    assert told(store) == []  # the last one is still at work
    floor.end(store, id, 'ended')
    (ask,) = told(store)
    assert ask['ticket'] == 'T-1' and 'had 6 sessions' in ask['question']
    asks.answer(store, OWNER, ask['id'], 'Seen')
    assert told(store) == []
    projects.update(store, OWNER, project, settings={'sessions_per_ticket': 7})
    had(store, 1)
    assert 'had 7 sessions' in told(store)[0]['question']


def test_one_session_is_not_called_sessions(store: Store, project: str) -> None:
    ready(store, sessions_per_ticket=1, sessions_per_day=1)
    had(store, 1)
    said = [ask['question'] for ask in told(store)]
    assert len(said) == 2
    assert any('T-1 had 1 session, and at most 1 may start' in one for one in said)
    assert any('This project had 1 session in the last 24 hours' in one for one in said)


def test_the_owner_is_not_told_about_a_closed_ticket(store: Store, project: str) -> None:
    ready(store)
    had(store, 6)
    tickets.move(store, OWNER, project, 'T-1', 'done')
    assert told(store) == [] and card(store)['at_ceiling'] == 0


def test_the_owner_is_told_once_a_day_that_the_day_is_full(store: Store, project: str) -> None:
    ready(store)
    had(store, 20, ticket=None)
    assert '20 sessions in the last 24 hours' in told(store)[0]['question']
    assert len(told(store)) == 1
    store.run('UPDATE marks SET value = value - ?', floor.DAY)
    assert len(told(store)) == 2


def test_only_the_owner_changes_a_ceiling(store: Store, project: str) -> None:
    for name in ('sessions_per_ticket', 'sessions_per_day'):
        with pytest.raises(Refused, match="Only the owner can change a project's settings"):
            projects.update(store, AGENT, project, settings={name: 100})
        for wrong in (0, -1, '6', True, '', 2.5):
            with pytest.raises(Refused, match=rf'{name}\) must be a whole number of 1 or more'):
                projects.update(store, OWNER, project, settings={name: wrong})
