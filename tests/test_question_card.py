"""A question to the owner is a card: one click answers, and the first valid answer wins. An answer that
is kept (its machine is off, or the session waits for a place) is on its way, and the card says for what,
until a session has heard it. An answer is taken back, and the card opens again with the reason, only when
nobody can ever hear it or waking the session really failed; then nothing of it is kept. The owner's answer
is a decision of the owner; a member's is not, and its words are told under the member's name."""

import pytest
from conftest import Hub
from test_boundaries import BOX, as_session, work

from kairos import asks, crew, decisions, hearing, tickets_move
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import words as floor_words
from kairos.store import Row, Store
from kairos.who import OWNER, Who


def question(hub: Hub, project: str, key: str = 'T-1', advised: str = 'Yes') -> tuple[Row, Row]:
    one = work(hub.store, project, key)
    ask = asks.add(
        hub.store, as_session(one), project, 'Ship it?', 'The tests pass.', ['Yes', 'No'], session=one['id'],
        advised=advised, members=True,
    )  # fmt: skip
    return one, ask


def machine_off(store: Store) -> None:
    store.run('UPDATE machines SET seen = 0')


def machine_on(store: Store) -> None:
    store.run('UPDATE machines SET seen = ?', 9e12)


def decided(store: Store, id: str) -> list[Row]:
    """The owner's decision and its line in what happened, both for this question."""
    rows = store.all('SELECT * FROM decisions WHERE ask = ?', id)
    return [*rows, *store.all("SELECT * FROM activity WHERE ask = ? AND kind = 'decision'", id)]


def words_of(store: Store, id: str) -> list[Row]:
    """The jobs that bring words to a session: not its start."""
    return store.all("SELECT * FROM jobs WHERE session = ? AND kind != 'start' ORDER BY rowid", id)


def test_the_advised_option_is_one_of_the_options(hub: Hub, project: str) -> None:
    with pytest.raises(Refused, match='one of the options'):
        question(hub, project, advised='Maybe')


def test_advised_is_optional(store: Store, project: str) -> None:
    one = work(store, project, 'T-1')
    ask = asks.add(
        store, as_session(one), project, 'Ship it?', options=['Yes', 'No'], session=one['id'], members=True
    )
    assert ask['advised'] == ''
    assert asks.add(store, as_session(one), project, 'Plain?', session=one['id'])['options'] == []


def test_one_click_wakes_the_session_that_asked_and_is_the_owners_decision(hub: Hub, project: str) -> None:
    one, ask = question(hub, project)
    assert asks.get(hub.store, ask['id'])['advised'] == 'Yes'
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 200
    told = [row['text'] for row in floor_sessions.log(hub.store, OWNER, one['id'])]
    assert any('Yes' in text and 'owner answers' in text for text in told)
    (decision,) = decisions.every(hub.store, OWNER, project)
    assert decision['ask'] == ask['id'] and decision['decided_by'] == crew.OWNER
    assert decision['options'] == ['Yes', 'No']


def test_the_first_valid_answer_wins(hub: Hub, project: str) -> None:
    _, ask = question(hub, project)
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'}).status_code == 200
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 409
    assert asks.get(hub.store, ask['id'])['answer'] == 'No'


