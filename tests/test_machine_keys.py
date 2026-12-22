"""A machine may have more than one key. Ending one of them leaves its sessions at work; ending the last one
ends them, as before."""

from conftest import Hub

from kairos import tickets, tickets_write
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.store import Store, now
from kairos.who import OWNER, make_key

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def working_on_box(store: Store, project: str) -> str:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'Build it', key='T-1', state='building')
    store.add(
        'sessions', id='builder', project=project, ticket='T-1', machine='box', role='builder',
        name='builder T-1', state='working', ours=1, started=now(), updated=now(),
    )  # fmt: skip
    store.set('tickets', {'project': project, 'key': 'T-1'}, session='builder')
    return 'builder'


def key_ids(store: Store) -> list[str]:
    return [
        row['id']
        for row in store.all("SELECT id FROM keys WHERE kind = 'machine' AND name = 'box' AND revoked = 0")
    ]


def test_ending_one_of_two_keys_leaves_the_sessions_of_its_machine_at_work(hub: Hub, project: str) -> None:
    make_key(hub.store, 'machine', 'box')
    make_key(hub.store, 'machine', 'box')
    working_on_box(hub.store, project)
    hub.web.delete(f'/api/keys/{key_ids(hub.store)[0]}').raise_for_status()
    assert len(key_ids(hub.store)) == 1
    one = shared.session(hub.store, 'builder')
    assert one['state'] == 'working' and one['waiting'] == ''
    assert tickets.get(hub.store, project, 'T-1')['session'] == 'builder'


def test_ending_the_last_key_of_a_machine_ends_its_sessions_as_before(hub: Hub, project: str) -> None:
    make_key(hub.store, 'machine', 'box')
    make_key(hub.store, 'machine', 'box')
    working_on_box(hub.store, project)
    for id in key_ids(hub.store):
        hub.web.delete(f'/api/keys/{id}').raise_for_status()
    one = shared.session(hub.store, 'builder')
    assert one['state'] == 'ended'
    assert 'no longer works for the factory' in one['waiting']
