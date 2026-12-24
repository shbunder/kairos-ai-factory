"""A ticket claimed by a session that no machine and no hook ever told about is free again after a while. A
claim made just before the session's first report still holds, and so does one of a session that was seen."""

import pytest
from conftest import AGENT, People
from test_behind import theirs
from test_state import REPO

from kairos import byhand, tickets, tickets_claim, tickets_write
from kairos.floor import shared
from kairos.store import Store, now
from kairos.who import OWNER, Who, who_has


def claimed(store: Store, project: str, ago: float, who: Who = OWNER) -> None:
    """Claimed the way a session does it, and then `ago` seconds pass."""
    tickets_write.add(store, OWNER, project, 'Something', key='T-1')
    tickets_claim.claim(store, who, project, 'T-1', 'ghost')
    store.run('UPDATE tickets SET updated = ?', now() - ago)
    store.run('UPDATE sessions SET started = ?, updated = ?', now() - ago, now() - ago)


def round_of_the_clock(store: Store) -> list[str]:
    byhand.tidy(store)
    return tickets_claim.free_unseen(store)


@pytest.mark.parametrize('who', [OWNER, AGENT], ids=['owner', 'key'])
def test_a_claim_nobody_reports_is_freed_and_its_session_is_over(
    store: Store, project: str, who: Who
) -> None:
    claimed(store, project, 31 * 60, who)
    assert round_of_the_clock(store) == ['T-1']
    assert tickets.get(store, project, 'T-1')['session'] is None
    one = shared.session(store, 'ghost')
    assert (one['state'], one['ticket']) == ('ended', None)  # not in Who is at work any more
    assert round_of_the_clock(store) == []  # once
    tickets_claim.claim(store, OWNER, project, 'T-1', 'another')
    assert tickets.get(store, project, 'T-1')['session'] == 'another'


def test_a_members_claim_nobody_reports_is_freed_too(people: People, project: str) -> None:
    store = people.store
    people.invite('bob', thing='member')
    bob = who_has(store, theirs(people, 'bob')) or pytest.fail('no key')
    claimed(store, project, 31 * 60, bob)
    assert round_of_the_clock(store) == ['T-1']
    assert shared.session(store, 'ghost')['state'] == 'ended'


def test_a_claim_just_before_the_first_report_still_holds(store: Store, project: str) -> None:
    claimed(store, project, 29 * 60)
    assert round_of_the_clock(store) == []
    assert tickets.get(store, project, 'T-1')['session'] == 'ghost'


def test_a_session_whose_hook_told_about_it_keeps_its_claim(store: Store, project: str) -> None:
    claimed(store, project, 31 * 60, AGENT)
    assert byhand.heard(store, AGENT, {'id': 'ghost', 'state': 'idle', 'repo': REPO})
    assert round_of_the_clock(store) == []
    assert tickets.get(store, project, 'T-1')['session'] == 'ghost'


def test_a_session_a_machine_reports_keeps_its_claim(store: Store, project: str) -> None:
    claimed(store, project, 31 * 60)
    store.set('sessions', {'id': 'ghost'}, machine='box')
    assert round_of_the_clock(store) == []
    assert tickets.get(store, project, 'T-1')['session'] == 'ghost'


def test_one_that_reports_after_its_claim_was_freed_is_at_work_again(store: Store, project: str) -> None:
    claimed(store, project, 31 * 60, AGENT)
    round_of_the_clock(store)
    assert byhand.heard(store, AGENT, {'id': 'ghost', 'state': 'working', 'repo': REPO})
    assert shared.session(store, 'ghost')['state'] == 'working'
    tickets_claim.claim(store, AGENT, project, 'T-1', 'ghost')
    assert tickets.get(store, project, 'T-1')['session'] == 'ghost'
