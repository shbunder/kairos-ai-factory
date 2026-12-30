"""A builder's result counts for the commit its branch had when its session was over, as its machine says it
then (KAI-357). The report of the branches may come later than the push: the result does not wait for it, and
the step is not made void by it. A commit that comes after the session is over still makes the result void,
and a check runs on the commit the result names.
"""

import pytest

from kairos import PROTOCOL, projects, tickets, tickets_write
from kairos.floor import jobs, phases, results, rules, sessions, shared
from kairos.floor.scene import Scene, Wish
from kairos.store import Store, now
from kairos.who import KAIROS, OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
ALLOWS = ['github.com/someone/*']
STATES = [
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
CHECK = {
    'kind': 'command',
    'command': 'make check',
    'minutes': 30,
    'where': 'ticket',
    'branch': '',
    'to': '',
    'one_at_a_time': False,
}
# As on KAI-356: the builder, then the project's check, in one phase.
FLOW = {'building': {'steps': [{'kind': 'agent'}, CHECK], 'back': 'building'}}
OLD, NEW, LATER, FIRST = 'b1e7bf4a' * 5, 'a0811ed7' * 5, 'c0ffee00' * 5, 'f1257000' * 5


def _project(store: Store, workers: dict[str, str] | None = None) -> None:
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS})
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': FLOW,
            'workers': workers or {'building': 'builder'},
            'lands': False,
        },
    )
    tickets_write.add(store, OWNER, 'thing', 'T-1', key='T-1', state='building')
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, branch='story/T-1')


TIMES = {OLD: 1, FIRST: 2, NEW: 3, LATER: 4}  # when each was committed


def _seen(store: Store, commit: str) -> None:
    """The machine reports the branch at this commit, on the server as here."""
    data = {'commit': commit, 'at': TIMES[commit], 'there': {'commit': commit, 'at': TIMES[commit]}}
    store.put(
        'branches', ('project', 'machine', 'name'),
        project='thing', machine='box', name='story/T-1', data=data, seen=now(),
    )  # fmt: skip


