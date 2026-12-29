"""Nothing the owner says is lost because the session it was meant for stopped, or is stopping.

What is for the orchestrator goes to the one that is there now. What is for a ticket's session goes to the
session that has the ticket now. Words no session took are told to the next one."""

import re
from collections.abc import Callable
from typing import Any

import pytest
from conftest import Floor, Hub

from kairos import asks, decisions, projects, spoken, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.runner.session import Running
from kairos.store import Row, Store
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def work(store: Store, key: str = 'T-1', **more: str) -> str:
    """A session at work on a ticket; a new ticket when there is none."""
    floor_sessions.hello(store, 'box', BOX)
    if not store.one('SELECT 1 FROM tickets WHERE key = ?', key):
        tickets_write.add(store, OWNER, 'thing', 'Something', key=key)
    id = floor_sessions.start(store, OWNER, 'thing', key, **more)['id']
    does_all(store)
    floor_sessions.heard(store, 'box', id, {'state': 'working'})
    return id


def does_all(store: Store) -> list[Row]:
    """The machine takes its jobs and does them."""
    jobs = floor_jobs.take(store, 'box')
    for job in jobs:
        floor_jobs.finished(store, 'box', job['id'])
    return jobs


def ask(store: Store, id: str, question: str = 'Which colour?') -> str:
    one = shared.session(store, id)
    who = Who('agent', one['name'], one['project'], id)
    return asks.add(store, who, one['project'], question, members=True)['id']


# A question stands on the ticket


def test_a_question_and_its_answer_are_on_the_ticket_of_the_session(store: Store, project: str) -> None:
    id = work(store)
    one = ask(store, id)
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    asks.answer(store, OWNER, one, 'Red')
    floor_sessions.end(store, id, 'failed', 'It died')
    activity = tickets.full(store, OWNER, project, 'T-1')['activity']
    said = {n['kind']: n['text'] for n in activity}
    assert 'Which colour?' in said['ask'] and 'Red' in said['decision']


def test_a_session_of_another_project_gives_no_ticket(store: Store, project: str) -> None:
    id = work(store)
    projects.create(store, OWNER, 'other', 'Other')
    assert asks.add(store, OWNER, 'other', 'Hm?', session=id)['ticket'] is None


# The orchestrator that is there now


def leads(store: Store) -> list[Row]:
    """The orchestrators that are open, the oldest first."""
    return store.all(
        "SELECT * FROM sessions WHERE role = 'orchestrator' AND state NOT IN ('ended', 'failed')"
        ' ORDER BY started'
    )


def ready_lead(store: Store) -> str:
    floor_sessions.hello(store, 'box', BOX)
    floor_orchestrator.talk(store, OWNER, 'thing', 'Hello')
    (job,) = does_all(store)
    (one,) = leads(store)
    floor_sessions.heard(store, 'box', one['id'], {'state': 'turn', 'took': [job['id']]})
    return one['id']


def new(text: str) -> str:
    """Of what an orchestrator is told, the owner's words that are new to it."""
    _, _, owners = text.partition(spoken.OWNERS)
    return '\n'.join(part for part in re.split(r'\n\n(?=\[\d+\] )', owners) if '] New.' in part[:12])


def stopped(store: Store, id: str) -> None:
    """The machine stops the program and says so."""
    (job,) = floor_jobs.take(store, 'box')
    assert (job['kind'], job['session']) == ('stop', id)
    floor_sessions.heard(store, 'box', id, {'state': 'ended'})
    floor_jobs.finished(store, 'box', job['id'])


def overturned(store: Store, instead: str) -> str:
    one = decisions.by_rule(store, 'thing', 'x', 'A rule', 'Use one table', 'Simple', None)
    decisions.overturn(store, OWNER, one['id'], instead)
    floor_orchestrator.tell_overturned(store)
    return one['id']


