"""Every session on a ticket ends with a result, and the ticket shows it. A session hands in its own with
`finish`: success or failed, one sentence, and a report. Kairos keeps the commit, the machine, the time
and how long. A session that ends without one, that crashes, or whose start is refused, gets "could not run"
with the reason."""

import pytest

from kairos import tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import results, sessions, shared
from kairos.store import Store, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 2, 'has': ['linux']}


def ticket(store: Store, project: str, key: str) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, state='ready')


def as_session(store: Store, project: str, id: str) -> Who:
    """What the program of the session itself says with its own key."""
    return Who('agent', shared.session(store, id)['name'], project, id)


def started(store: Store, project: str, key: str = 'T-1') -> str:
    sessions.hello(store, 'box', BOX)
    ticket(store, project, key)
    return sessions.start(store, OWNER, project, key, machine='box')['id']


def results_of(store: Store, project: str, key: str = 'T-1') -> list[dict]:
    return tickets.full(store, OWNER, project, key)['results']


def box_has_commit(store: Store, project: str, branch: str, commit: str) -> None:
    store.add(
        'branches', project=project, machine='box', name=branch, data={'commit': commit, 'at': 1}, seen=now()
    )


def test_a_result_handed_in_stands_on_the_ticket_with_its_report_and_commit(
    store: Store, project: str
) -> None:
    id = started(store, project)
    box_has_commit(store, project, 'story/T-1', 'abc1234')
    results.finish(
        store, as_session(store, project, id), 'success', 'It builds and the check passes.', 'Ran make check.'
    )

    [kept] = results_of(store, project)
    assert kept['outcome'] == 'success'
    assert kept['summary'] == 'It builds and the check passes.'
    assert kept['report'] == 'Ran make check.'
    assert kept['commit_sha'] == 'abc1234'
    assert kept['machine'] == 'box' and kept['session'] == id
    assert kept['seconds'] >= 0 and kept['at'] > 0


def test_a_failed_result_is_kept_as_handed_in(store: Store, project: str) -> None:
    id = started(store, project)
    results.finish(
        store, as_session(store, project, id), 'failed', 'The check fails on one test.', 'Log below.'
    )
    assert results_of(store, project)[0]['outcome'] == 'failed'


def test_a_session_that_ends_without_a_result_gets_could_not_run_with_the_reason(
    store: Store, project: str
) -> None:
    id = started(store, project)
    sessions.end(store, id, 'ended', 'The owner stopped it.')

    [kept] = results_of(store, project)
    assert kept['outcome'] == 'could_not_run'
    assert 'ended without a result' in kept['summary'] and 'The owner stopped it.' in kept['summary']
    assert kept['machine'] == 'box'


def test_a_session_that_crashes_gets_could_not_run_with_the_reason(store: Store, project: str) -> None:
    id = started(store, project)
    store.set('sessions', {'id': id}, state='working', said='I began the build.')  # it started and said so
    sessions.end(store, id, 'failed', 'The process was killed.', reason='other')

    [kept] = results_of(store, project)
    assert kept['outcome'] == 'could_not_run'
    assert 'the session failed' in kept['summary'] and 'The process was killed.' in kept['summary']


def test_a_start_that_is_refused_gets_could_not_run_with_the_reason(store: Store, project: str) -> None:
    id = started(store, project)
    assert shared.session(store, id)['said'] == ''  # the start was not seen to go on: nothing was said
    sessions.end(store, id, 'failed', 'Claude Code is not signed in.', reason='sign_in')

    [kept] = results_of(store, project)
    assert kept['outcome'] == 'could_not_run'
    assert 'its start was refused' in kept['summary'] and 'not signed in' in kept['summary']


def test_a_result_handed_in_is_not_replaced_when_the_session_ends(store: Store, project: str) -> None:
    id = started(store, project)
    results.finish(store, as_session(store, project, id), 'success', 'Done.')
    sessions.end(store, id, 'ended', 'Stopped after it handed in.')

    [kept] = results_of(store, project)
    assert kept['outcome'] == 'success'


def test_a_session_hands_in_one_result_only(store: Store, project: str) -> None:
    id = started(store, project)
    me = as_session(store, project, id)
    results.finish(store, me, 'success', 'Done.')
    with pytest.raises(Refused, match='handed in its result already'):
        results.finish(store, me, 'failed', 'Changed my mind.')
    assert len(results_of(store, project)) == 1


