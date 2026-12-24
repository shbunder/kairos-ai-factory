"""A machine that leaves the factory takes its sessions opened by hand with it, and their tickets are free."""

from kairos import __version__, tickets, tickets_claim, tickets_write
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.store import Store, now
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': __version__}


def test_a_session_opened_by_hand_on_a_removed_machine_ends(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'Paint', key='T-1')
    store.add(
        'sessions', id='by-hand', project=project, machine='box', name='laptop', state='working',
        started=now(), updated=now(),
    )  # fmt: skip
    tickets_claim.claim(store, OWNER, project, 'T-1', 'by-hand')
    floor_sessions.leave(store, 'box')
    assert shared.session(store, 'by-hand')['state'] == 'ended'
    assert tickets.get(store, project, 'T-1')['session'] is None