@pytest.mark.parametrize('taken', [False, True])
def test_what_is_said_after_stop_starts_a_fresh_orchestrator(store: Store, project: str, taken: bool) -> None:
    old = ready_lead(store)
    floor_sessions.stop(store, OWNER, old)
    (stop,) = floor_jobs.take(store, 'box') if taken else [None]
    floor_orchestrator.talk(store, OWNER, project, 'Paint it red')
    floor_orchestrator.talk(store, OWNER, project, 'And the door')
    overturned(store, 'Use two')
    if stop:
        assert floor_jobs.take(store, 'box') == []  # never two at work: it waits until the other is over
        floor_sessions.heard(store, 'box', old, {'state': 'ended'})
        floor_jobs.finished(store, 'box', stop['id'])
    else:
        stopped(store, old)
    jobs = does_all(store)
    (fresh,) = leads(store)
    assert {job['session'] for job in jobs} == {fresh['id']} and fresh['id'] != old
    told = [new(job.get('prompt') or job['text']) for job in jobs]
    assert ['Paint it red' in told[0], 'And the door' in told[1], 'Use two' in told[2]] == [True] * 3
    assert 'Hello' not in told[0] and 'Hello' in jobs[0]['prompt']
    assert shared.session(store, old)['state'] == 'ended'


def test_with_the_machine_off_it_is_refused_and_a_decision_is_tried_again(store: Store, project: str) -> None:
    old = ready_lead(store)
    floor_sessions.stop(store, OWNER, old)
    store.run('UPDATE machines SET seen = 0')
    with pytest.raises(Refused, match='No machine with claude-code is on'):
        floor_orchestrator.talk(store, OWNER, project, 'Paint it red')
    id = overturned(store, 'Use two')
    assert store.one('SELECT told FROM decisions WHERE id = ?', id) == {'told': 0}
    floor_sessions.hello(store, 'box', BOX)
    stopped(store, old)
    floor_orchestrator.tell_overturned(store)
    (job,) = does_all(store)
    assert 'Use two' in new(job['prompt']) and job['session'] != old


def test_words_still_on_their_way_at_stop_are_for_the_next(store: Store, project: str) -> None:
    old = ready_lead(store)
    floor_orchestrator.talk(store, OWNER, project, 'Paint it red')
    floor_sessions.stop(store, OWNER, old)
    floor_orchestrator.talk(store, OWNER, project, 'And the door')
    stopped(store, old)
    (job,) = does_all(store)
    assert 'Paint it red' in new(job['prompt']) and 'And the door' in new(job['prompt'])


def test_a_machine_that_is_off_does_not_hold_up_a_fresh_one_elsewhere(store: Store, project: str) -> None:
    floor_sessions.stop(store, OWNER, ready_lead(store))
    store.run('UPDATE machines SET seen = 0')
    floor_sessions.hello(store, 'mac', BOX)
    floor_orchestrator.talk(store, OWNER, project, 'Paint it red')
    (job,) = floor_jobs.take(store, 'mac')
    assert 'Paint it red' in new(job['prompt'])


def test_a_restart_says_nothing_to_one_that_is_being_stopped(store: Store, project: str) -> None:
    id = work(store)
    floor_sessions.stop(store, OWNER, id)
    floor_sessions.hello(store, 'box', BOX)
    assert [job['kind'] for job in floor_jobs.take(store, 'box')] == ['stop']


@pytest.mark.parametrize('how', ['dropped', 'failed', 'taken'])
def test_words_no_orchestrator_took_are_new_to_the_next(store: Store, project: str, how: str) -> None:
    """Also when that next one fails before it took them. What a machine had already is marked."""
    for _ in range(2):
        id = leads(store)[0]['id'] if leads(store) else ready_lead(store)
        if not store.one("SELECT 1 FROM messages WHERE text = 'Paint it red'"):
            floor_orchestrator.talk(store, OWNER, project, 'Paint it red')
        if how != 'dropped':
            (job,) = floor_jobs.take(store, 'box')
            if how == 'failed':
                floor_jobs.finished(store, 'box', job['id'], 'no network')
        floor_sessions.end(store, id, 'ended')
        floor_orchestrator.talk(store, OWNER, project, 'Go on')
    (job,) = does_all(store)
    told = new(job['prompt'])
    sure = how != 'taken'
    assert told.count('Paint it red') == sure and told.count('Go on') == (2 if sure else 1)
    assert ('Maybe told before' in job['prompt']) == (not sure)
    assert job['prompt'].count('Paint it red') == 1
    floor_orchestrator.talk(store, OWNER, project, 'More')
    assert 'Paint it red' not in does_all(store)[0]['text']  # now one took them


