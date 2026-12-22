"""A hub that an earlier version filled: it had more agents to talk to, and an orchestrator for each person.
What is left of them reaches nobody, and their sessions are over."""

from pathlib import Path

import pytest
from test_orchestrator import BOX, ME, does

from kairos.errors import Refused
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store, now
from kairos.who import OWNER, Who, make_key, who_has


def earlier(store: Store, id: str, role: str, lead_of: str | None, state: str = 'idle') -> str:
    """A session as an earlier version left it, with a key that still holds."""
    store.put(
        'sessions', ('id',), id=id, project='thing', machine='box', role=role, name=role,
        lead_of=lead_of, state=state, ours=1, started=now(), updated=now(),
    )  # fmt: skip
    return make_key(store, 'agent', role, 'thing', id)


def message(store: Store, lead: str, person: str, text: str) -> None:
    store.add(
        'messages', project='thing', lead=lead, person=person, who='you', text=text, at=now(),
        entries=[], job='',
    )  # fmt: skip


def question(store: Store, id: str, lead: str, person: str) -> None:
    store.add(
        'lead_questions', id=id, project='thing', lead=lead, person=person, asker='Bob (laptop)',
        asker_lead='', question='Which one first?', read_hash='x', woke=0, told=None, at=now(),
    )  # fmt: skip


def test_their_sessions_are_over_and_their_keys_dead_when_the_hub_starts(
    store: Store, project: str, tmp_path: Path
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    product = earlier(store, 'p', 'product', '')
    of_bob = earlier(store, 'b', ME, 'bob', 'working')
    orchestrator = earlier(store, 'o', ME, '')
    builder = earlier(store, 'w', 'builder', None, 'working')
    make_hub(Settings(data=tmp_path / 'data', address='http://testserver'), store, ticks=3600)
    states = {one['id']: one['state'] for one in store.all('SELECT id, state FROM sessions')}
    assert states == {'p': 'ended', 'b': 'ended', 'o': 'idle', 'w': 'working'}
    assert who_has(store, product) is None and who_has(store, of_bob) is None
    assert who_has(store, orchestrator) is not None and who_has(store, builder) is not None
    assert floor_orchestrator.end_former_leads(store) == 0  # once


def test_one_of_them_is_never_taken_for_the_orchestrator(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    earlier(store, 'p', 'product', '')
    earlier(store, 'b', ME, 'bob')
    assert floor_orchestrator.orchestrator(store, project) is None
    floor_orchestrator.talk(store, OWNER, project, 'Hello')
    there = floor_orchestrator.orchestrator(store, project)
    assert there is not None and there['id'] not in ('p', 'b') and there['role'] == ME


def test_what_was_said_to_them_is_not_in_the_log_and_no_fresh_orchestrator_gets_it(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    message(store, 'product', '', 'For Product alone')
    message(store, ME, 'bob', 'Of Bob alone')
    message(store, ME, '', 'Of the owner')
    assert [one['text'] for one in floor_orchestrator.thread(store, OWNER, project)] == ['Of the owner']
    floor_orchestrator.talk(store, OWNER, project, 'Hello')
    told = does(store)[ME]
    assert 'Of the owner' in told and 'For Product alone' not in told and 'Of Bob alone' not in told


def test_a_question_that_waited_for_one_of_them_is_told_to_nobody(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    question(store, 'q1', 'product', '')
    question(store, 'q2', ME, 'bob')
    floor_orchestrator.wake(store)
    assert floor_orchestrator.orchestrator(store, project) is None
    assert store.all('SELECT * FROM messages') == [] and store.all('SELECT * FROM jobs') == []
    assert [one['told'] for one in store.all('SELECT told FROM lead_questions')] == [None, None]


@pytest.mark.parametrize(('lead', 'person'), [('product', ''), (ME, 'bob')])
def test_the_orchestrator_answers_no_question_that_was_for_one_of_them(
    store: Store, project: str, lead: str, person: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    floor_orchestrator.talk(store, OWNER, project, 'Hello')
    does(store)
    question(store, 'q', lead, person)
    there = floor_orchestrator.orchestrator(store, project) or pytest.fail('the orchestrator is not there')
    with pytest.raises(Refused, match='Only the orchestrator this question was asked of'):
        floor_orchestrator.answer_question(store, Who('agent', ME, project, there['id']), 'q', 'This one')
    assert store.one('SELECT answer FROM lead_questions')['answer'] is None
