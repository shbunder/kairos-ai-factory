"""What a machine says is kept within a limit everywhere, so that the page never gets too big to open. A word
that is read is cut, and the cut says so. A name, a folder or a list that is too large, or of the wrong type,
is left out of a session, or refuses a report. A challenger's findings reach the orchestrator whole, up to a
limit. What a job's error keeps is cut too: the errors kept before are left as they are.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
from conftest import REPO

from kairos import docs, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.store import Store
from kairos.who import OWNER

MIB = 1024 * 1024
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 3}
DOCUMENT = 'decisions/one'
QUESTION = 'Is one table right here?'
MACHINE_MOST = 100_000  # signs of what the hub keeps of one machine's report, as JSON: the test's bound
LIST_MOST = 2 * MIB  # signs of the list of sessions with the most sessions a machine may list, as JSON


def size(value: Any) -> int:
    return len(json.dumps(value))


@pytest.fixture
def box(store: Store, project: str) -> str:
    floor_sessions.hello(store, 'box', BOX)
    docs.save(store, OWNER, project, DOCUMENT, 'We store the sessions in one table.')
    return project


def largest_report() -> dict[str, Any]:
    """The largest report a machine may send that the hub keeps as it is: every field at its limit."""
    word = 'w' * shared.NAME
    setup = {'thing': {'fetch': 'f' * (floor_machines.SETUP - 40), 'push': ''}}
    plan = [{'percent': 1, 'reset_at': None}] * 20
    windows = [{'window': 'week', 'label': 'l' * (floor_machines.LINES - 200), 'length': 60, 'used': 1,
                'resets': 1, 'seen': 1}]  # fmt: skip
    return {
        'name': word, 'kind': word, 'version': word, 'system': word, 'runner': word,
        'trouble': 't' * 20 * shared.WHY, 'agents': [word] * shared.MANY, 'repos': [word] * shared.MANY,
        'room': 3, 'horae': 2, 'plan': plan, 'windows': windows, 'setup': setup, 'run_as': 'owner',
    }  # fmt: skip


# Words a machine reports about itself


def test_a_trouble_too_long_is_cut_and_says_so(store: Store) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'trouble': 'x' * (5 * MIB)})
    kept = floor_machines.machines(store)[0]['report']['trouble']
    assert len(kept) <= shared.WHY
    assert 'the middle is left out' in kept


# Each value is made when the test runs, so that a limit the hub does not have fails the test, not the import.
TOO_LARGE: list[tuple[str, Callable[[], Any]]] = [
    ('name', lambda: 'x' * (shared.NAME + 1)),
    ('version', lambda: 'x' * (shared.NAME + 1)),
    ('agents', lambda: ['a'] * (shared.MANY + 1)),
    ('repos', lambda: ['x' * (shared.NAME + 1)]),
    ('setup', lambda: {'thing': 'x' * floor_machines.SETUP}),
    ('plan', lambda: [{'percent': 1, 'reset_at': None, 'label': 'x' * floor_machines.LINES}]),
]


@pytest.mark.parametrize(('field', 'make'), TOO_LARGE)
def test_a_field_too_large_refuses_the_report(store: Store, field: str, make: Callable[[], Any]) -> None:
    with pytest.raises(Refused, match=f'is too large: {field}'):
        floor_sessions.hello(store, 'box', {**BOX, field: make()})
    assert floor_machines.machines(store) == []  # nothing of it is kept


def test_a_report_of_the_largest_size_it_may_be_is_kept_within_the_bound(store: Store) -> None:
    told = largest_report()
    floor_sessions.hello(store, 'box', told)
    floor_sessions.report(store, 'box', told)
    [machine] = floor_machines.machines(store)
    assert size(machine) <= MACHINE_MOST  # the largest a machine may make the list of machines, as JSON
    assert size(machine['report']) <= MACHINE_MOST
    assert machine['report']['agents'] == told['agents']  # and what fits is kept whole


def test_a_report_about_too_many_sessions_is_refused(store: Store, box: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    row = {'id': 'x', 'state': 'working'}
    with pytest.raises(Refused, match=f'at most {shared.SEEN}'):
        floor_sessions.report(store, 'box', {**BOX, 'sessions': [row] * (shared.SEEN + 1)})
    with pytest.raises(Refused, match=f'at most {shared.SEEN}'):
        floor_sessions.report(store, 'box', {**BOX, 'sessions': 'many'})


# What a machine says of its sessions


def sessions_of(names: dict[str, Any]) -> dict[str, Any]:
    """A session that somebody opened by hand on the machine, with each field as given."""
    base = {'id': 's1', 'state': 'working', 'repo': REPO, 'started': 1_000.0}
    return {**base, **names}


def test_a_long_name_folder_or_branch_is_left_out_of_the_session(store: Store, box: str) -> None:
    told = sessions_of({'name': 'n' * (shared.NAME + 1), 'folder': 'f' * (shared.FOLDER + 1),
                               'branch': 'b' * (shared.NAME + 1), 'waiting': 'q' * (5 * MIB)})  # fmt: skip
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [told]})
    one = shared.session(store, 's1')
    assert one['name'] == '' and one['folder'] == '' and one['branch'] == ''
    assert len(one['waiting']) <= shared.WHY and 'the middle is left out' in one['waiting']


def test_a_value_of_the_wrong_type_is_left_out_of_the_session(store: Store, box: str) -> None:
    told = sessions_of({'name': ['a'], 'folder': 5, 'branch': {'x': 1}, 'waiting': ['q'],
                               'started': 'soon'})  # fmt: skip
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [told]})
    one = shared.session(store, 's1')
    assert one['name'] == '' and one['folder'] == '' and one['branch'] == '' and one['waiting'] == ''
    assert one['started'] > 0  # a time that is no number is the time of the report


def test_the_sessions_of_the_largest_list_a_machine_may_send_stay_within_the_bound(
    store: Store, box: str
) -> None:
    told = [
        sessions_of(
            {
                'id': f's{n}',
                'name': 'n' * shared.NAME,
                'folder': 'f' * shared.FOLDER,
                'branch': 'b' * shared.NAME,
                'waiting': 'q' * (5 * MIB),
            }
        )
        for n in range(shared.SEEN)
    ]
    floor_sessions.report(store, 'box', {**BOX, 'sessions': told})
    listed = floor_sessions.sessions(store, OWNER)
    assert len(listed) == shared.SEEN
    assert size(listed) <= LIST_MOST


def test_a_session_without_an_id_or_a_state_is_left_out(store: Store, box: str) -> None:
    told = [sessions_of({'id': ['x']}), sessions_of({'id': 's2', 'state': 7})]
    floor_sessions.report(store, 'box', {**BOX, 'sessions': told})
    assert floor_sessions.sessions(store, OWNER) == []


# The conversation of a session, and what it said


def test_a_line_of_the_conversation_is_cut_and_what_it_said_too(store: Store, box: str) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Something', key='T-1')
    id = floor_sessions.start(store, OWNER, 'thing', 'T-1')['id']
    floor_sessions.heard(store, 'box', id, {'state': 'working', 'lines': [
        {'kind': 'said', 'text': 'a' * (shared.LOG + 5000), 'mark': 'm1'},
    ]})  # fmt: skip
    said = shared.session(store, id)['said']
    [logged] = [row['text'] for row in floor_sessions.log(store, OWNER, id) if row['kind'] == 'said']
    assert len(logged) <= shared.LOG and 'the rest is left out' in logged
    assert len(said) <= shared.LOG and 'the rest is left out' in said


def test_a_line_that_is_no_text_or_has_no_kind_is_left_out(store: Store, box: str) -> None:
    one = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    floor_sessions.heard(store, 'box', one['id'], {'state': 'working', 'lines': [
        {'kind': 'said', 'text': 5, 'mark': 'm1'},
        {'kind': ['said'], 'text': 'Words', 'mark': 'm2'},
        'not a line',
    ]})  # fmt: skip
    assert [row['text'] for row in floor_sessions.log(store, OWNER, one['id'])] == []


def test_a_challengers_findings_reach_the_orchestrator_whole(store: Store, box: str) -> None:
    one = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    parts = [f'Finding {n}: ' + 'w' * 5000 for n in range(3)]
    floor_sessions.heard(store, 'box', one['id'], {'state': 'working', 'lines': [
        {'kind': 'said', 'text': part, 'mark': f'f{n}'} for n, part in enumerate(parts)
    ]})  # fmt: skip
    floor_sessions.heard(store, 'box', one['id'], {'state': 'ended'})
    told = store.all('SELECT words FROM findings')
    assert [row['words'] for row in told] == ['\n\n'.join(parts)]  # whole, once


def test_a_challengers_findings_are_cut_at_a_named_limit(store: Store, box: str) -> None:
    one = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    lines = [{'kind': 'said', 'text': 'z' * shared.LOG, 'mark': f'z{n}'} for n in range(20)]
    floor_sessions.heard(store, 'box', one['id'], {'state': 'working', 'lines': lines})
    said = shared.session(store, one['id'])['said']
    assert len(said) <= shared.FINDINGS and 'the rest is left out' in said
    floor_sessions.heard(store, 'box', one['id'], {'state': 'ended'})
    [row] = store.all('SELECT words FROM findings')
    assert len(row['words']) <= shared.FINDINGS


# The news a runner sends


def test_a_waiting_that_is_no_text_is_left_out_and_a_long_one_is_cut(store: Store, box: str) -> None:
    one = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    floor_sessions.heard(store, 'box', one['id'], {'state': 'waiting', 'waiting': ['a question']})
    assert shared.session(store, one['id'])['waiting'] == ''
    floor_sessions.heard(store, 'box', one['id'], {'state': 'waiting', 'waiting': 'q' * (5 * MIB)})
    waiting = shared.session(store, one['id'])['waiting']
    assert len(waiting) <= shared.WHY and 'the middle is left out' in waiting


def test_a_folder_that_is_no_text_or_too_long_is_not_kept(store: Store, box: str) -> None:
    one = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    before = shared.session(store, one['id'])['folder']
    floor_sessions.heard(store, 'box', one['id'], {'state': 'working', 'folder': {'a': 'b'}})
    floor_sessions.heard(
        store, 'box', one['id'], {'state': 'working', 'folder': '/' + 'f' * (shared.FOLDER + 1)}
    )
    assert shared.session(store, one['id'])['folder'] == before
    floor_sessions.heard(store, 'box', one['id'], {'state': 'working', 'folder': '/work/one'})
    assert shared.session(store, one['id'])['folder'] == '/work/one'


# What a job's error keeps


def test_an_error_of_a_job_is_cut_and_says_so(store: Store, box: str) -> None:
    challenge = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    [job] = [j for j in floor_jobs.take(store, 'box') if j['session'] == challenge['id']]
    floor_jobs.finished(store, 'box', job['id'], error='e' * (5 * MIB))
    kept = store.one('SELECT error FROM jobs WHERE id = ?', job['id'])['error']
    assert len(kept) <= floor_jobs.JOB_ERROR and 'the rest is left out' in kept


def test_an_error_kept_before_stays_as_it_is(store: Store, box: str) -> None:
    first = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    [old] = [j for j in floor_jobs.take(store, 'box') if j['session'] == first['id']]
    store.set('jobs', {'id': old['id']}, error='o' * (5 * MIB))  # kept by a hub before this one
    second = floor_orchestrator.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)
    [job] = [j for j in floor_jobs.take(store, 'box') if j['session'] == second['id']]
    floor_jobs.finished(store, 'box', job['id'], error='e' * (5 * MIB))  # a new error is cut
    assert len(store.one('SELECT error FROM jobs WHERE id = ?', job['id'])['error']) <= floor_jobs.JOB_ERROR
    assert store.one('SELECT error FROM jobs WHERE id = ?', old['id'])['error'] == 'o' * (5 * MIB)