def _build(store: Store, commit: str, *, meanwhile: str = '', past: tuple[str, ...] = (NEW, OLD)) -> str:
    """A builder hands in success, and its turn ends: its machine says the commit its folder has then, and the
    commits that one builds on (`past`). `meanwhile`: what the machine reports of the branch as it works."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    sessions.heard(store, 'box', id, {'state': 'working'})
    if meanwhile:
        _seen(store, meanwhile)
    results.finish(store, Who('agent', shared.session(store, id)['name'], 'thing', id), 'success', 'Built.')
    sessions.heard(store, 'box', id, {'state': 'idle', 'commit': commit, 'past': list(past)})
    assert shared.session(store, id)['state'] == 'ended'
    return id


def _commands(store: Store) -> list[dict[str, object]]:
    return store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid")


def _builder_held(store: Store) -> rules.Reason | None:
    wish = Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    return rules.why_not(Scene(store, 'thing'), wish)


def _check_runs_on(store: Store, commit: str) -> None:
    phases.tick(store)
    (job,) = _commands(store)
    assert job['payload']['step'] == 1 and job['payload']['commit'] == commit
    (taken,) = [one for one in jobs.take(store, 'box') if one['kind'] == 'command']
    result = {'outcome': 'success', 'sentence': 'make check passed.', 'output': '', 'commit': commit}
    jobs.finished(store, 'box', taken['id'], result=result)
    assert tickets.get(store, 'thing', 'T-1')['state'] == 'built'


def test_a_push_the_machine_has_not_reported_yet_goes_on_to_the_check_on_the_new_commit(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)  # the commit the branch started from: the push is not reported yet
    _build(store, NEW)
    progress = tickets.get(store, 'thing', 'T-1')['phase_steps']
    assert progress['at'] == 1 and progress['commit'] == NEW
    assert _builder_held(store) is not None  # no second builder: the check is next
    _check_runs_on(store, NEW)


def test_the_report_of_the_new_commit_after_the_session_is_over_does_not_make_it_void(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW)
    _seen(store, NEW)  # the machine's report of the push comes only now
    assert tickets.get(store, 'thing', 'T-1')['phase_steps']['at'] == 1
    _check_runs_on(store, NEW)


def test_the_result_names_the_commit_that_was_pushed(store: Store, project: str) -> None:
    _project(store)
    _seen(store, OLD)
    id = _build(store, NEW)
    assert store.one('SELECT commit_sha FROM results WHERE session = ?', id)['commit_sha'] == NEW


def test_a_commit_pushed_after_the_session_is_over_makes_the_result_void_and_the_board_says_so(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW)
    _seen(store, LATER)  # somebody pushed after the builder was done
    phases.tick(store)
    assert tickets.get(store, 'thing', 'T-1')['phase_steps']['at'] == 0
    assert not _commands(store)  # no check on a commit the builder did not hand in
    why = _builder_held(store)
    assert why is not None and why.rule == rules.LEFT_UNDONE
    assert 'did not hand it on' not in why.text
    assert NEW[:7] in why.text and LATER[:7] in why.text and 'void' in why.text


def _void(store: Store) -> None:
    phases.tick(store)
    assert tickets.get(store, 'thing', 'T-1')['phase_steps']['at'] == 0
    assert not _commands(store)  # no check on a commit that is not the branch's newest
    assert tickets.get(store, 'thing', 'T-1')['state'] == 'building'


def test_a_commit_somebody_else_pushed_before_the_session_is_over_makes_the_result_void(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW, meanwhile=LATER)  # the machine reports it while the builder still works
    _void(store)
    why = _builder_held(store)
    assert why is not None and 'did not hand it on' not in why.text
    assert NEW[:7] in why.text and LATER[:7] in why.text and 'void' in why.text


def test_a_commit_somebody_else_made_earlier_and_pushed_meanwhile_makes_the_result_void_too(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(TIMES, LATER, 1)  # its time says older; the builder's commit does not build on it
    _project(store)
    _seen(store, OLD)
    _build(store, NEW, meanwhile=LATER)
    _void(store)


def test_an_earlier_push_of_the_builder_itself_does_not_make_its_result_void(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    # Its first push is reported while it works, its second one is not yet.
    _build(store, NEW, meanwhile=FIRST, past=(NEW, FIRST, OLD))
    _check_runs_on(store, NEW)


def test_a_machine_that_does_not_say_what_its_commit_builds_on_gets_no_benefit_of_the_doubt(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW, past=())
    _void(store)


def test_a_builder_that_passed_its_step_did_not_leave_its_ticket(store: Store, project: str) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW)
    said = store.all("SELECT kind, text FROM activity WHERE ticket = 'T-1' AND kind IN ('left', 'end')")
    assert said and all('did not hand' not in row['text'] for row in said)


def test_the_old_commit_after_the_new_one_was_seen_makes_it_void(store: Store, project: str) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW)
    _seen(store, NEW)
    phases.tick(store)  # the clock looks at the ticket between two reports of its machine
    _seen(store, OLD)  # the branch was put back on the commit before the builder's
    assert phases.progress_of(store, 'thing', 'T-1', 'building')['at'] == 0


def test_a_second_machine_that_has_not_fetched_the_push_yet_does_not_make_the_step_void(
    store: Store, project: str
) -> None:
    _project(store)
    sessions.hello(store, 'shed', {**BOX, 'name': 'Shed', 'protocol': PROTOCOL, 'repos': ALLOWS})
    _seen(store, OLD)
    _build(store, NEW)
    _seen(store, NEW)
    phases.tick(store)
    # The other machine reports after box, from a fetch of before the push.
    store.put(
        'branches', ('project', 'machine', 'name'), project='thing', machine='shed', name='story/T-1',
        data={'commit': OLD, 'at': 1, 'there': {'commit': OLD, 'at': 1}}, seen=now() + 1,
    )  # fmt: skip
    store.set('machines', {'id': 'shed'}, seen=now() + 1)
    assert phases.progress_of(store, 'thing', 'T-1', 'building')['at'] == 1


# KAI-380: an agent that is the last step of its phase. Its result moves the ticket on at once, so a newer
# commit it did not see must hold it there.
ALONE = {
    'building': {'steps': [{'kind': 'agent'}], 'back': 'building'},
    'built': {'steps': [{'kind': 'agent'}], 'back': 'building'},
}


def _alone(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(FLOW, 'building', ALONE['building'])
    monkeypatch.setitem(FLOW, 'built', ALONE['built'])
    _project(store, {'building': 'builder', 'built': 'reviewer'})


def _state(store: Store) -> str:
    return str(tickets.get(store, 'thing', 'T-1')['state'])


def _held_by(store: Store, role: str, commit: str, newer: str) -> None:
    """The ticket stays, and the board says which newer commit holds it and what happens next."""
    phases.tick(store)
    wish = Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, role)
    why = rules.why_not(Scene(store, 'thing'), wish)
    assert why is not None and why.rule == rules.LEFT_UNDONE
    assert commit[:7] in why.text and newer[:7] in why.text and 'void' in why.text
    assert 'owner or the orchestrator starts' in why.text


def test_an_agent_that_is_the_last_step_does_not_move_its_ticket_past_a_newer_commit(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _alone(store, monkeypatch)
    _seen(store, OLD)
    _build(store, NEW, meanwhile=LATER)  # somebody else pushes while the builder works on NEW
    assert _state(store) == 'building'
    _held_by(store, 'builder', NEW, LATER)


def test_a_commit_pushed_during_the_review_does_not_reach_the_landing_unreviewed(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _alone(store, monkeypatch)
    _seen(store, NEW)
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='built')
    # The reviewer reviews NEW; meanwhile somebody pushes LATER to the branch.
    _build(store, NEW, meanwhile=LATER, past=(NEW, OLD))
    assert _state(store) == 'built'
    _held_by(store, 'reviewer', NEW, LATER)


def test_an_agent_that_is_the_last_step_and_whose_push_is_not_reported_yet_still_passes(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _alone(store, monkeypatch)
    _seen(store, OLD)
    _build(store, NEW)  # the machine still names OLD, which NEW builds on
    assert _state(store) == 'built'


def test_an_agent_that_is_the_last_step_on_the_commit_the_machines_see_passes(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _alone(store, monkeypatch)
    _seen(store, OLD)
    _build(store, NEW, meanwhile=NEW)
    assert _state(store) == 'built'


# KAI-438: a machine that still names a commit the result's own builds on does not make it void, whichever
# machine the hub listens to at that moment.
def _shed(store: Store, commit: str) -> None:
    """A second machine names the branch at this commit."""
    sessions.hello(store, 'shed', {**BOX, 'name': 'Shed', 'protocol': PROTOCOL, 'repos': ALLOWS})
    store.put(
        'branches', ('project', 'machine', 'name'), project='thing', machine='shed', name='story/T-1',
        data={'commit': commit, 'at': TIMES[commit]}, seen=now(),
    )  # fmt: skip


def _gone(store: Store, machine: str) -> None:
    store.set('machines', {'id': machine}, seen=now() - 86400)


def test_the_machine_that_saw_the_push_goes_off_and_the_other_still_names_the_older_commit(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    _shed(store, NEW)  # it fetched the push before the session was over
    _build(store, NEW)
    _gone(store, 'shed')  # now only box counts, which has not looked since
    progress = phases.progress_of(store, 'thing', 'T-1', 'building')
    assert progress['at'] == 1 and not progress['void']
    _check_runs_on(store, NEW)


def test_it_goes_off_after_the_hub_saw_the_push_and_the_older_commit_still_makes_nothing_void(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    _build(store, NEW)
    _shed(store, NEW)
    assert phases.progress_of(store, 'thing', 'T-1', 'building')['at'] == 1
    _gone(store, 'shed')
    assert phases.progress_of(store, 'thing', 'T-1', 'building')['at'] == 1
    _seen(store, LATER)  # a commit that really came after it still does
    assert phases.progress_of(store, 'thing', 'T-1', 'building')['void'] == {'commit': NEW, 'head': LATER}


def test_a_stopped_session_elsewhere_whose_push_is_not_reported_yet_passes(
    store: Store, project: str
) -> None:
    _project(store)
    _seen(store, OLD)
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    sessions.heard(store, 'box', id, {'state': 'working', 'away': True})
    result = {'outcome': 'success', 'summary': 'Built.', 'report': '', 'commit': NEW}
    sessions.heard(store, 'box', id, {'result': result})
    sessions.heard(store, 'box', id, {'state': 'ended', 'away': False, 'past': [NEW, OLD]})
    assert phases.progress_of(store, 'thing', 'T-1', 'building')['at'] == 1
