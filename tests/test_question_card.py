"""A question to the owner is a card: one click answers, and the first valid answer wins. An answer
that is kept (its machine is off, or the session waits for a place) is on its way, and the card says
for what. An answer is taken back, and the card opens again with the reason, only when nobody can
ever hear it or waking the session really failed. The owner's answer is a decision of the owner; a
member's is not."""

import pytest
from conftest import Hub
from test_boundaries import as_session, work

from kairos import asks, crew, decisions, floor
from kairos.errors import Refused
from kairos.store import Row, Store
from kairos.who import OWNER, Who


def question(hub: Hub, project: str, key: str = 'T-1', advised: str = 'Yes') -> tuple[Row, Row]:
    one = work(hub.store, project, key)
    ask = asks.add(
        hub.store, as_session(one), project, 'Ship it?', 'The tests pass.', ['Yes', 'No'], session=one['id'],
        advised=advised,
    )  # fmt: skip
    return one, ask


def test_the_advised_option_is_one_of_the_options(hub: Hub, project: str) -> None:
    with pytest.raises(Refused, match='one of the options'):
        question(hub, project, advised='Maybe')


def test_advised_is_optional(store: Store, project: str) -> None:
    one = work(store, project, 'T-1')
    ask = asks.add(store, as_session(one), project, 'Ship it?', options=['Yes', 'No'], session=one['id'])
    assert ask['advised'] == ''
    assert asks.add(store, as_session(one), project, 'Plain?', session=one['id'])['options'] == []


def test_one_click_wakes_the_session_that_asked_and_is_the_owners_decision(hub: Hub, project: str) -> None:
    one, ask = question(hub, project)
    assert asks.get(hub.store, ask['id'])['advised'] == 'Yes'
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 200
    told = [row['text'] for row in floor.log(hub.store, OWNER, one['id'])]
    assert any('Yes' in text and 'owner answers' in text for text in told)
    (decision,) = decisions.every(hub.store, OWNER, project)
    assert decision['ask'] == ask['id'] and decision['decided_by'] == crew.OWNER
    assert decision['options'] == ['Yes', 'No']


def test_the_first_valid_answer_wins(hub: Hub, project: str) -> None:
    _, ask = question(hub, project)
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'}).status_code == 200
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 409
    assert asks.get(hub.store, ask['id'])['answer'] == 'No'


def test_an_answer_nobody_can_ever_hear_is_taken_back_with_the_reason(hub: Hub, project: str) -> None:
    one, ask = question(hub, project)
    floor.end(hub.store, one['id'], 'ended')
    hub.store.set(
        'sessions', {'id': one['id']}, schedule='morning'
    )  # a session on a schedule: its line stops
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'})
    assert response.status_code == 409 and 'its next one comes at its time' in response.text
    again = asks.get(hub.store, ask['id'])
    assert again['answered'] is None and again['answer'] is None
    assert 'its next one comes at its time' in again['refused']
    assert [row['id'] for row in asks.waiting(hub.store, OWNER, project)] == [ask['id']]
    assert decisions.every(hub.store, OWNER, project) == []


def test_an_answer_whose_waking_failed_is_taken_back_with_the_reason(
    hub: Hub, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, ask = question(hub, project)

    def broken(*args: object) -> None:
        raise Refused('The job for the session could not be made.', 409)

    monkeypatch.setattr(floor, '_job', broken)  # its kept answer cannot be handed to its machine
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'})
    assert response.status_code == 409 and 'could not be made' in response.text
    again = asks.get(hub.store, ask['id'])
    assert again['answered'] is None and 'could not be made' in again['refused']
    assert decisions.every(hub.store, OWNER, project) == []


def test_an_answer_that_waits_for_a_machine_is_on_its_way_and_not_taken_back(hub: Hub, project: str) -> None:
    store = hub.store
    _, ask = question(hub, project)
    store.run('UPDATE machines SET seen = 0')  # its machine is off
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'No'})
    assert response.status_code == 200
    kept = asks.get(store, ask['id'])
    assert kept['answer'] == 'No' and kept['refused'] == ''
    assert kept['waits'] == 'its machine to be on'
    assert [row['id'] for row in asks.on_its_way(store, OWNER, project)] == [ask['id']]
    assert asks.waiting(store, OWNER, project) == []  # no longer a question for the owner
    store.run('UPDATE machines SET seen = ?', 9e12)  # its machine is back and takes the answer
    store.run("UPDATE jobs SET state = 'done'")
    assert asks.on_its_way(store, OWNER, project) == []


def test_an_answer_is_never_taken_back_while_the_session_can_hear_it(hub: Hub, project: str) -> None:
    store = hub.store
    one, ask = question(hub, project)
    store.set(
        'sessions', {'id': one['id']}, state='held'
    )  # waits for a place: the answer is kept, not refused
    assert hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'}).status_code == 200
    assert asks.get(store, ask['id'])['refused'] == ''


def test_a_members_answer_is_not_recorded_as_the_owners_decision(hub: Hub, project: str) -> None:
    _, ask = question(hub, project)
    member = Who('person', 'bob', roles={project: 'member'})
    assert decisions.from_answer(hub.store, member, ask) is None
    assert decisions.every(hub.store, OWNER, project) == []


def test_an_answer_that_reaches_the_session_clears_the_reason(store: Store, project: str) -> None:
    one = work(store, project, 'T-1')
    ask = asks.add(store, as_session(one), project, 'Ship it?', options=['Yes'], session=one['id'])
    asks.refuse(store, ask['id'], 'Its machine is off, so it cannot be woken.')
    assert asks.get(store, ask['id'])['refused']
    answered = asks.answer(store, OWNER, ask['id'], 'Yes')
    assert answered['refused'] == ''
