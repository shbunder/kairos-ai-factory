"""A phase of steps (KAI-316): ordered agent and command steps. All succeeded moves the ticket on; a failure
goes back with its report, at most twice per ticket and phase, and the third is handed to the orchestrator.
A result
counts only for its commit, and a sent-back ticket is not judged again on the same commit. Each rule is held
by a test that fails without it. The agent is a stand-in: its result is handed in with `finish`, as a session
does.
"""

import pytest

from kairos import PROTOCOL, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs, phases, results, sessions, shared
from kairos.store import Store, now
from kairos.who import KAIROS, OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
SHED = {'name': 'Shed', 'agents': ['claude-code'], 'room': 9}
ALLOWS = ['github.com/someone/*']
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'checking', 'title': 'Checking', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
CHECK = {
    'command': 'make check',
    'minutes': 30,
    'where': 'ticket',
    'branch': '',
    'to': '',
    'one_at_a_time': False,
}
AGENT = {'kind': 'agent'}
COMMAND = {'kind': 'command', **CHECK}
FLOW = {
    'building': {'steps': [AGENT], 'back': 'building'},
    'checking': {'steps': [COMMAND], 'back': 'building'},
}


def _machine(store: Store, name: str, fields: dict[str, object]) -> None:
    sessions.hello(store, name, {**fields, 'protocol': PROTOCOL, 'repos': ALLOWS})


def _flow(store: Store, phases_: dict[str, object] | None = None) -> None:
    projects.update(
        store,
        OWNER,
        'thing',
        settings={
            'states': STATES,
            'coordinator': True,
            'phases': FLOW if phases_ is None else phases_,
            'workers': {'building': 'builder'},
            'lands': False,
        },
    )


def _ticket(store: Store, key: str, state: str = 'building', branch: str = '') -> None:
    tickets_write.add(store, OWNER, 'thing', key, key=key, state=state)
    store.set('tickets', {'project': 'thing', 'key': key}, branch=branch or f'story/{key}')


def _head(store: Store, machine: str, branch: str, commit: str) -> None:
    """The machine has seen the branch at this commit."""
    store.put(
        'branches',
        ('project', 'machine', 'name'),
        project='thing',
        machine=machine,
        name=branch,
        data={'commit': commit, 'at': 1},
        seen=now(),
    )


def _state(store: Store, key: str) -> str:
    return tickets.get(store, 'thing', key)['state']


def _progress(store: Store, key: str) -> dict[str, object]:
    return tickets.get(store, 'thing', key)['phase_steps']


