"""The whole check runs at most twice for a ticket (KAI-360): once by the flow and once at landing. A
builder leaves it to the command after it, a reviewer is given its result, a next review gets the commit
of the last, and a fourth review does not start by itself. Each test reads what a session is really
given at its start, and fails without its rule."""

import pytest
from test_phase_steps import (
    AGENT,
    BOX,
    COMMAND,
    STATES,
    _command_jobs,
    _finish,
    _head,
    _machine,
    _progress,
    _state,
    _ticket,
)

from kairos import projects
from kairos.floor import handout, phases, results, sessions, shared
from kairos.store import Row, Store
from kairos.who import OWNER, Who

LEAVES = 'The whole check is not yours'
OWN = 'The whole check is yours'
PASSED = 'The check of the flow passed on commit'
NONE = 'The flow has no passing check on the commit this branch is at. Run the whole check yourself'
BEFORE = 'This ticket was reviewed before'


def _set(store: Store, *after: Row) -> None:
    """A builder, with these steps after it in its phase, then a reviewer. T-1 is at the builder, on c1."""
    _machine(store, 'box', BOX)
    flow = {
        'building': {'steps': [AGENT, *after], 'back': 'building'},
        'checking': {'steps': [AGENT], 'back': 'building'},
    }
    projects.update(
        store, OWNER, 'thing',
        settings={
            'states': STATES, 'coordinator': True, 'phases': flow, 'check': 'make check',
            'workers': {'building': 'builder', 'checking': 'reviewer'},
        },
    )  # fmt: skip
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')


def _start(store: Store) -> tuple[str, str]:
    """The next agent of T-1 starts: its session, and the words it is given."""
    id = sessions.start(store, OWNER, 'thing', 'T-1', machine='box')['id']
    job = store.one("SELECT payload FROM jobs WHERE kind = 'start' AND session = ?", id)
    assert job is not None
    return id, job['payload']['prompt']


def _end(store: Store, id: str, outcome: str, commit: str, summary: str, report: str = '') -> None:
    who = Who('agent', shared.session(store, id)['name'], 'thing', id)
    results.finish(store, who, outcome, summary, report)
    results.told_commit(store, id, commit)
    results.at_end(store, id)
    sessions.end(store, id, 'ended')


def _at_review(store: Store, commit: str = 'c1') -> None:
    _head(store, 'box', 'story/T-1', commit)
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')


def _built_and_checked(store: Store) -> None:
    id, _ = _start(store)
    _end(store, id, 'success', 'c1', 'Built.')
    phases.tick(store)
    _finish(store, 'box', 'success', 'c1', output='3012 passed')
    assert _state(store, 'T-1') == 'checking'


def test_a_builder_leaves_the_whole_check_to_the_command_after_it(store: Store, project: str) -> None:
    _set(store, COMMAND)
    _, text = _start(store)
    assert LEAVES in text and 'Kairos runs `make check`' in text and OWN not in text
    assert 'only the tests of what you changed, and the linter' in text


def test_a_command_saved_without_a_branch_to_move_judges_the_ticket(store: Store, project: str) -> None:
    """`to` may be left out in the settings, as `change_project` can save it."""
    _set(store, {k: v for k, v in COMMAND.items() if k != 'to'})
    _, text = _start(store)
    assert LEAVES in text and OWN not in text


@pytest.mark.parametrize(
    'after',
    [
        (),
        ({**COMMAND, 'command': 'make land', 'to': 'main'},),
        ({**COMMAND, 'where': 'fresh', 'branch': 'main'},),
    ],
)
def test_a_builder_with_no_command_that_judges_its_branch_runs_the_whole_check(
    store: Store, project: str, after: tuple[Row, ...]
) -> None:
    _set(store, *after)
    _, text = _start(store)
    assert OWN in text and LEAVES not in text


def test_a_reviewer_is_given_the_result_of_the_check_on_this_commit(store: Store, project: str) -> None:
    _set(store, COMMAND)
    _built_and_checked(store)
    _, text = _start(store)
    assert f'{PASSED} c1' in text and '`make check`: The command success.' in text and '3012 passed' in text
    assert 'Do not run the whole check again' in text and NONE not in text


def test_a_reviewer_runs_the_whole_check_when_the_flow_has_none(store: Store, project: str) -> None:
    _set(store)
    _at_review(store)
    _, text = _start(store)
    assert NONE in text and PASSED not in text


def test_a_check_that_passed_on_an_earlier_commit_is_none_on_this_one(store: Store, project: str) -> None:
    _set(store, COMMAND)
    _built_and_checked(store)
    _at_review(store, 'c2')
    _, text = _start(store)
    assert NONE in text and PASSED not in text


def test_a_check_that_failed_last_on_this_commit_is_no_pass(store: Store, project: str) -> None:
    _set(store, COMMAND)
    _built_and_checked(store)
    (job,) = _command_jobs(store)
    failed = {**job['payload'], 'result': {**job['payload']['result'], 'outcome': 'failed'}}
    store.add(
        'jobs', id='later', machine='box', kind='command', session='', state='failed', payload=failed,
        created=job['created'] + 1,
    )  # fmt: skip
    _, text = _start(store)
    assert NONE in text and PASSED not in text


def test_a_second_review_gets_the_commit_of_the_first_and_what_it_said(store: Store, project: str) -> None:
    _set(store)
    _at_review(store)
    id, first = _start(store)
    assert BEFORE not in first
    _end(store, id, 'failed', 'c1', 'The export drops a row.', 'export.py:12 skips the last row.')
    assert _state(store, 'T-1') == 'building'
    _at_review(store, 'c2')
    _, second = _start(store)
    assert f'{BEFORE}. The last review judged commit c1.' in second
    assert 'Look only at what changed since that commit' in second
    assert 'The export drops a row.' in second and 'export.py:12 skips the last row.' in second


def test_a_builders_result_during_a_review_is_no_review(store: Store, project: str) -> None:
    _set(store)
    _at_review(store)
    store.add(
        'results', session='b', project='thing', ticket='T-1', role='builder', outcome='success',
        summary='Answered.', report='', commit_sha='c1', state='checking', at=1.0,
    )  # fmt: skip
    _, text = _start(store)
    assert BEFORE not in text


def test_a_project_on_its_old_rules_is_told_nothing_of_it(store: Store, project: str) -> None:
    _set(store, COMMAND)
    store.set('projects', {'id': 'thing'}, flow='old')
    _, text = _start(store)
    assert LEAVES not in text and OWN not in text


def test_a_fourth_review_does_not_start_by_itself(store: Store, project: str) -> None:
    _set(store)
    for commit in ('c1', 'c2', 'c3'):
        _at_review(store, commit)
        assert handout.hand_out(store) == ['thing/T-1']  # this review starts by itself
        (one,) = store.all("SELECT id, role FROM sessions WHERE state NOT IN ('ended', 'failed')")
        assert one['role'] == 'reviewer'
        _end(store, one['id'], 'failed', commit, f'Something is wrong in {commit}.')
        if commit != 'c3':  # sent back; its builder hands the repair on
            assert _state(store, 'T-1') == 'building'
            id, _ = _start(store)
            _end(store, id, 'success', commit, 'Repaired.')
    assert _state(store, 'T-1') == 'checking' and _progress(store, 'T-1')['stuck'] == 'checking'
    _head(store, 'box', 'story/T-1', 'c4')  # also not on a new commit
    assert handout.hand_out(store) == []
    assert len(store.all("SELECT id FROM sessions WHERE role = 'reviewer'")) == 3