def test_an_answer_nobody_can_ever_hear_is_not_kept_and_the_card_says_why(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    floor_sessions.end(store, one['id'], 'ended')
    store.set('sessions', {'id': one['id']}, schedule='morning')  # a session on a schedule: its line stops
    jobs_before = store.all('SELECT id FROM jobs ORDER BY id')
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'})
    assert response.status_code == 409 and 'its next one comes at its time' in response.text
    again = asks.get(store, ask['id'])
    assert again['answered'] is None and again['answer'] is None
    assert 'its next one comes at its time' in again['refused']
    assert [row['id'] for row in asks.waiting(store, OWNER, project)] == [ask['id']]
    # Nothing of the answer is left on the ticket: no decision, no line in what happened, no job.
    assert decided(store, ask['id']) == []
    assert store.all('SELECT id FROM jobs ORDER BY id') == jobs_before
    assert decisions.every(store, OWNER, project) == []


def test_an_answer_whose_waking_failed_is_not_kept_and_the_card_says_why(
    hub: Hub, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, ask = question(hub, project)

    def broken(*args: object) -> None:
        raise Refused('The job for the session could not be made.', 409)

    for module in (
        floor_orchestrator,
        floor_words,
        floor_sessions,
    ):  # each part that hands a job to a machine
        monkeypatch.setattr(module, '_job', broken)  # its answer cannot be handed to its machine
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'})
    assert response.status_code == 409 and 'could not be made' in response.text
    again = asks.get(hub.store, ask['id'])
    assert again['answered'] is None and 'could not be made' in again['refused']
    assert decided(hub.store, ask['id']) == []
    assert decisions.every(hub.store, OWNER, project) == []


def test_an_answer_that_waits_for_a_machine_is_on_its_way_and_not_taken_back(hub: Hub, project: str) -> None:
    store = hub.store
    _, ask = question(hub, project)
    machine_off(store)
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'})
    assert response.status_code == 200
    kept = asks.get(store, ask['id'])
    assert kept['answer'] == 'No' and kept['refused'] == ''
    (waiting,) = floor_orchestrator.on_its_way(store, OWNER, project)
    assert waiting['waits'] == 'it waits for its machine to be on'
    assert asks.waiting(store, OWNER, project) == []  # no longer a question for the owner
    machine_on(store)  # its machine is back and takes the answer
    store.run("UPDATE jobs SET state = 'heard'")
    assert floor_orchestrator.on_its_way(store, OWNER, project) == []


def test_an_answer_is_never_taken_back_while_the_session_can_hear_it(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    store.set('sessions', {'id': one['id']}, state='held')  # waits for a place: kept, not refused
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 200
    assert asks.get(store, ask['id'])['refused'] == ''


def test_a_members_answer_is_not_recorded_as_the_owners_decision(hub: Hub, project: str) -> None:
    _, ask = question(hub, project)
    member = Who('person', 'bob', roles={project: 'member'})
    assert decisions.from_answer(hub.store, member, ask) is None
    assert decisions.every(hub.store, OWNER, project) == []


def test_a_members_words_reach_the_session_under_the_members_name(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    member = Who('person', 'bob', roles={project: 'member'})
    assert floor_orchestrator.answer_card(store, member, ask['id'], 'Yes')['answer'] == 'Yes'
    words = words_of(store, one['id'])[-1]['payload']['text']
    assert 'bob, a member of this project, answers: Yes' in words
    assert 'The owner answers' not in words
    assert decisions.every(store, OWNER, project) == []


def test_an_answer_that_reaches_the_session_clears_the_reason(store: Store, project: str) -> None:
    one = work(store, project, 'T-1')
    ask = asks.add(
        store, as_session(one), project, 'Ship it?', options=['Yes'], session=one['id'], members=True
    )
    asks.untake(store, ask['id'], 'Its machine is off, so it cannot be woken.')
    assert asks.get(store, ask['id'])['refused']
    answered = asks.answer(store, OWNER, ask['id'], 'Yes')
    assert answered['refused'] == ''


def test_the_clock_leaves_a_refused_answer_alone(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    floor_sessions.end(store, one['id'], 'ended')
    store.set('sessions', {'id': one['id']}, schedule='morning')
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 409
    floor_orchestrator.tell_answers(store)
    floor_orchestrator.tell_answers(store)
    assert decided(store, ask['id']) == [] and words_of(store, one['id']) == []
    assert 'its next one comes at its time' in asks.get(store, ask['id'])['refused']


def test_the_clock_does_not_tell_a_kept_answer_twice(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    machine_off(store)
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'}).status_code == 200
    job = words_of(store, one['id'])[-1]
    floor_orchestrator.tell_answers(store)  # its machine is still off
    machine_on(store)
    floor_orchestrator.tell_answers(store)
    floor_orchestrator.tell_answers(store)
    assert [row['id'] for row in words_of(store, one['id'])] == [job['id']]
    assert asks.get(store, ask['id'])['job'] == job['id']
    assert len(decided(store, ask['id'])) == 2  # the decision and its line, once each


def lead_question(store: Store, project: str) -> str:
    """A question of the orchestrator, a lead of the project, on a machine that is on."""
    store.put(
        'sessions', ('id',), id='lead', project=project, machine='box', role='orchestrator', name='lead',
        lead_of='', state='idle', ours=1, started=0, updated=0,
    )  # fmt: skip
    floor_sessions.hello(store, 'box', BOX)
    ask = asks.add(
        store, Who('agent', 'lead', project, 'lead'), project, 'Which colour?', options=['Navy'],
        session='lead',
    )  # fmt: skip
    return ask['id']


def test_a_kept_answer_of_a_lead_is_told_when_its_machine_is_back(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = lead_question(store, project)

    def cannot_start(*args: object) -> None:
        raise Refused('The lead cannot start yet.', 409)

    monkeypatch.setattr(
        floor_orchestrator, '_tell_orchestrator', cannot_start
    )  # no place for the lead yet: kept
    assert floor_orchestrator.answer_card(store, OWNER, id, 'Navy')['answer'] == 'Navy'
    kept = asks.get(store, id)
    assert kept['told'] == 0 and kept['refused'] == ''
    assert [row['id'] for row in floor_orchestrator.on_its_way(store, OWNER, project)] == [id]
    (waiting,) = floor_orchestrator.on_its_way(store, OWNER, project)
    assert waiting['waits'] == 'it waits for its session to take it'
    monkeypatch.undo()  # the lead can start now
    floor_orchestrator.tell_answers(store)
    assert asks.get(store, id)['told'] == 1
    assert any('Navy' in str(job['payload']) for job in words_of(store, 'lead'))
    assert [row['id'] for row in floor_orchestrator.on_its_way(store, OWNER, project)] == [
        id
    ]  # not heard yet


def test_a_kept_answer_of_a_lead_says_that_its_machine_is_off(store: Store, project: str) -> None:
    id = lead_question(store, project)
    machine_off(store)
    floor_orchestrator.answer_card(store, OWNER, id, 'Navy')
    (waiting,) = floor_orchestrator.on_its_way(store, OWNER, project)
    assert waiting['waits'] == 'it waits for its machine to be on'
    machine_on(store)
    (back,) = floor_orchestrator.on_its_way(store, OWNER, project)
    assert back['waits'] == 'it waits for its session to take it'  # now it is the session that takes it


def test_a_kept_answer_whose_waking_fails_later_is_taken_back_in_one_step(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    id = lead_question(store, project)

    def cannot_start(*args: object) -> None:
        raise Refused('The lead cannot start yet.', 409)

    monkeypatch.setattr(floor_orchestrator, '_tell_orchestrator', cannot_start)
    floor_orchestrator.answer_card(store, OWNER, id, 'Navy')
    assert decided(store, id)  # kept: its decision and its line are there

    def broken(*args: object) -> None:
        raise Refused('The lead could not be started.', 409)

    monkeypatch.undo()
    monkeypatch.setattr(
        floor_orchestrator, 'hear_answer', broken
    )  # the waking fails when the clock comes round
    floor_orchestrator.tell_answers(store)
    again = asks.get(store, id)
    assert again['answered'] is None and 'could not be started' in again['refused']
    assert decided(store, id) == []
    assert decisions.every(store, OWNER, project) == []


def test_an_answer_stays_on_the_card_until_the_next_session_hears_it(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    machine_off(store)
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'}).status_code == 200
    floor_sessions.end(store, one['id'], 'ended')  # the asking session is over before it heard the answer
    assert asks.waiting(store, OWNER, project) == []
    (waiting,) = floor_orchestrator.on_its_way(store, OWNER, project)
    assert (
        waiting['waits'] == 'nobody is there to hear it now: the next session on T-1 hears it when it starts'
    )
    assert waiting['refused'] == ''
    # The next session on the ticket takes it up: the words are passed on, and the card follows them.
    machine_on(store)
    nxt = floor_sessions.start(store, OWNER, project, 'T-1', machine='box')
    assert nxt['id'] != one['id']
    floor_jobs.take(store, 'box')
    (passed,) = floor_orchestrator.on_its_way(store, OWNER, project)
    assert passed['job'] != waiting['job'] and passed['waits'] == 'it waits for its session to take it'
    job = store.one('SELECT * FROM jobs WHERE id = ?', passed['job'])
    assert job['session'] == nxt['id'] and job['state'] != hearing.HEARD
    hearing.happens(store, 'sign', [job])  # the agent read it
    assert floor_orchestrator.on_its_way(store, OWNER, project) == []


def test_a_kept_answer_is_taken_back_with_its_job_when_its_session_goes_on_a_schedule(
    hub: Hub, project: str
) -> None:
    store = hub.store
    one, ask = question(hub, project)
    machine_off(store)
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'}).status_code == 200
    job = words_of(store, one['id'])[-1]
    floor_sessions.end(store, one['id'], 'ended')  # it heard nothing: its job is missed
    store.set('sessions', {'id': one['id']}, schedule='morning')  # and its next one is at its time
    assert store.one('SELECT state FROM jobs WHERE id = ?', job['id'])['state'] == hearing.MISSED
    floor_orchestrator.tell_answers(store)
    again = asks.get(store, ask['id'])
    assert again['answered'] is None and 'its next one comes at its time' in again['refused']
    assert decided(store, ask['id']) == []
    assert store.one('SELECT 1 FROM jobs WHERE id = ?', job['id']) is None
    assert [row['id'] for row in asks.waiting(store, OWNER, project)] == [ask['id']]


def test_taking_an_answer_back_removes_its_decision_its_line_and_its_job_in_one_step(
    hub: Hub, project: str
) -> None:
    store = hub.store
    one, ask = question(hub, project)
    machine_off(store)
    hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'})
    (job,) = words_of(store, one['id'])[-1:]
    asks.untake(store, ask['id'], 'Nobody can hear it.')
    again = asks.get(store, ask['id'])
    assert again['answered'] is None and again['refused'] == 'Nobody can hear it.'
    assert decided(store, ask['id']) == []
    assert store.one('SELECT 1 FROM jobs WHERE id = ?', job['id']) is None


def test_an_answer_for_a_closed_ticket_is_not_kept_on_its_way(hub: Hub, project: str) -> None:
    one, ask = question(hub, project)
    tickets_move.move(hub.store, OWNER, project, 'T-1', 'done')
    floor_sessions.end(hub.store, one['id'], 'ended')
    with pytest.raises(Refused, match='closed'):
        floor_orchestrator.answer_card(hub.store, OWNER, ask['id'], 'No')
    assert asks.get(hub.store, ask['id'])['answer'] is None
    assert floor_orchestrator.on_its_way(hub.store, OWNER, project) == []


def test_the_session_that_asked_hears_the_answer_when_its_ticket_is_closed_already(
    hub: Hub, project: str
) -> None:
    store = hub.store
    one, ask = question(hub, project)
    floor_jobs.take(store, 'box')
    store.set('sessions', {'id': one['id']}, state='working')
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    assert floor_orchestrator.answer_card(store, OWNER, ask['id'], 'No')['answer'] == 'No'
    assert 'The owner answers: No' in words_of(store, one['id'])[-1]['payload']['text']


def test_an_answer_kept_for_a_session_that_ends_on_a_closed_ticket_is_taken_back(
    hub: Hub, project: str
) -> None:
    store = hub.store
    one, ask = question(hub, project)
    machine_off(store)
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    floor_orchestrator.answer_card(store, OWNER, ask['id'], 'No')  # its session can hear it once it is back
    floor_orchestrator.tell_answers(store)
    assert asks.get(store, ask['id'])['answer'] == 'No'
    floor_sessions.end(store, one['id'], 'ended')  # it is over, and heard nothing
    floor_orchestrator.tell_answers(store)
    assert asks.get(store, ask['id'])['answer'] is None
    assert 'closed' in asks.get(store, ask['id'])['refused']
    assert floor_orchestrator.on_its_way(store, OWNER, project) == []


@pytest.mark.parametrize('ours', [1, 0])
def test_an_answer_no_session_waits_for_is_kept_and_its_card_says_so(
    hub: Hub, project: str, ours: int
) -> None:
    """The session that asked is over and has no ticket: one of Kairos, answered by a member, who wakes
    none, or one opened by hand, which nobody but its person can wake."""
    store = hub.store
    floor_sessions.hello(store, 'box', BOX)
    store.add(
        'sessions', id='over', project=project, machine='box', role='builder', name='over', state='ended',
        ours=ours, started=0, updated=0,
    )  # fmt: skip
    asker = Who('agent', 'builder', project, 'over')
    ask = asks.add(store, asker, project, 'Blue?', options=['Yes', 'No'], members=True)
    who = Who('person', 'bob', roles={project: 'member'}) if ours else OWNER
    floor_orchestrator.answer_card(store, who, ask['id'], 'Yes')
    for _ in range(2):  # and it stays so when the clock comes round
        kept = asks.get(store, ask['id'])
        assert kept['answer'] == 'Yes' and kept['refused'] == ''
        (card,) = hub.web.get('/api/overview').json()['on_its_way']
        assert (card['id'], card['nobody'], card['waits']) == (ask['id'], True, '')
        assert floor_jobs.take(store, 'box') == []
        assert store.one('SELECT state FROM sessions WHERE id = ?', 'over')['state'] == 'ended'
        floor_orchestrator.tell_answers(store)


def test_an_answer_a_session_can_still_hear_does_not_say_that_nobody_waits(hub: Hub, project: str) -> None:
    one, ask = question(hub, project)
    machine_off(hub.store)
    floor_orchestrator.answer_card(hub.store, OWNER, ask['id'], 'No')
    assert [a['nobody'] for a in floor_orchestrator.on_its_way(hub.store, OWNER, project)] == [False]
    floor_sessions.end(hub.store, one['id'], 'ended')  # the next session on its ticket hears it
    assert [a['nobody'] for a in floor_orchestrator.on_its_way(hub.store, OWNER, project)] == [False]