def _command_jobs(store: Store) -> list[dict[str, object]]:
    return [row for row in store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid")]


def _take(store: Store, machine: str) -> str:
    (taken,) = [one for one in jobs.take(store, machine) if one['kind'] == 'command']
    return taken['id']


def _finish(
    store: Store, machine: str, outcome: str, commit: str, sentence: str = '', output: str = ''
) -> None:
    result = {
        'outcome': outcome,
        'sentence': sentence or f'The command {outcome}.',
        'output': output,
        'commit': commit,
    }
    jobs.finished(store, machine, _take(store, machine), result=result)


def _hand_in(store: Store, key: str, outcome: str, summary: str, report: str = '') -> None:
    """A stand-in agent: a session started on the ticket hands in its result with `finish`, and its session
    ends, as after a real run. The result is judged when the session ends."""
    id = sessions.start(store, OWNER, 'thing', key, machine='box')['id']
    results.finish(
        store, Who('agent', shared.session(store, id)['name'], 'thing', id), outcome, summary, report
    )
    sessions.end(store, id, 'ended')


def test_a_ticket_goes_from_building_to_done_with_a_stand_in_agent_and_command_and_nobody_moves_it(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, 'T-1', 'success', 'It is built.')
    assert _state(store, 'T-1') == 'checking'  # the agent's step succeeded: Kairos moved it on
    phases.tick(store)
    _run_check(store, 'success', 'c1')
    assert _state(store, 'T-1') == 'done'
    moves = store.all("SELECT speaker FROM activity WHERE ticket = 'T-1' AND kind = 'move'")
    assert moves and all(move['speaker'] == KAIROS.kind for move in moves)  # nobody but Kairos moved it


def _run_check(store: Store, outcome: str, commit: str, output: str = '') -> None:
    """The one command of checking runs on box, and hands in its outcome."""
    phases.tick(store)
    _finish(store, 'box', outcome, commit, output=output)


def test_a_failure_goes_back_with_its_report(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    _run_check(store, 'failed', 'c1', output='boom: the tests broke')
    assert _state(store, 'T-1') == 'building'
    said = [
        a['text'] for a in store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'comment'")
    ]
    assert any('boom: the tests broke' in text for text in said)


def test_the_third_failure_of_a_phase_reaches_the_orchestrator_and_nothing_runs_again(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    for commit in (
        'c1',
        'c2',
    ):  # each failure is sent back; the ticket gets a new commit, then goes on to check
        _head(store, 'box', 'story/T-1', commit)
        _run_check(store, 'failed', commit)
        assert _state(store, 'T-1') == 'building'
        store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')
    _head(store, 'box', 'story/T-1', 'c3')
    _run_check(store, 'failed', 'c3')
    assert _state(store, 'T-1') == 'checking'  # not sent back: the orchestrator chooses
    kinds = [a['kind'] for a in store.all("SELECT kind FROM activity WHERE ticket = 'T-1'")]
    assert 'trouble' in kinds
    assert _progress(store, 'T-1')['stuck'] == 'checking'
    phases.tick(store)
    assert len(_command_jobs(store)) == 3  # no fourth command: it waits for the orchestrator


def test_a_new_commit_voids_the_results_of_the_phase_but_does_not_reset_the_count(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    two_checks = {'checking': {'steps': [COMMAND, COMMAND], 'back': 'building'}, 'building': FLOW['building']}
    _flow(store, two_checks)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c0')
    _run_check(store, 'failed', 'c0')  # one failure of checking: counted
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    _run_check(store, 'success', 'c1')  # the first step passed on c1
    assert _progress(store, 'T-1')['at'] == 1
    _head(store, 'box', 'story/T-1', 'c2')  # a new commit: what passed on c1 is void
    phases.tick(store)
    last = _command_jobs(store)[-1]
    assert last['payload']['step'] == 0 and last['payload']['commit'] == ''
    progress = _progress(store, 'T-1')
    assert progress['at'] == 0 and progress['fails'] == {'checking': 1}  # the count is kept


def test_a_sent_back_ticket_is_not_judged_again_on_the_same_commit(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c0')
    _run_check(store, 'failed', 'c0')
    assert _state(store, 'T-1') == 'building'
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='checking')  # back on the same commit
    assert 'new commit' in phases._blocked(store, 'thing', _row(store), 'checking', 'command')
    phases.tick(store)
    assert len(_command_jobs(store)) == 1  # the same commit is not run again
    _head(store, 'box', 'story/T-1', 'c1')  # the repair is committed
    assert phases._blocked(store, 'thing', _row(store), 'checking', 'command') == ''


def _row(store: Store) -> dict[str, object]:
    return tickets.get(store, 'thing', 'T-1')


def test_a_repair_in_the_sent_back_phase_is_not_held_by_the_failure(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c0')
    _run_check(store, 'failed', 'c0')
    assert phases._blocked(store, 'thing', _row(store), 'building', 'agent') == ''


def test_an_agent_that_failed_repairs_its_own_phase(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, 'T-1', 'failed', 'Does not build.')
    assert _state(store, 'T-1') == 'building'
    assert phases._blocked(store, 'thing', _row(store), 'building', 'agent') == ''  # it may run again


def test_two_steps_of_one_phase_run_on_two_machines_the_second_on_exactly_the_commit_of_the_first(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _flow(
        store, {'checking': {'steps': [COMMAND, COMMAND], 'back': 'building'}, 'building': FLOW['building']}
    )
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    phases.tick(store)
    (first,) = _command_jobs(store)
    assert first['machine'] == 'box' and first['payload']['step'] == 0
    _finish(store, 'box', 'success', 'c1')
    _machine(store, 'shed', SHED)
    store.set('machines', {'id': 'box'}, seen=0)  # box is away: the second step goes to shed
    phases.tick(store)
    second = _command_jobs(store)[-1]
    assert second['machine'] == 'shed'
    assert second['payload']['step'] == 1 and second['payload']['commit'] == 'c1'
    _finish(store, 'shed', 'success', 'c1')
    assert _state(store, 'T-1') == 'done'


def test_an_agent_failure_goes_back_to_its_phase_with_the_report(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    _flow(store)
    _ticket(store, 'T-1')
    _head(store, 'box', 'story/T-1', 'c1')
    _hand_in(store, 'T-1', 'failed', 'The tests do not build.', 'See the log.')
    assert _state(store, 'T-1') == 'building'
    said = [a['text'] for a in store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")]
    assert any('The tests do not build.' in text for text in said)


def test_a_phase_names_agent_steps_only_with_an_agent(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='needs one'):
        _flow(store, {'checking': {'steps': [AGENT], 'back': 'building'}})


def test_a_step_of_another_kind_is_refused(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='an agent, a command, a person or a wait'):
        _flow(store, {'checking': {'steps': [{'kind': 'pause'}], 'back': 'building'}})


def test_a_step_names_only_its_own_settings(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='no settings of its own'):
        _flow(store, {'building': {'steps': [{'kind': 'agent', 'command': 'make'}], 'back': 'building'}})


def test_a_phase_of_steps_sends_back_to_itself_or_to_an_earlier_state_only(
    store: Store, project: str
) -> None:
    _flow(store, {'checking': {'steps': [COMMAND], 'back': 'checking'}})  # its agent or its command again
    with pytest.raises(Refused, match='sends the ticket back'):
        _flow(store, {'checking': {'steps': [COMMAND], 'back': 'done'}})


def test_a_pass_of_a_step_the_ticket_has_left_is_void(store: Store, project: str) -> None:
    """The second step was offered on c1; a new commit voids the phase, so the first step runs again. The
    second step's pass, handed in late, is void: it must not finish the ticket (KAI-316)."""
    _machine(store, 'box', BOX)
    _flow(
        store, {'checking': {'steps': [COMMAND, COMMAND], 'back': 'building'}, 'building': FLOW['building']}
    )
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    phases.tick(store)
    _finish(store, 'box', 'success', 'c1')  # the first step passed on c1
    phases.tick(store)  # the second step is offered
    _head(store, 'box', 'story/T-1', 'c2')  # a new commit: the phase starts again
    phases.tick(store)
    _finish(store, 'box', 'success', 'c1')  # the old second step hands in its pass
    assert _state(store, 'T-1') == 'checking'
    assert _progress(store, 'T-1')['at'] == 0
    said = [
        a['text'] for a in store.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'comment'")
    ]
    assert any('void' in text for text in said)


FRESH = {**COMMAND, 'where': 'fresh', 'branch': 'main'}


def _built_on(store: Store, key: str, commit: str, steps: list[dict[str, object]]) -> None:
    """The ticket's agent step passed on `commit`; the command after it in the same phase comes next."""
    _flow(store, {'building': {'steps': steps, 'back': 'building'}, 'checking': FLOW['checking']})
    _ticket(store, key)
    _head(store, 'box', f'story/{key}', commit)
    _hand_in(store, key, 'success', 'It is built.')
    assert _progress(store, key)['at'] == 1


def test_a_command_in_a_fresh_copy_after_an_agent_step_runs_the_branch_it_names_not_the_tickets_commit(
    store: Store, project: str
) -> None:
    """Its script is that of main: the job carries no commit of the ticket for the machine to check out
    over the fresh copy. What it judges is the commit the agent passed on (KAI-402)."""
    _machine(store, 'box', BOX)
    _built_on(store, 'T-1', 'c1', [AGENT, FRESH])
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['payload']['ref'] == 'main' and job['payload']['commit'] == ''
    assert job['payload']['head'] == 'c1'
    _finish(store, 'box', 'success', 'm1')  # the commit of main it ran on
    assert _state(store, 'T-1') == 'checking'


def test_a_command_in_a_fresh_copy_counts_only_for_the_commit_the_agent_passed_on(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _built_on(store, 'T-1', 'c1', [AGENT, FRESH])
    phases.tick(store)
    _head(store, 'box', 'story/T-1', 'c2')  # a newer commit while it runs
    _finish(store, 'box', 'success', 'm1')
    assert _state(store, 'T-1') == 'building'  # c2 was not judged
    assert _progress(store, 'T-1')['at'] == 0


def test_a_command_in_the_tickets_branch_after_an_agent_step_runs_on_the_commit_that_passed(
    store: Store, project: str
) -> None:
    _machine(store, 'box', BOX)
    _built_on(store, 'T-1', 'c1', [AGENT, COMMAND])
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['payload']['ref'] == 'story/T-1' and job['payload']['commit'] == 'c1'


def test_tickets_whose_agent_step_passed_share_the_run_of_a_command_in_a_fresh_copy(
    store: Store, project: str
) -> None:
    """A landing after an agent step in the same phase shares its run, as KAI-364 made it (KAI-402)."""
    _machine(store, 'box', BOX)
    _built_on(store, 'T-1', 'c1', [AGENT, FRESH])
    _ticket(store, 'T-2')
    _head(store, 'box', 'story/T-2', 'd1')
    _hand_in(store, 'T-2', 'success', 'It is built.')
    phases.tick(store)
    (job,) = _command_jobs(store)
    assert job['payload']['tickets'] == 'T-1 T-2' and job['payload']['commit'] == ''
    heads = {each['ticket']: each['head'] for each in job['payload']['group']}
    assert heads == {'T-1': 'c1', 'T-2': 'd1'}
    _finish(store, 'box', 'success', 'm1')
    assert _state(store, 'T-1') == 'checking' and _state(store, 'T-2') == 'checking'
