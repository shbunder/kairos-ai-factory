"""Several people, each as themselves: who gets in, what they see, and what stays the owner's."""

import pytest
from conftest import AGENT, People

from kairos import crew
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, signed_in

FRONT_DOOR = {'/api/health', '/api/sign-in', '/api/sign-out'}


def ways(people: People) -> list[tuple[str, str]]:
    """Every address of the hub, with what can be asked of it."""
    found = [(getattr(r, 'path', ''), getattr(r, 'methods', None) or ()) for r in people.app.routes]
    return [(m, path) for path, methods in found if path.startswith('/api') for m in methods]


def test_an_address_that_was_not_invited_gets_nothing(people: People, project: str) -> None:
    people.invite('bob', thing='member')
    eve = people.web('eve')
    for method, path in ways(people):
        if path not in FRONT_DOOR:
            answer = eve.request(method, path.replace('{project}', project), json={})
            assert answer.status_code in (401, 422), f'{method} {path} let a stranger in'
    assert 'eve@example.com was not invited' in eve.get('/api/overview').json()['said']


def test_the_owner_still_is_the_owner(people: People, project: str) -> None:
    assert people.web('ada').get('/api/overview').status_code == 200
    assert people.web('ada').get('/api/keys').status_code == 200


def test_a_sign_in_without_an_address_is_nobody(people: People, store: Store) -> None:
    people.invite('bob')
    for email in ('', None, ' ', '%', 'bob'):
        headers = {'Cf-Access-Jwt-Assertion': people.sign(email=email)}
        assert people.web('x').get('/api/overview', headers=headers).status_code == 401, email
    assert signed_in(store, '') is None


def test_the_owner_invites_by_address_and_ends_it(people: People, project: str) -> None:
    ada = people.web('ada')
    bob = ada.post('/api/people', json={'address': ' Bob@Example.com ', 'name': 'Bob'}).json()
    assert bob['address'] == 'bob@example.com'
    assert ada.put(f'/api/people/{bob["id"]}/projects/{project}', json={'role': 'member'}).status_code == 200
    told = ada.get('/api/people').json()
    assert told['can_come'] is True
    assert told['people'][0]['projects'] == {project: 'member'}
    assert people.who('bob').roles == {project: 'member'}
    ada.put(f'/api/people/{bob["id"]}/projects/{project}', json={'role': ''}).raise_for_status()
    assert people.who('bob').roles == {}
    ada.put(f'/api/people/{bob["id"]}/projects/{project}', json={'role': 'guest'}).raise_for_status()
    ada.delete(f'/api/people/{bob["id"]}').raise_for_status()
    assert people.web('bob').get('/api/overview').status_code == 401
    assert people.store.all('SELECT * FROM members') == []
    # Invited again, the same person, and in no project until the owner says so.
    again = ada.post('/api/people', json={'address': 'bob@example.com', 'name': 'Bob'}).json()
    assert (again['id'], again['projects']) == (bob['id'], {})


def test_there_is_one_owner(people: People, project: str) -> None:
    people.invite('bob', thing='member')
    with pytest.raises(Refused, match='one owner'):
        crew.let_into(people.store, OWNER, people.ids['bob'], project, 'owner')
    with pytest.raises(Refused, match='one owner'):
        crew.invite(people.store, OWNER, 'ADA@example.com', 'Ada', 'ada@example.com')


@pytest.mark.parametrize('name', ['', 'Owner', 'Kairos', 'orchestrator', 'BOB', 'a\nb', 'x' * 61])
def test_a_name_stands_for_one_person(people: People, name: str) -> None:
    people.invite('bob')
    with pytest.raises(Refused, match='name'):
        crew.invite(people.store, OWNER, 'carol@example.com', name)


@pytest.mark.parametrize('address', ['', 'bob', 'bob@', '@example.com', 'a b@example.com', 'a@b@c.com'])
def test_only_an_address_is_invited(store: Store, address: str) -> None:
    with pytest.raises(Refused, match='address'):
        crew.invite(store, OWNER, address, 'Bob')


def test_only_the_owner_says_who_gets_in(people: People, project: str) -> None:
    people.invite('carol')
    people.invite('bob', thing='member')
    for who in (people.who('bob'), AGENT):
        with pytest.raises(Refused, match='Only the owner'):
            crew.invited(people.store, who)
        with pytest.raises(Refused, match='Only the owner'):
            crew.invite(people.store, who, 'dan@example.com', 'Dan')
        with pytest.raises(Refused, match='Only the owner'):
            crew.let_into(people.store, who, people.ids['carol'], project, 'member')
        with pytest.raises(Refused, match='Only the owner'):
            crew.let_go(people.store, who, people.ids['carol'])


def test_somebody_invited_has_no_key_for_the_tools_yet(people: People, project: str) -> None:
    bob = people.invite('bob', thing='member')
    call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'board', 'arguments': {}}}
    with bob:  # the tools only answer while the hub runs
        answer = bob.post('/mcp/', json=call, headers={'Accept': 'application/json, text/event-stream'})
    assert 'for programs' in answer.text
    assert bob.get('/api/agent/project?repo=x').status_code == 403