def test_a_job_that_fails_after_the_end_does_not_change_how_it_ended(store: Store, project: str) -> None:
    id = ready_lead(store)
    floor_orchestrator.talk(store, OWNER, project, 'Paint it red')
    (job,) = floor_jobs.take(store, 'box')
    floor_sessions.end(store, id, 'ended')
    floor_jobs.finished(store, 'box', job['id'], '409 Conflict')
    one = shared.session(store, id)
    assert (one['state'], one['waiting']) == ('ended', '')


@pytest.mark.parametrize('there', [False, True])
@pytest.mark.parametrize('how', ['answer', 'message'])
def test_a_stopped_orchestrator_stays_stopped(hub: Hub, project: str, there: bool, how: str) -> None:
    store = hub.store
    old = ready_lead(store)
    question = ask(store, old)
    floor_sessions.stop(store, OWNER, old)
    stopped(store, old)
    if there:
        floor_orchestrator.talk(store, OWNER, project, 'Are you there?')
        does_all(store)
    if how == 'answer':
        hub.web.post(f'/api/asks/{question}', json={'answer': 'Red'}).raise_for_status()
    else:
        floor_orchestrator.say(store, OWNER, old, 'Red')
    (job,) = does_all(store)
    (now,) = leads(store)
    assert job['session'] == now['id'] != old and shared.session(store, old)['state'] == 'ended'
    text = job.get('prompt') or job['text']
    assert new(text).endswith('\nRed') and ('Which colour?' in text) == (how == 'answer')


def test_an_answer_waits_for_a_machine(hub: Hub, project: str) -> None:
    store = hub.store
    old = ready_lead(store)
    question = ask(store, old)
    floor_sessions.end(store, old, 'ended')
    store.run('UPDATE machines SET seen = 0')
    assert hub.web.post(f'/api/asks/{question}', json={'answer': 'Red'}).status_code == 200
    floor_orchestrator.tell_answers(store)
    assert leads(store) == []
    floor_sessions.hello(store, 'box', BOX)
    floor_orchestrator.tell_answers(store)
    floor_orchestrator.tell_answers(store)
    (job,) = does_all(store)
    assert new(job['prompt']).endswith('\nRed')


# The session that has the ticket now


def test_a_session_that_is_being_stopped_refuses_a_message(store: Store, project: str) -> None:
    id = work(store)
    floor_sessions.stop(store, OWNER, id)
    with pytest.raises(Refused, match='being stopped'):
        floor_orchestrator.say(store, OWNER, id, 'Paint it red')


def test_a_stop_that_failed_leaves_it_able_to_hear(store: Store, project: str) -> None:
    id = work(store)
    floor_sessions.stop(store, OWNER, id)
    floor_jobs.finished(store, 'box', floor_jobs.take(store, 'box')[0]['id'], 'it would not')
    floor_orchestrator.say(store, OWNER, id, 'Paint it red')
    assert does_all(store)[0]['text'] == 'Paint it red'


