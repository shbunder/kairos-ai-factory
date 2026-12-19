"""A question to the owner is a card: one click answers. The first valid answer wins and wakes exactly the
session that asked. Where that cannot be, the answer is taken back and the card opens again with the reason.
The owner's answer is a decision of the owner; a member's is not."""

from collections.abc import Callable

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


@pytest.mark.parametrize(
    ('how', 'reason'),
    [
        (lambda store, one: floor.end(store, one['id'], 'ended'), 'has ended'),
        (lambda store, one: store.set('machines', {'id': 'box'}, seen=0), 'machine is off'),
    ],
)
def test_an_answer_that_cannot_wake_the_session_is_taken_back(
    hub: Hub, project: str, how: Callable[[Store, Row], object], reason: str
) -> None:
    one, ask = question(hub, project)
    how(hub.store, one)
    response = hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': 'Yes'})
    assert response.status_code == 409 and reason in response.text
    again = asks.get(hub.store, ask['id'])
    assert again['answered'] is None and again['answer'] is None
    assert reason in again['refused']
    assert [row['id'] for row in asks.waiting(hub.store, OWNER, project)] == [ask['id']]
    assert decisions.every(hub.store, OWNER, project) == []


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
