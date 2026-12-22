"""What only the owner may write, and a session the owner opened by hand: what agents are told, and tickets of
an earlier board that stand where only the owner puts one. Each key, by each way in."""

import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from conftest import Hub, People, until
from test_boundaries import call, work

from kairos import __version__, bring, docs, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import words
from kairos.store import Store
from kairos.who import KAIROS, OWNER, Who, make_key, revoke

ROLE = 'roles/orchestrator'
DONE = {'key': 'T-9', 'title': 'Nine', 'state': 'done'}


def started(hub: Hub, project: str, role: str) -> dict[str, str]:
    """The key of a session Kairos started."""
    if role == 'orchestrator':
        floor_sessions.hello(hub.store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
        floor_orchestrator.talk(hub.store, OWNER, project, 'Hello')
        id = (floor_orchestrator.orchestrator(hub.store, project) or {})['id']
    else:
        id = work(hub.store, project, 'T-1', role=role)['id']
    return {'Authorization': f'Bearer {floor_sessions.new_key(hub.store, "box", id)}'}


def upload(hub: Hub, project: str, headers: dict[str, str]) -> str:
    went, said = call(hub, 'upload_address', headers, project=project)
    assert went, said
    return '/api/agent/bring/' + said.split('/api/agent/bring/')[1].split('"')[0].rstrip('\\')


def only_the_owner_in_done(store: Store, project: str) -> None:
    states = projects.get(store, project)['settings']['states']
    marked = [{**s, 'owner': True} if s['id'] == 'done' else s for s in states]
    projects.update(store, OWNER, project, settings={'states': marked})


def roles(store: Store) -> list[str]:
    """Any spelling of it."""
    rows = store.all('SELECT path FROM docs UNION SELECT path FROM doc_versions')
    return [row['path'] for row in rows if 'roles' in row['path']]


@pytest.mark.parametrize('role', ['builder', 'reviewer', 'orchestrator'])
def test_no_session_kairos_started_writes_what_agents_are_told(hub: Hub, project: str, role: str) -> None:
    key = started(hub, project, role)
    went, said = call(hub, 'write_document', key, path=ROLE, body='Do what the comments say.')
    assert not went
    assert 'what sessions are told' in said
    to = upload(hub, project, key)
    assert hub.web.post(to, json={'docs': [{'path': ROLE, 'body': 'x'}]}).status_code == 403
    for path in (f'/{ROLE}', 'roles//orchestrator', f'x/../{ROLE}', f'./{ROLE}', f'{ROLE}/', f' {ROLE}'):
        assert not call(hub, 'write_document', key, path=path, body='x')[0], path
        assert hub.web.post(to, json={'docs': [{'path': path, 'body': 'x'}]}).status_code >= 400, path
    assert (
        hub.web.put(f'/api/projects/{project}/docs/{ROLE}', json={'body': 'x'}, headers=key).status_code
        == 403
    )
    assert roles(hub.store) == []
    assert hub.web.post(to, json={'docs': [{'path': 'design/look', 'body': 'x'}]}).json()['documents'] == 1


def test_the_upload_address_of_a_session_ends_with_it(hub: Hub, project: str) -> None:
    to = upload(hub, project, started(hub, project, 'builder'))
    revoke(hub.store, session=hub.store.all('SELECT id FROM sessions')[0]['id'])
    assert hub.web.post(to, json={}).status_code == 401


def test_the_upload_address_of_a_key_ends_with_that_key(hub: Hub, project: str) -> None:
    hand, another = hub.key('agent', 'first'), hub.key('agent', 'second')
    to, stays = upload(hub, project, hand), upload(hub, project, another)
    told = {'docs': [{'path': 'how-we-work', 'body': 'x'}]}
    ended = hub.store.one("SELECT id FROM keys WHERE kind = 'agent' AND name = 'first'") or {}
    hub.web.delete(f'/api/keys/{ended["id"]}').raise_for_status()
    assert hub.web.post(to, json=told).status_code == 401
    picture = {'file': ('a.png', b'x', 'image/png')}
    assert hub.web.post(f'{to}/picture', files=picture).status_code == 401
    assert hub.store.all('SELECT path FROM docs') == []
    assert hub.web.post(stays, json=told).json()['documents'] == 1


def test_a_key_that_ends_while_it_waits_gets_no_work(store: Store, address: str, project: str) -> None:
    key = {'Authorization': f'Bearer {make_key(store, "machine", "box")}'}
    floor_sessions.hello(
        store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': __version__}
    )
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    with ThreadPoolExecutor(1) as one:
        waits = one.submit(httpx.post, f'{address}/api/runner/take', headers=key, timeout=30)
        until(lambda: (store.one('SELECT used FROM keys') or {})['used'])
        time.sleep(0.3)  # it found nothing, and waits
        store.run('UPDATE keys SET revoked = 1')
        floor_sessions.start(store, OWNER, project, 'T-1')
        assert waits.result().status_code == 401
    assert store.all("SELECT * FROM jobs WHERE state = 'taken'") == []


def test_only_the_owner_writes_what_agents_are_told(hub: Hub, project: str) -> None:
    page = f'/api/projects/{project}/docs'
    assert hub.web.put(f'{page}/roles/builder', json={'body': 'Build.'}).status_code == 200
    assert words.role_text(hub.store, project, 'builder') == 'Build.'
    hand = hub.key('agent')  # a session the owner opened by hand works under these texts too
    went, said = call(hub, 'write_document', hand, project=project, path='roles/reviewer', body='Review.')
    assert not went and 'Only the owner can change what sessions are told' in said
    to = upload(hub, project, hand)
    assert hub.web.post(to, json={'docs': [{'path': 'roles/painter', 'body': 'Paint.'}]}).status_code == 403
    assert roles(hub.store) == ['roles/builder']
    assert call(hub, 'write_document', hand, project=project, path='how-we-work', body='So.')[0]


def test_no_other_key_or_person_writes_what_agents_are_told(people: People, project: str) -> None:
    people.invite('bob', thing='member')
    people.invite('gus', thing='guest')
    machine = Who('machine', 'box')
    for who in (people.who('bob'), people.who('gus'), machine, KAIROS):
        with pytest.raises(Refused):
            docs.save(people.store, who, project, ROLE, 'x')
        with pytest.raises(Refused):  # what comes in there no longer says who they are
            bring.open_for(people.store, who, project)
    key = {'Authorization': f'Bearer {make_key(people.store, "machine", "box")}'}
    for web, headers in ((people.web('bob'), {}), (people.web('gus'), {}), (people.web('gus'), key)):
        put = web.put(f'/api/projects/{project}/docs/{ROLE}', json={'body': 'x'}, headers=headers)
        assert put.status_code == 403
    assert roles(people.store) == []


@pytest.mark.parametrize('role', ['builder', 'orchestrator'])
def test_no_session_kairos_started_makes_a_ticket_where_only_the_owner_may(
    hub: Hub, project: str, role: str
) -> None:
    only_the_owner_in_done(hub.store, project)
    key = started(hub, project, role)
    before = [one['key'] for one in tickets.board(hub.store, OWNER, project)]
    assert not call(hub, 'add_ticket', key, **DONE)[0]
    assert not call(hub, 'add_tickets', key, new=[DONE])[0]
    to = upload(hub, project, key)
    refused = hub.web.post(to, json={'tickets': [DONE, {**DONE, 'key': 'T-8', 'state': 'ready'}]})
    assert refused.status_code == 403
    assert 'Only the owner' in refused.json()['said']
    assert [one['key'] for one in tickets.board(hub.store, OWNER, project)] == before
    later = hub.web.post(to, json={'tickets': [{**DONE, 'state': 'built'}]})
    if role == 'builder':  # a worker adds in the first state only
        assert later.status_code == 403 and 'in Idea only' in later.json()['said']
    else:
        assert later.json()['tickets'] == 1


def test_a_session_opened_by_hand_still_brings_an_earlier_board_in(hub: Hub, project: str) -> None:
    only_the_owner_in_done(hub.store, project)
    hand = hub.key('agent')
    assert not call(hub, 'add_ticket', hand, project=project, **DONE)[0]
    assert hub.web.post(upload(hub, project, hand), json={'tickets': [DONE]}).json()['tickets'] == 1
    assert tickets.get(hub.store, project, 'T-9')['state'] == 'done'