def test_a_session_hands_in_a_result_for_its_own_ticket_only(store: Store, project: str) -> None:
    sessions.hello(store, 'box', BOX)
    ticket(store, project, 'T-1')
    ticket(store, project, 'T-2')
    one = sessions.start(store, OWNER, project, 'T-1', machine='box')['id']
    two = sessions.start(store, OWNER, project, 'T-2', machine='box')['id']

    results.finish(store, as_session(store, project, two), 'success', 'The second one is done.')
    assert results_of(store, project, 'T-1') == []
    assert [r['session'] for r in results_of(store, project, 'T-2')] == [two]
    assert one != two


def test_only_a_session_on_a_ticket_hands_in_a_result(store: Store, project: str) -> None:
    started(store, project)
    with pytest.raises(Refused, match='Only a session that works on a ticket'):
        results.finish(store, OWNER, 'success', 'Done.')
    with pytest.raises(Refused, match='Only a session that works on a ticket'):
        results.finish(store, Who('agent', 'a laptop', project), 'success', 'Done.')


def test_the_outcome_is_success_or_failed_and_the_summary_is_a_sentence(store: Store, project: str) -> None:
    id = started(store, project)
    me = as_session(store, project, id)
    with pytest.raises(Refused, match='success or failed'):
        results.finish(store, me, 'could_not_run', 'Kairos says that, not the session.')
    with pytest.raises(Refused, match='one sentence'):
        results.finish(store, me, 'success', '   ')
    assert results_of(store, project) == []


def test_a_session_that_is_over_cannot_hand_in_a_result(store: Store, project: str) -> None:
    id = started(store, project)
    sessions.end(store, id, 'ended', 'Over.')
    with pytest.raises(Refused, match='That session is over'):
        results.finish(store, as_session(store, project, id), 'success', 'Late.')
    assert [r['outcome'] for r in results_of(store, project)] == ['could_not_run']


def test_results_of_a_ticket_are_kept_and_the_newest_comes_first(store: Store, project: str) -> None:
    first = started(store, project)
    results.finish(store, as_session(store, project, first), 'failed', 'First round failed.')
    sessions.end(store, first, 'ended', 'Over.')
    second = sessions.start(store, OWNER, project, 'T-1', machine='box')['id']
    results.finish(store, as_session(store, project, second), 'success', 'Second round is done.')

    kept = results_of(store, project)
    assert [r['summary'] for r in kept] == ['Second round is done.', 'First round failed.']


CLOUD_RESULT = {'outcome': 'success', 'summary': 'It builds.', 'report': 'Ran it.', 'commit': 'abc1234'}


def test_a_cloud_sessions_result_is_written_when_the_session_ends_not_before(
    store: Store, project: str
) -> None:
    id = started(store, project)
    sessions.heard(store, 'box', id, {'result': CLOUD_RESULT})  # its machine tells it, at the end of a turn
    assert results_of(store, project) == []  # a turn that ends is not the end of the session

    sessions.end(store, id, 'ended')
    [kept] = results_of(store, project)
    assert (kept['outcome'], kept['summary'], kept['report']) == ('success', 'It builds.', 'Ran it.')
    assert kept['commit_sha'] == 'abc1234'  # the commit the machine fetched, not one it last reported


def test_the_last_turn_of_a_cloud_session_is_its_result(store: Store, project: str) -> None:
    id = started(store, project)
    results.hold(store, id, {'missing': 'its last message holds no result in the form.'})
    results.hold(store, id, CLOUD_RESULT)
    sessions.end(store, id, 'ended')
    [kept] = results_of(store, project)
    assert kept['outcome'] == 'success'


def test_a_cloud_session_without_a_result_is_could_not_run_with_the_reason(
    store: Store, project: str
) -> None:
    id = started(store, project)
    results.hold(store, id, {'missing': 'its last message holds no result in the form.'})
    sessions.end(store, id, 'ended')
    [kept] = results_of(store, project)
    assert kept['outcome'] == 'could_not_run'
    assert kept['summary'].endswith('Reason: its last message holds no result in the form.')


def test_a_cloud_result_without_a_commit_the_machine_fetched_is_not_a_result(
    store: Store, project: str
) -> None:
    id = started(store, project)
    results.hold(store, id, {**CLOUD_RESULT, 'commit': 'not-a-commit'})
    sessions.end(store, id, 'ended')
    [kept] = results_of(store, project)
    assert kept['outcome'] == 'could_not_run' and 'commit' in kept['summary']
