"""The owner's session that no machine sees is in Who is at work while it has a ticket."""

from kairos import tickets_claim, tickets_write
from kairos.floor import sessions as floor_sessions
from kairos.store import Store
from kairos.who import OWNER


def test_the_owners_session_no_machine_sees_is_at_work(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Something', key='T-1')
    tickets_claim.claim(store, OWNER, project, 'T-1', 'by-hand')
    listed = [one for one in floor_sessions.sessions(store, OWNER, project) if one['id'] == 'by-hand']
    assert [one['state'] for one in listed] == ['working']
    assert [one['ticket'] for one in listed] == ['T-1']