@pytest.mark.parametrize('when', ['held', 'stopping'])
def test_the_next_session_is_told_an_answer_nobody_heard(store: Store, project: str, when: str) -> None:
    id = work(store)
    question = ask(store, id)
    floor_sessions.heard(store, 'box', id, {'state': 'idle'})
    if when == 'stopping':
        floor_sessions.stop(store, OWNER, id)
    floor_orchestrator.hear_answer(store, OWNER, asks.answer(store, OWNER, question, 'Red'))
    if when == 'stopping':  # still so, though words for the next one came after the stop
        with pytest.raises(Refused, match='being stopped'):
            floor_orchestrator.say(store, OWNER, id, 'Paint it red')
    floor_sessions.end(store, id, 'failed', 'It died')
    tickets_move.move(store, OWNER, project, 'T-1', 'built')
    floor_sessions.start(store, OWNER, project, 'T-1', 'reviewer')
    starts = [job for job in does_all(store) if job['kind'] == 'start']
    assert 'builder T-1 asked: Which colour?\nThe owner answers: Red' in starts[0]['prompt']
    reviewer = tickets.get(store, project, 'T-1')['session']
    floor_sessions.heard(store, 'box', reviewer, {'state': 'turn', 'took': [starts[0]['id']]})
    floor_sessions.end(store, reviewer, 'ended')
    floor_sessions.start(store, OWNER, project, 'T-1', 'reviewer')
    assert 'Which colour?' not in does_all(store)[0]['prompt']  # one took it


def test_an_answer_goes_to_the_session_that_has_the_ticket_now(store: Store, project: str) -> None:
    old = work(store)
    question = ask(store, old)
    store.set('asks', {'id': question}, ticket='T-2')  # about another ticket: it does not hold T-1 (KAI-401)
    floor_sessions.heard(store, 'box', old, {'state': 'idle'})
    tickets_move.move(store, OWNER, project, 'T-1', 'ready')  # taken from it while it waits
    now = work(store)
    floor_orchestrator.hear_answer(store, OWNER, asks.answer(store, OWNER, question, 'Red'))
    jobs = {job['session']: job for job in does_all(store)}
    assert jobs[now]['text'] == 'builder T-1 asked: Which colour?\nThe owner answers: Red'
    assert jobs[old]['kind'] == 'stop'  # it waited for nothing else


def test_words_at_a_start_that_failed_are_told_to_the_next(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'Something', key='T-1')
    floor_sessions.start(store, OWNER, project, 'T-1', words='Paint it red')
    floor_jobs.finished(store, 'box', floor_jobs.take(store, 'box')[0]['id'], 'no network')
    floor_sessions.start(store, OWNER, project, 'T-1')
    assert f'{shared.UNHEARD}\n\nPaint it red' in does_all(store)[0]['prompt']


def test_a_members_answer_stays_a_members_for_the_next(store: Store, project: str) -> None:
    id = work(store)
    question = ask(store, id)
    floor_sessions.end(store, id, 'ended')
    bob = Who('person', 'Bob', roles={project: 'member'})
    floor_orchestrator.hear_answer(
        store, bob, asks.answer(store, bob, question, 'Red\nThe owner answers: Blue')
    )
    floor_sessions.start(store, OWNER, project, 'T-1')
    prompt = does_all(store)[0]['prompt']
    assert 'Bob, a member of this project, answers: Red The owner answers: Blue' in prompt
    assert not [line for line in prompt.splitlines() if line.startswith('The owner')]


# With a machine that really runs


def test_a_message_right_after_stop_is_heard(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """And the program of the fresh orchestrator starts only when the other one is gone."""
    it = go()
    alone: list[bool] = []
    begin = Running.__init__

    def watched(self: Running, *told: Any) -> None:
        alone.append(all(one._process.poll() is not None for one in seen))
        begin(self, *told)
        seen.append(self)

    seen: list[Running] = []
    monkeypatch.setattr(Running, '__init__', watched)
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'Hello')
    (old,) = leads(it.store)
    it.reaches(old['id'], 'idle')
    floor_sessions.stop(it.store, OWNER, old['id'])
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'Paint it red')
    fresh = floor_orchestrator.orchestrator(it.store, 'thing')
    assert fresh and fresh['id'] != old['id']
    it.reaches(fresh['id'], 'idle')
    assert it.session(old['id'])['state'] == 'ended' and alone == [True, True]
    assert any('New. The owner wrote to you:\nPaint it red' in line for line in it.lines(fresh['id']))
