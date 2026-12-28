"""A phase with a command instead of an agent (KAI-321), with a stand-in project and two machines.

A command runs on a machine, the machine hands in its outcome, and the hub moves the ticket on or back. Each
rule is held by a test that fails without it."""

import os
from pathlib import Path

import pytest

from kairos import PROTOCOL, projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, phases, sessions
from kairos.floor.scene import Scene, Wish
from kairos.runner import command
from kairos.store import Store, now
from kairos.who import KAIROS, OWNER

ALLOWS = ['github.com/someone/*']
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
SHED = {'name': 'Shed', 'agents': ['claude-code'], 'room': 9}
LANDING = {
    'command': 'make land',
    'minutes': 30,
    'where': 'fresh',
    'branch': 'main',
    'to': 'main',
    'back': 'building',
    'one_at_a_time': True,
    'together': 1,  # each ticket has its own run; several in one: test_together.py
}
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]


def _machine(store: Store, name: str, fields: dict[str, object]) -> None:
    sessions.hello(store, name, {**fields, 'protocol': PROTOCOL, 'repos': ALLOWS})


def _flow(
    store: Store, phase: dict[str, object] | None = None, lands: bool = True, landing: bool = True
) -> None:
    """The project's flow: a landing phase with a command (`phase` changes its settings), or none at all."""
    phases_ = {'landing': {**LANDING, **(phase or {})}} if landing else {}
    projects.update(
        store,
        OWNER,
        'thing',
        settings={'states': STATES, 'coordinator': True, 'phases': phases_, 'lands': lands},
    )


def _ticket(store: Store, key: str, state: str = 'landing', branch: str = '') -> None:
    tickets_write.add(store, OWNER, 'thing', key, key=key, state=state)
    store.set('tickets', {'project': 'thing', 'key': key}, branch=branch or f'story/{key}')


