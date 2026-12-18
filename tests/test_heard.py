"""Nothing the owner says is lost because the session it was meant for stopped, or is stopping.

What is for the orchestrator goes to the one that is there now. What is for a ticket's session goes to the
session that has the ticket now. Words no session took are told to the next one."""

from kairos import asks, floor, tickets
from kairos.store import Row, Store
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def work(store: Store, key: str = 'T-1', **more: str) -> str:
    """A session at work on a ticket; a new ticket when there is none."""
    floor.hello(store, 'box', BOX)
    if not store.one('SELECT 1 FROM tickets WHERE key = ?', key):
        tickets.add(store, OWNER, 'thing', 'Something', key=key)
    id = floor.start(store, OWNER, 'thing', key, **more)['id']
    does_all(store)
    floor.heard(store, 'box', id, {'state': 'working'})
    return id


def does_all(store: Store) -> list[Row]:
    """The machine takes its jobs and does them."""
    jobs = floor.take(store, 'box')
    for job in jobs:
        floor.finished(store, 'box', job['id'])
    return jobs


def ask(store: Store, id: str, question: str = 'Which colour?') -> str:
    one = floor.session(store, id)
    return asks.add(store, Who('agent', one['name'], one['project'], id), one['project'], question)['id']


# A question stands on the ticket


def test_a_question_and_its_answer_are_on_the_ticket_of_the_session(store: Store, project: str) -> None:
    id = work(store)
    one = ask(store, id)
    floor.heard(store, 'box', id, {'state': 'idle'})
    asks.answer(store, OWNER, one, 'Red')
    floor.end(store, id, 'failed', 'It died')
    activity = tickets.full(store, OWNER, project, 'T-1')['activity']
    said = {n['kind']: n['text'] for n in activity}
    assert 'Which colour?' in said['ask'] and 'Red' in said['decision']


def test_a_session_of_another_project_gives_no_ticket(store: Store, project: str) -> None:
    id = work(store)
    floor.projects.create(store, OWNER, 'other', 'Other')
    assert asks.add(store, OWNER, 'other', 'Hm?', session=id)['ticket'] is None
