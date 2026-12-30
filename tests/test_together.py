"""Tickets that wait for the command of a phase are taken together, with one run (KAI-364).

A stand-in project and its machines, as in test_phases.py: the machine hands in its outcome, and the hub moves
the tickets. Each rule is held by a test that fails without it."""

import pytest
import test_phase_steps
from conftest import Hub
from fastapi.testclient import TestClient
from test_phases import (
    ALLOWS,
    BOX,
    SHED,
    STATES,
    _answers,
    _command_jobs,
    _finish,
    _flow,
    _machine,
    _sees,
    _state,
    _take,
    _ticket,
)

from kairos import PROTOCOL, projects, summary, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import board, commands, groups, jobs, phases, sessions
from kairos.floor.scene import Scene, Wish
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER


def _open_jobs(store: Store) -> list[Row]:
    """The commands that wait for their machine: what the tickets that are named with each are."""
    return [job for job in _command_jobs(store) if job['state'] in ('waiting', 'taken')]


def _named(store: Store) -> list[str]:
    return [job['payload']['tickets'] for job in _open_jobs(store)]


def _landing(store: Store, *keys: str, **fields: object) -> None:
    """A landing phase that takes five together, a machine, and these tickets in it."""
    _machine(store, 'box', BOX)
    _flow(store, {'together': 5, **fields})
    for key in keys:
        _ticket(store, key)


def _why(store: Store, key: str) -> str:
    why = phases.reason(Scene(store, 'thing'), Wish(tickets.get(store, 'thing', key), KAIROS, ''))
    assert why is not None
    return why.text


def _run(store: Store, outcome: str, sentence: str = '', output: str = '') -> None:
    _finish(store, 'box', _take(store, 'box'), outcome, sentence, output)


def _steps(store: Store, key: str, state: str = 'landing') -> list[Row]:
    flow = board.ticket(store, OWNER, 'thing', key)['flow']
    (phase,) = [one for one in flow['phases'] if one['state'] == state]
    return phase['steps']


def _step(store: Store, key: str) -> Row:
    return _steps(store, key)[0]


