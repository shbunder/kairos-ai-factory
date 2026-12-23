"""A ticket claimed by a session that no machine reports is free again after a while; a claim made just before
the session's first report still holds."""

from kairos import tickets, tickets_claim, tickets_write
from kairos.store import Store, now
from kairos.who import OWNER


def claimed_by_ghost(store: Store, project: str, updated: float) -> None:
    tickets_write.add(store, OWNER, project, 'Something', key='T-1')
    store.set('tickets', {'project': project, 'key': 'T-1'}, session='ghost', updated=updated)


def test_a_claim_no_machine_reports_is_freed_after_a_while(store: Store, project: str) -> None:
    claimed_by_ghost(store, project, now() - 31 * 60)
    assert tickets_claim.free_unseen(store) == ['T-1']
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_a_claim_just_before_the_first_report_still_holds(store: Store, project: str) -> None:
    claimed_by_ghost(store, project, now())
    assert tickets_claim.free_unseen(store) == []
    assert tickets.get(store, project, 'T-1')['session'] == 'ghost'


def test_a_session_a_machine_reports_keeps_its_claim(store: Store, project: str) -> None:
    claimed_by_ghost(store, project, now() - 31 * 60)
    store.add(
        'sessions', id='ghost', project=project, machine='box', name='a builder', state='working',
        started=now(), updated=now(),
    )  # fmt: skip
    assert tickets_claim.free_unseen(store) == []
    assert tickets.get(store, project, 'T-1')['session'] == 'ghost'
