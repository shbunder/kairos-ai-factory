"""KAI-201: an earlier board comes in as it stood only for the owner, or a session the owner opened by hand.

That is how the skill onboard brings a board in. A member's key, or a session of a member, gets the same
limits as any add; so does a session Kairos started.
"""

import pytest
from conftest import People

from kairos import bring, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions
from kairos.store import Store
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
OLD = {'tickets': [{'key': 'T-1', 'title': 'Old', 'state': 'done'}]}


def brought(store: Store, opener: Who, project: str, told: dict) -> dict[str, int]:
    """What the upload address of `opener` takes in, as the hub's road does it."""
    return bring.take(store, bring.who_brings(store, bring.open_for(store, opener, project)), told)


def by_hand(store: Store, project: str) -> Who:
    return who_has(store, make_key(store, 'agent', 'laptop', project)) or pytest.fail('no key')


def members(people: People, project: str, name: str = 'bob') -> Who:
    people.invite(name, **{project: 'member'})
    key = make_key(people.store, 'agent', 'laptop', project, person=people.ids[name])
    return who_has(people.store, key) or pytest.fail('no key')


def session_of_kairos(store: Store, project: str) -> Who:
    sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'Work', key='T-9')
    id = sessions.start(store, OWNER, project, 'T-9', '')['id']
    return who_has(store, make_key(store, 'agent', 'a session', project, id)) or pytest.fail('no key')


def test_the_owners_own_key_brings_an_earlier_board_in_as_it_stood(store: Store, project: str) -> None:
    assert brought(store, OWNER, project, OLD)['tickets'] == 1
    assert tickets.get(store, project, 'T-1')['state'] == 'done'


def test_a_session_the_owner_opened_by_hand_brings_it_in_too(store: Store, project: str) -> None:
    assert brought(store, by_hand(store, project), project, OLD)['tickets'] == 1
    assert tickets.get(store, project, 'T-1')['state'] == 'done'


def test_a_members_key_gets_the_limits_on_an_earlier_board(people: People, project: str) -> None:
    store = people.store
    bob = members(people, project)
    with pytest.raises(Refused, match='Nobody adds a ticket in Done'):
        brought(store, bob, project, OLD)
    with pytest.raises(Refused, match='Nobody adds a ticket in Done'):
        tickets_write.add(store, bob, project, 'Old', key='T-1', state='done', history=True)
    assert tickets.board(store, OWNER, project) == []


def test_a_members_key_may_not_bring_an_earlier_ticket_into_the_owners_state(
    people: People, project: str
) -> None:
    store = people.store
    states = projects.get(store, project)['settings']['states']
    marked = [{**s, 'owner': True} if s['id'] == 'ready' else s for s in states]
    projects.update(store, OWNER, project, settings={'states': marked})
    told = {'tickets': [{'key': 'T-1', 'title': 'Old', 'state': 'ready'}]}
    with pytest.raises(Refused, match='Only the owner'):
        brought(store, members(people, project), project, told)
    assert tickets.board(store, OWNER, project) == []


def test_a_members_key_gets_the_limit_of_a_state_on_an_earlier_board(people: People, project: str) -> None:
    told = {'tickets': [{'key': f'T-{n}', 'title': 'Old', 'state': 'building'} for n in range(1, 6)]}
    with pytest.raises(Refused, match='Building is full'):
        brought(people.store, members(people, project), project, told)
    assert tickets.board(people.store, OWNER, project) == []


def test_a_session_kairos_started_brings_no_earlier_board_past_a_closed_state(
    store: Store, project: str
) -> None:
    with pytest.raises(Refused, match='Nobody adds a ticket in Done'):
        brought(store, session_of_kairos(store, project), project, OLD)
    assert [t['key'] for t in tickets.board(store, OWNER, project)] == ['T-9']