def test_three_tickets_land_with_one_run(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', 'T-3')
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['payload']['tickets'] == 'T-1 T-2 T-3'
    assert job['payload']['branches'] == 'story/T-1 story/T-2 story/T-3'
    phases.tick(store)
    assert len(_command_jobs(store)) == 1  # each of them has its run: none starts a second
    _run(store, 'success')
    _sees(store, 'box', 'story/T-1', ahead=1)
    phases.settle(store)
    assert _state(store, 'T-1') == 'landing'  # the work of each is looked for on the server, as for one
    _answers(store, 'box', ahead=0)
    phases.settle(store)
    assert [_state(store, key) for key in ('T-1', 'T-2', 'T-3')] == ['done'] * 3


def test_one_bad_of_three_goes_back_and_two_land(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', 'T-3', to='')
    phases.tick(store)
    _run(store, 'failed', 'The command exited with code 2.', 'boom')
    assert [_state(store, key) for key in ('T-1', 'T-2', 'T-3')] == ['landing'] * 3
    for key, outcome in (('T-1', 'success'), ('T-2', 'failed'), ('T-3', 'success')):
        phases.tick(store)
        assert _named(store) == [key]  # each alone, one after the other
        _run(store, outcome)
    assert [_state(store, key) for key in ('T-1', 'T-2', 'T-3')] == ['done', 'building', 'done']
    # The run together judged none of them: only its own failure counts.
    progress = [phases.progress_of(store, 'thing', key, 'landing') for key in ('T-1', 'T-2', 'T-3')]
    assert [one['fails'].get('landing', 0) for one in progress] == [0, 1, 0]


def test_a_new_ticket_is_not_run_with_one_of_a_group_that_failed(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', to='')
    phases.tick(store)
    _run(store, 'failed')
    _ticket(store, 'T-3')
    _ticket(store, 'T-4')
    seen = []
    for _ in range(3):
        phases.tick(store)
        seen += _named(store)
        _run(store, 'success')
    assert seen == ['T-1', 'T-2', 'T-3 T-4']


def test_a_ticket_of_a_failed_group_goes_with_others_again_on_a_new_commit(
    store: Store, project: str
) -> None:
    _landing(store, 'T-1', 'T-2', to='')
    phases.tick(store)
    _run(store, 'failed')
    _head(store, 'story/T-1', 'c2')
    _head(store, 'story/T-2', 'd2')
    phases.tick(store)
    assert _named(store) == ['T-1 T-2']


def _head(store: Store, branch: str, commit: str) -> None:
    data = {'commit': commit, 'at': 9, 'ahead': 1, 'files': []}
    store.add('branches', project='thing', machine='box', name=branch, data=data, seen=now())


def test_one_ticket_alone_does_not_wait_for_others(store: Store, project: str) -> None:
    _landing(store, 'T-1')
    phases.tick(store)
    assert _named(store) == ['T-1']
    _ticket(store, 'T-2')  # it came after: it is not taken into a run that started
    phases.tick(store)
    assert _named(store) == ['T-1']
    assert 'T-2 waits for T-1' in _why(store, 'T-2')


def test_no_more_than_the_number_are_taken_and_the_first_ones(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', 'T-3', together=2)
    phases.tick(store)
    assert _named(store) == ['T-1 T-2']
    assert 'T-3 waits for T-1 and T-2' in _why(store, 'T-3')


def test_with_the_number_1_each_runs_alone_and_the_job_is_as_it_was(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', together=1)
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['payload']['ticket'] == job['payload']['tickets'] == 'T-1'
    assert 'group' not in job['payload']


def test_without_a_number_a_command_in_a_fresh_copy_takes_five(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    settings = {**_spec(store)}
    settings.pop('together')
    _set(store, settings)
    for n in range(1, 7):
        _ticket(store, f'T-{n}')
    phases.tick(store)
    assert _named(store) == ['T-1 T-2 T-3 T-4 T-5']


def _spec(store: Store) -> Row:
    return projects.get(store, 'thing')['settings']['phases']['landing']


def _set(store: Store, spec: Row) -> None:
    projects.update(store, OWNER, 'thing', settings={'phases': {'landing': spec}})


def test_a_command_in_the_branch_of_its_ticket_takes_one(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    in_ticket = {**_LANDING_IN_TICKET}
    with pytest.raises(Refused, match='together'):
        _flow(store, {**in_ticket, 'together': 2})
    _flow(store, {**in_ticket, 'together': 1})
    _ticket(store, 'T-1')
    _ticket(store, 'T-2')
    phases.tick(store)
    assert _named(store) == ['T-1', 'T-2']


_LANDING_IN_TICKET = {'where': 'ticket', 'branch': '', 'to': '', 'one_at_a_time': False}


@pytest.mark.parametrize('number', [0, 21, True, '5'])
def test_the_number_is_a_whole_number_from_1_to_20(store: Store, project: str, number: object) -> None:
    with pytest.raises(Refused, match='from 1 to 20'):
        _flow(store, {'together': number})


def test_tickets_that_need_different_machines_are_never_in_one_group(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _machine(store, 'shed', SHED)
    _flow(store, {'together': 5, 'one_at_a_time': False})
    for key, words in (('T-1', ['macos']), ('T-2', ['linux']), ('T-3', ['macos']), ('T-4', [])):
        tickets_write.add(store, OWNER, 'thing', key, key=key, state='landing', needs=words)
        store.set('tickets', {'project': 'thing', 'key': key}, branch=f'story/{key}')
    for name, fields, has in (('box', BOX, ['linux']), ('shed', SHED, ['macos'])):
        sessions.hello(store, name, {**fields, 'has': has, 'protocol': PROTOCOL, 'repos': ALLOWS})
    phases.tick(store)
    assert {job['machine']: job['payload']['tickets'] for job in _command_jobs(store)} == {
        'shed': 'T-1 T-3 T-4',
        'box': 'T-2',
    }


def test_a_group_that_could_not_run_is_tried_again_after_the_pause_as_one(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2')
    phases.tick(store)
    _run(store, 'could not run', 'No network.')
    phases.tick(store)
    assert _open_jobs(store) == []
    assert 'after the pause' in _why(store, 'T-2')
    for job in _command_jobs(store):
        store.set('jobs', {'id': job['id']}, finished=now() - 61)
    phases.tick(store)
    assert _named(store) == ['T-1 T-2']


def test_a_group_whose_machine_is_removed_could_not_run(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2')
    phases.tick(store)
    _take(store, 'box')
    commands.left(store, 'box')
    assert 'after the pause' in _why(store, 'T-1') and 'after the pause' in _why(store, 'T-2')


def test_one_whose_work_is_not_on_the_branch_after_a_run_together_runs_alone(
    store: Store, project: str
) -> None:
    """A script that lands only the first branch it is given and ends with 0 sends nobody back."""
    _landing(store, 'T-1', 'T-2')
    phases.tick(store)
    _run(store, 'success')
    _sees(store, 'box', 'story/T-1', ahead=1)
    phases.settle(store)
    asked = store.all("SELECT * FROM jobs WHERE kind = 'see'")
    assert [one['payload']['branches'] for one in asked] == ['story/T-1', 'story/T-2']
    _answers_each(store, {'story/T-1': 0, 'story/T-2': 2})
    phases.settle(store)
    assert [_state(store, 'T-1'), _state(store, 'T-2')] == ['done', 'landing']
    phases.tick(store)
    assert _named(store) == ['T-2']


def _answers_each(store: Store, ahead: dict[str, int]) -> None:
    for one in jobs.take(store, 'box'):
        if one['kind'] == 'see':
            n = ahead[one['branches']]
            looked = {'branch': one['branches'], 'to': one['to'], 'commit': 'c1', 'ahead': n}
            jobs.finished(store, 'box', one['id'], server={**looked, 'landed': not n})


def test_a_ticket_says_with_which_it_is_landed_now_and_was_before(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', 'T-3', to='')
    phases.tick(store)
    assert _why(store, 'T-2') == 'Its command, together with T-1 and T-3, runs on Box now.'
    assert _step(store, 'T-2')['with'] == ['T-1', 'T-3']
    _run(store, 'failed', 'The command exited with code 2.', 'boom')
    for key, others in (('T-1', ['T-2', 'T-3']), ('T-3', ['T-1', 'T-2'])):
        step = _step(store, key)
        assert step['with'] == []
        (round_,) = step['rounds']
        assert round_['with'] == others and round_['outcome'] == 'failed' and round_['report'] == 'boom'
        assert 'alone' in round_['summary']


def test_only_the_step_whose_command_runs_says_with_which(store: Store, project: str) -> None:
    """Which tickets go together at a step is chosen when it starts, so no other step may name them."""
    step = {
        'kind': 'command',
        'minutes': 30,
        'where': 'fresh',
        'branch': 'main',
        'one_at_a_time': True,
        'together': 5,
    }
    one, two = ({**step, 'command': f'make {name}'} for name in ('one', 'two'))
    _machine(store, 'box', BOX)
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': {'landing': {'steps': [one, two], 'back': 'building'}},
            'lands': True,
        },
    )
    _ticket(store, 'T-1')
    _ticket(store, 'T-2')
    phases.tick(store)
    assert [step['with'] for step in _steps(store, 'T-1')] == [['T-2'], []]
    _run(store, 'success')
    phases.tick(store)
    assert [step['with'] for step in _steps(store, 'T-1')] == [[], ['T-2']]


LAND = {
    'kind': 'command', 'command': 'make land', 'minutes': 30, 'where': 'fresh', 'branch': 'main',
    'to': 'main', 'one_at_a_time': True, 'together': 5,
}  # fmt: skip


def _checking(store: Store, first: Row) -> None:
    """T-1 and T-2 stand in a phase of two steps: this one, and then the landing that takes five together."""
    _machine(store, 'box', BOX)
    test_phase_steps._flow(store, {'checking': {'steps': [first, LAND], 'back': 'building'}})
    _ticket(store, 'T-1', 'checking')
    _ticket(store, 'T-2', 'checking')


def test_a_ticket_that_has_not_passed_the_step_before_is_not_taken_along(store: Store, project: str) -> None:
    _checking(store, {**LAND, 'command': 'make smoke', 'to': '', 'together': 1})
    phases.tick(store)
    _run(store, 'success')  # T-1 passed the first step, and T-2 did not run it yet
    phases.tick(store)
    given = [(job['payload']['command'], job['payload']['tickets']) for job in _command_jobs(store)]
    assert given == [('make smoke', 'T-1'), ('make land', 'T-1')]


def test_a_shared_run_keeps_for_each_ticket_the_commit_a_step_passed_it_on_with(
    store: Store, project: str
) -> None:
    """They share the run (KAI-402), and it judges each on its own commit, also while
    no machine has told of the branch yet."""
    _checking(store, test_phase_steps.COMMAND)
    phases.tick(store)
    asked = [(job['id'], job['payload']['ticket']) for job in _command_jobs(store)]
    assert [key for _, key in asked] == ['T-1', 'T-2']
    jobs.take(store, 'box')
    for (id, _), commit in zip(asked, ('c1', 'd1'), strict=True):
        result = {'outcome': 'success', 'sentence': 'It passed.', 'output': '', 'commit': commit}
        jobs.finished(store, 'box', id, result=result)
    phases.tick(store)
    (landing,) = _open_jobs(store)
    assert landing['payload']['command'] == 'make land'
    heads = {one['ticket']: one['head'] for one in landing['payload']['group']}
    assert heads == {'T-1': 'c1', 'T-2': 'd1'}


def test_the_owner_sees_how_many_waited_and_how_many_runs_failed(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', 'T-3', to='', together=2)
    phases.tick(store)
    _run(store, 'failed')  # T-1 and T-2, while T-3 waited too: one run, one failure
    phases.tick(store)
    _run(store, 'success')
    (line,) = groups.counted(store, 'thing')
    assert line == {'state': 'landing', 'command': 'make land', 'runs': 2, 'waited': 3, 'failed': 1}


def test_a_group_shows_once_among_the_commands_of_the_project(store: Store, project: str) -> None:
    _landing(store, 'T-1', 'T-2', to='')
    phases.tick(store)
    _run(store, 'success')
    assert len(commands.listed(store, 'thing')) == 1


def test_a_group_that_failed_is_no_failure_of_yesterday_and_the_bad_ticket_is(
    store: Store, project: str
) -> None:
    _landing(store, 'T-1', 'T-2', to='')
    phases.tick(store)
    _run(store, 'failed', 'Together it failed.')
    assert summary._failed(store, 'thing', 0, now() + 1) == []
    phases.tick(store)
    _run(store, 'failed', 'T-1 is to blame.')
    (line,) = summary._failed(store, 'thing', 0, now() + 1)
    assert line['ticket'] == 'T-1'


def test_only_the_owner_reads_the_two_numbers(hub: Hub, store: Store, project: str) -> None:
    _landing(store, 'T-1', to='')
    phases.tick(store)
    _run(store, 'success')
    where = '/api/projects/thing/commands/waited'
    (line,) = hub.web.get(where).json()
    assert (line['runs'], line['waited'], line['failed']) == (1, 1, 0)
    as_machine = TestClient(hub.web.app, headers={'X-Kairos': '1', **hub.key('machine', 'shed')})
    assert as_machine.get(where).status_code == 403