def _command_jobs(store: Store) -> list[dict[str, object]]:
    return [row for row in store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid")]


def _take(store: Store, machine: str) -> str:
    """The machine takes its command, and runs it: its job."""
    (taken,) = [one for one in jobs.take(store, machine) if one['kind'] == 'command']
    return taken['id']


def _finish(store: Store, machine: str, job: str, outcome: str, sentence: str = '', output: str = '') -> None:
    """The machine hands in what came of its command."""
    result = {
        'outcome': outcome,
        'sentence': sentence or f'The command {outcome}.',
        'output': output,
        'commit': 'abc',
    }
    jobs.finished(store, machine, job, result=result)


def _run(store: Store, machine: str, outcome: str, sentence: str = '', output: str = '') -> None:
    _finish(store, machine, _take(store, machine), outcome, sentence, output)


def _state(store: Store, key: str) -> str:
    return tickets.get(store, 'thing', key)['state']


def _sees(store: Store, machine: str, branch: str, ahead: int) -> None:
    """What a machine tells of a branch: `ahead` is how many commits of it are not on main."""
    told = {
        'name': 'Box',
        'agents': ['claude-code'],
        'room': 9,
        'setup': {'thing': {}},
        'branches': {'thing': [{'name': branch, 'at': 1, 'ahead': ahead, 'behind': 0, 'files': [],
                                 'remote': True, 'dirty': False}]},
    }  # fmt: skip
    sessions.report(store, machine, {**told, 'repos': ALLOWS, 'protocol': PROTOCOL})


def _answers(store: Store, machine: str, ahead: int | None, commit: str = 'c1') -> list[dict[str, object]]:
    """The machine looks at the server, as it is asked about a landing, and says what it saw: `ahead` commits
    not on main; None: it could not look. The questions it was asked."""
    asked = [one for one in jobs.take(store, machine) if one['kind'] == 'see']
    for one in asked:
        if ahead is None:
            jobs.finished(store, machine, one['id'], error='The server could not be reached.')
            continue
        looked = {'commit': commit, 'ahead': ahead, 'landed': bool(commit) and not ahead}
        looked |= {'branch': one['branches'], 'to': one['to']}
        jobs.finished(store, machine, one['id'], server=looked)
    return asked


def test_a_phase_with_a_command_gets_its_command_and_no_session(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['machine'] == 'box' and job['session'] == ''
    assert job['payload']['command'] == 'make land'
    assert store.all("SELECT id FROM sessions WHERE project = 'thing'") == []


def test_a_command_in_a_fresh_copy_runs_the_branch_named_and_one_in_the_ticket_runs_its_branch(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', branch='story/T-1')
    phases.tick(store)
    (fresh,) = _command_jobs(store)
    assert fresh['payload']['ref'] == 'main' and fresh['payload']['to'] == 'main'
    assert fresh['payload']['branches'] == 'story/T-1'
    _flow(store, {'where': 'ticket', 'branch': '', 'to': '', 'one_at_a_time': False})
    _ticket(store, 'T-2', branch='story/T-2')
    phases.tick(store)
    ticket_one = next(j for j in _command_jobs(store) if j['payload']['ticket'] == 'T-2')
    assert ticket_one['payload']['ref'] == 'story/T-2'


def test_a_success_moves_the_ticket_on_to_the_next_phase(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store, {'to': ''})
    _ticket(store, 'T-1')
    phases.tick(store)
    _run(store, 'box', 'success')
    assert _state(store, 'T-1') == 'done'


def test_a_failure_moves_the_ticket_back_with_the_output(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    phases.tick(store)
    _run(store, 'box', 'failed', 'The command exited with code 2.', output='boom: the tests broke')
    assert _state(store, 'T-1') == 'building'
    said = [
        a['text'] for a in store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'comment'")
    ]
    assert any('boom: the tests broke' in text for text in said)


def test_a_command_that_names_a_branch_did_not_succeed_when_the_work_is_not_on_it(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    _sees(store, 'box', 'story/T-1', ahead=2)
    phases.tick(store)
    _run(store, 'box', 'success')
    assert (
        _state(store, 'T-1') == 'landing'
    )  # its exit code says success; the branch is judged once a machine has looked at the server since
    phases.settle(store)
    assert _state(store, 'T-1') == 'landing'  # what box told is from before the command ended
    _answers(store, 'box', ahead=2)
    phases.settle(store)
    assert _state(store, 'T-1') == 'building'
    (job,) = _command_jobs(store)
    assert job['state'] == 'failed' and 'not on main' in job['payload']['result']['sentence']


def test_a_command_that_names_a_branch_succeeds_when_the_work_is_on_it(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _sees(store, 'box', 'story/T-1', ahead=1)
    _flow(store)
    _ticket(store, 'T-1')
    phases.tick(store)
    _run(store, 'box', 'success')
    phases.settle(store)
    _answers(store, 'box', ahead=0)  # on main, as the machine sees it after the command
    phases.settle(store)
    assert _state(store, 'T-1') == 'done'


def test_a_branch_moved_is_not_judged_before_a_machine_has_looked_however_long_that_takes(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    phases.tick(store)
    _run(store, 'box', 'success')
    (job,) = _command_jobs(store)
    store.set('jobs', {'id': job['id']}, finished=now() - 3600)
    phases.settle(store)
    assert _state(store, 'T-1') == 'landing'  # nothing has been seen since: no verdict yet


def test_a_flow_without_landing_gets_its_ticket_to_done_and_says_its_work_is_not_on_main(
    store: Store, project: str
) -> None:
    _flow(store, landing=False, lands=False)
    _machine(store, 'box', BOX)
    _ticket(store, 'T-1', state='built')
    _sees(store, 'box', 'story/T-1', ahead=3)
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'done', 'Reviewed.')
    assert _state(store, 'T-1') == 'done'
    assert tickets.get(store, 'thing', 'T-1')['branch'] == 'story/T-1'  # the branch is kept
    said = [a['text'] for a in store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")]
    assert any('not on main' in text for text in said)


def test_a_project_that_must_land_keeps_its_rule_and_says_nothing_extra(store: Store, project: str) -> None:
    """The fixed rule of a close stays for a project that must land: a close says nothing extra here."""
    _flow(store, landing=False, lands=True)
    _machine(store, 'box', BOX)
    _ticket(store, 'T-1', state='built')
    _sees(store, 'box', 'story/T-1', ahead=3)
    settings = projects.get(store, 'thing')['settings']
    assert projects.must_land(settings)
    assert tickets_move._not_on_main(store, 'thing', tickets.get(store, 'thing', 'T-1'), settings) == ''
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'done', 'Reviewed.')
    assert _state(store, 'T-1') == 'done'


def test_one_at_a_time_over_two_machines_the_second_ticket_says_what_it_waits_for(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _machine(store, 'shed', SHED)
    _flow(store, {'to': ''})
    _ticket(store, 'T-1')
    _ticket(store, 'T-2')
    phases.tick(store)
    (first,) = _command_jobs(store)
    assert first['payload']['ticket'] == 'T-1' and first['machine'] == 'box'
    why = phases.reason(Scene(store, 'thing'), Wish(tickets.get(store, 'thing', 'T-2'), KAIROS, ''))
    assert why is not None and 'T-2 waits for T-1' in why.text and 'Box' in why.text
    _run(store, 'box', 'success')
    store.set(
        'machines', {'id': 'box'}, seen=0
    )  # the first machine is away now: the second goes to the other
    phases.tick(store)
    second = [j for j in _command_jobs(store) if j['payload']['ticket'] == 'T-2']
    assert len(second) == 1 and second[0]['machine'] == 'shed'


def test_a_machine_that_goes_away_keeps_the_turn_and_no_second_command_starts(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _machine(store, 'shed', SHED)
    _flow(store, {'to': ''})
    _ticket(store, 'T-1')
    _ticket(store, 'T-2')
    phases.tick(store)
    job = _take(store, 'box')  # the command is taken, and runs
    store.set('machines', {'id': 'box'}, seen=0)  # the machine goes away while it runs
    phases.tick(store)
    assert len(_command_jobs(store)) == 1  # the turn is not given on by the clock
    why = phases.reason(Scene(store, 'thing'), Wish(tickets.get(store, 'thing', 'T-2'), KAIROS, ''))
    assert why is not None and 'away' in why.text
    _machine(store, 'box', BOX)  # back, and hands in what came of it
    _finish(store, 'box', job, 'success')
    phases.tick(store)
    assert len([j for j in _command_jobs(store) if j['payload']['ticket'] == 'T-2']) == 1


def test_a_command_that_could_not_run_is_tried_again_after_its_pause(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _machine(store, 'box', BOX)
    _flow(store, {'to': ''})
    _ticket(store, 'T-1')
    phases.tick(store)
    _run(store, 'box', 'could not run')
    assert _state(store, 'T-1') == 'landing'  # nothing moved
    phases.tick(store)
    assert len(_command_jobs(store)) == 1  # the pause is not over
    monkeypatch.setattr(phases, 'now', lambda: 10**10)
    phases.tick(store)
    assert len(_command_jobs(store)) == 2


def test_a_command_taken_by_a_cloud_agent_still_runs_on_a_machine(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    projects.update(store, OWNER, 'thing', settings={'agents': [
        {'id': 'orchestrator', 'name': 'Orchestrator', 'at_once': 0},
        {'id': 'builder', 'name': 'Builder', 'at_once': 0, 'cloud': True},
        {'id': 'reviewer', 'name': 'Reviewer', 'at_once': 0},
    ]})  # fmt: skip
    _flow(store)
    _ticket(store, 'T-1')
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['machine'] == 'box'


def test_a_flow_without_a_command_starts_nothing_by_itself(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})
    tickets_write.add(store, OWNER, 'thing', 'One', key='T-1', state='building')
    phases.tick(store)
    assert _command_jobs(store) == []


def test_a_phase_has_an_agent_or_a_command_not_both(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='not both'):
        projects.update(
            store, OWNER, 'thing', settings={'states': STATES, 'phases': {'building': dict(LANDING)}}
        )


def test_a_failure_goes_back_only_to_an_earlier_state_in_progress(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='sends the ticket back'):
        _flow(store, {'back': 'done'})


def test_a_command_that_moves_a_branch_is_named_in_the_environment_of_the_command(
    tmp_path: Path,
) -> None:
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    folder = command.folder_of(tmp_path / 'root', 'job1')
    spec = {
        'job': 'job1',
        'command': 'echo "$KAIROS_TO" > to.txt',
        'commit': 'abc',
        'minutes': 1,
        'to': 'main',
    }
    proc = command.start(folder, checkout, spec, {'PATH': os.environ.get('PATH', '/usr/bin:/bin')})
    assert command.wait(folder, proc)['outcome'] == 'success'
    assert (checkout / 'to.txt').read_text().strip() == 'main'
