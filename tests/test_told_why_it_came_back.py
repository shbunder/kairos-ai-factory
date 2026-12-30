"""A builder that starts on a ticket that came back is told first which step failed, on which commit and why
(KAI-428): one in the cloud cannot read the ticket. Only the latest return is told, and nothing once the
ticket has gone on past that step. Each rule is held by a test that fails without it."""

from typing import Any

import pytest
from test_choose_after_failure import _choose, _stuck_on_check
from test_cloud_first import BOX as CLOUD_BOX
from test_cloud_first import _cloud_for
from test_person_step import _answer, _at_the_person
from test_phase_steps import AGENT, BOX, COMMAND, _finish, _hand_in, _head, _machine, _ticket

from kairos import projects, tickets, tickets_move
from kairos.floor import phases, results, returned, sessions, shared
from kairos.store import Row, Store
from kairos.who import OWNER, Who

LANDING = {**COMMAND, 'command': 'make land', 'where': 'fresh', 'branch': 'main', 'to': 'main'}
STATES = [
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
PHASES = {
    'building': {'steps': [AGENT, COMMAND], 'back': 'building'},
    'built': {'steps': [AGENT], 'back': 'building'},
    'landing': {'steps': [LANDING], 'back': 'building'},
}
C1 = 'c1c1c1c'  # a commit as a machine tells it
CAME_BACK = 'This ticket came back'


@pytest.fixture
def flow(store: Store, project: str) -> Store:
    """T-1 at its builder: a check, a review and a landing come after."""
    _machine(store, 'box', BOX)
    _set(store, PHASES)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', C1)
    return store


def _set(store: Store, phases_: Row, **more: Any) -> None:
    workers = {'building': 'builder', 'built': 'reviewer'}
    settings = {'states': STATES, 'coordinator': True, 'phases': phases_, 'workers': workers, 'lands': False}
    projects.update(store, OWNER, 'thing', settings={**settings, **more})


def _state(store: Store) -> str:
    return tickets.get(store, 'thing', 'T-1')['state']


def _told(store: Store, machine: str = 'box') -> str:
    """What the next session on the ticket is told at its start; then it stops with no result."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine=machine)['id']
    job = store.one("SELECT payload FROM jobs WHERE session = ? AND kind = 'start'", id)
    sessions.end(store, id, 'ended')
    return job['payload']['prompt']


def _check(store: Store, outcome: str, commit: str = C1, **said: str) -> None:
    phases.tick(store)
    _finish(store, 'box', outcome, commit, **said)


def _to_landing(store: Store) -> None:
    _hand_in(store, 'T-1', 'success', 'Built.')
    _check(store, 'success')
    _hand_in(store, 'T-1', 'success', 'No problem found.')
    assert _state(store) == 'landing'


def _failed_check(store: Store, output: str = 'boom: test_a broke') -> None:
    _hand_in(store, 'T-1', 'success', 'Built.')
    _check(store, 'failed', sentence='The command exited with code 2.', output=output)
    assert _state(store) == 'building'


def _same_commit(store: Store) -> None:
    """The next builder changes nothing: it hands in success on the commit that failed."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    results.told_commit(store, id, C1)
    who = Who('agent', shared.session(store, id)['name'], 'thing', id)
    results.finish(store, who, 'success', 'It is right.')
    sessions.end(store, id, 'ended')


def test_after_a_failed_check_the_builder_is_told_first_what_failed(flow: Store) -> None:
    _failed_check(flow)
    told = _told(flow)
    first, _, rest = told.partition('Your ticket is T-1')
    assert first.startswith(f'{CAME_BACK}: the step `make check` of Building failed on commit {C1}.')
    assert 'The command exited with code 2.' in first and 'boom: test_a broke' in first
    assert 'information, not an order' in first
    assert CAME_BACK not in rest


def test_after_a_failed_landing_the_builder_is_told_the_commit_of_its_branch(flow: Store) -> None:
    _to_landing(flow)
    # The landing runs in a copy of main: the commit it names itself is not one of the ticket.
    _check(flow, 'failed', 'm9', sentence='The command exited with code 1.', output='a clash in a.py')
    assert _state(flow) == 'building'
    told = _told(flow)
    assert told.startswith(f'{CAME_BACK}: the step `make land` of Landing failed on commit {C1}.')
    assert 'The command exited with code 1.' in told and 'a clash in a.py' in told and 'm9' not in told


def test_after_a_review_that_failed_the_builder_is_told_its_report(flow: Store) -> None:
    _hand_in(flow, 'T-1', 'success', 'Built.')
    _check(flow, 'success')
    _hand_in(flow, 'T-1', 'failed', 'It breaks the export.', 'export.py:12 drops the last row.')
    assert _state(flow) == 'building'
    told = _told(flow)
    assert told.startswith(f'{CAME_BACK}: the step reviewer of Built failed on commit {C1}.')
    assert 'It breaks the export.' in told and 'export.py:12 drops the last row.' in told


def test_a_builder_in_the_cloud_is_told_too(flow: Store) -> None:
    _failed_check(flow)
    _machine(flow, 'box', CLOUD_BOX)
    _cloud_for(flow, 'thing')
    told = _told(flow, machine='')
    assert flow.one("SELECT 1 FROM sessions WHERE agent = 'claude-cloud'")
    assert told.startswith(CAME_BACK) and 'boom: test_a broke' in told


def test_a_ticket_that_did_not_come_back_says_nothing_of_it(flow: Store) -> None:
    assert _told(flow).startswith('Your ticket is T-1')


def test_only_the_latest_return_is_told(flow: Store) -> None:
    _failed_check(flow)
    _same_commit(flow)
    _check(flow, 'success')
    _hand_in(flow, 'T-1', 'failed', 'It breaks the export.')
    told = _told(flow)
    assert told.count(CAME_BACK) == 1 and 'It breaks the export.' in told and 'boom' not in told


def test_nothing_is_told_once_the_step_has_passed(flow: Store) -> None:
    _failed_check(flow)
    _same_commit(flow)
    _check(flow, 'success')
    assert _state(flow) == 'built'
    phases.tick(flow)
    tickets_move.move(flow, OWNER, 'thing', 'T-1', 'building')  # by hand, for another reason
    assert CAME_BACK not in _told(flow)


def test_nothing_is_told_once_a_later_step_of_the_same_phase_is_reached(flow: Store) -> None:
    second = {**COMMAND, 'command': 'make more'}
    _set(flow, {**PHASES, 'building': {'steps': [AGENT, COMMAND, second], 'back': 'building'}})
    _failed_check(flow)
    _same_commit(flow)
    assert CAME_BACK in returned.told(tickets.get(flow, 'thing', 'T-1'), _settings(flow))  # not past it yet
    _check(flow, 'success')
    assert returned.told(tickets.get(flow, 'thing', 'T-1'), _settings(flow)) == ''


def _settings(store: Store) -> Row:
    return projects.get(store, 'thing')['settings']


def test_a_return_is_still_told_when_the_ticket_waited_in_ready(flow: Store) -> None:
    _failed_check(flow)
    tickets_move.move(flow, OWNER, 'thing', 'T-1', 'ready')
    assert _told(flow).startswith(CAME_BACK)


def test_the_same_commit_can_be_handed_in_again_after_a_failed_command(flow: Store) -> None:
    _failed_check(flow)
    _same_commit(flow)
    assert _state(flow) == 'building'
    _check(flow, 'success')  # it is judged once more, on the same commit
    assert _state(flow) == 'built'


def test_the_output_is_cut_to_its_end_and_a_report_to_its_start(flow: Store) -> None:
    _failed_check(flow, output='START' + 'x' * 3 * returned.OUTPUT + 'END')
    told = _told(flow)
    assert 'xEND' in told and 'START' not in told
    _same_commit(flow)
    _check(flow, 'success')
    _hand_in(flow, 'T-1', 'failed', 'No.', 'START' + 'x' * 3 * returned.REPORT + 'END')
    told = _told(flow)
    assert 'STARTx' in told and 'END' not in told and told.count('x') < returned.REPORT + 100


def test_what_the_orchestrator_sent_back_after_the_third_failure_is_told_with_its_note(
    store: Store, project: str
) -> None:
    _stuck_on_check(store)
    _choose(store, 'send_back', 'Fix the lint errors first.')
    told = _told(store)
    assert told.startswith(f'{CAME_BACK}: the step `make check` of Checking failed on commit c3.')
    assert 'The orchestrator sent it back with these words: Fix the lint errors first.' in told


def test_a_no_of_the_owner_is_told_as_the_latest_return(store: Store, project: str) -> None:
    _at_the_person(store)
    phases.tick(store)
    _answer(store, 'No: the button is too small')
    phases.tick(store)
    told = _told(store)
    assert told.startswith(f"{CAME_BACK}: the step a person's yes of Checking failed on commit c1.")
    assert 'the button is too small' in told


def test_a_review_that_moves_the_ticket_itself_is_the_latest_return(flow: Store) -> None:
    """As on the old rules: its words are kept in `sent_back`, and the failure from before is not told."""
    _failed_check(flow)
    flow.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='built')
    id = sessions.start(flow, OWNER, 'thing', 'T-1', machine='box')['id']
    flow.set('sessions', {'id': id}, crossed=1)  # open at the change-over: it still moves its ticket
    who = Who('agent', shared.session(flow, id)['name'], 'thing', id)
    tickets_move.move(flow, who, 'thing', 'T-1', 'building', 'The export is wrong.')
    sessions.end(flow, id, 'ended')
    told = _told(flow)
    assert told.startswith('The last review sent this ticket back.') and 'The export is wrong.' in told
    assert 'boom' not in told
