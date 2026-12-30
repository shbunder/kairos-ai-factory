"""A project that names its branches, and a job that moves one (KAI-320): a stand-in project of two branches.

New tickets start from `next`; `main` is the proven branch. A ticket lands on next by `make land → next`, then
waits in On main until its work is on main. The job Prove runs on next and moves main, by its own command:
Kairos never merges. Each rule is held by a test that fails without it. The machines are stand-ins that tell
what they see, as a runner does."""

from typing import Any

import pytest

from kairos import PROTOCOL, hub_runner, projects, schedule, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import branches, commands, jobs, phases, sessions, words
from kairos.store import Row, Store, now
from kairos.who import OWNER

ALLOWS = ['github.com/someone/*']
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'landing', 'title': 'Landing', 'column': 'active'},
    {'id': 'onmain', 'title': 'On main', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]
LAND = {
    'command': 'make land', 'minutes': 30, 'where': 'fresh', 'branch': 'next', 'to': 'next',
    'one_at_a_time': True, 'together': 1,
}  # fmt: skip
PHASES = {
    'landing': {'steps': [{'kind': 'command', **LAND}], 'back': 'building'},
    'onmain': {'steps': [{'kind': 'wait', 'on': 'main'}], 'back': 'building'},
}
TWO = {'branches': ['next', 'main'], 'start': 'next'}
SUCCESS = 'The command exited with code 0.'


def _flow(store: Store, **more: Any) -> None:
    settings = {'states': STATES, 'coordinator': True, 'phases': PHASES, **TWO, **more}
    projects.update(store, OWNER, 'thing', settings=settings)


def _branch(name: str, commit: str, main: bool = False, nxt: bool = False) -> Row:
    """What a machine tells of a branch: its commit, which is the server's too; whether all of it is on main
    (`landed`) and on next (`on_branches`)."""
    return {
        'name': name, 'commit': commit, 'at': 1, 'ahead': 0 if main else 1, 'landed': main, 'behind': 0,
        'files': [], 'remote': True, 'pushed': True, 'there': None, 'dirty': False,
        'on_branches': {'next': nxt},
    }  # fmt: skip


def _sees(store: Store, *seen: Row) -> None:
    told = {**BOX, 'setup': {'thing': {'fetch': '', 'push': ''}}, 'branches': {'thing': list(seen)}}
    sessions.report(store, 'box', {**told, 'repos': ALLOWS, 'protocol': PROTOCOL})


def _ticket(store: Store, key: str, state: str, **more: Any) -> None:
    """A ticket with its branch, standing in `state`: a closed one is put there as if it got there."""
    tickets_write.add(
        store, OWNER, 'thing', key, key=key, state='ready' if state == 'done' else state, **more
    )
    store.set('tickets', {'project': 'thing', 'key': key}, branch=f'story/{key}', state=state)


def _state(store: Store, key: str) -> str:
    return tickets.get(store, 'thing', key)['state']


def _latest(store: Store) -> Row:
    return store.one("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid DESC LIMIT 1")


def _hand_in(store: Store, outcome: str, commit: str, server: Row | None, named: str = '') -> None:
    """Box takes the newest command, and hands in what came of it and what it saw on the server after it."""
    jobs.take(store, 'box')
    result = {
        'outcome': outcome,
        'sentence': SUCCESS if outcome == 'success' else 'The command exited with 2.',
    }
    result |= {'output': 'kairos: step 1 of 2: make prove\n', 'commit': commit}
    told = result | ({'named': named} if named else {})
    jobs.finished(store, 'box', _latest(store)['id'], result=told, server=server)


def _looked(branch: str, to: str, commit: str, tip: str) -> Row:
    return {'branch': branch, 'to': to, 'commit': commit, 'ahead': 0, 'landed': True, 'tip': tip}


def _prove(store: Store) -> Row:
    """The job Prove, due now: it runs on next and moves main to the commit it proved."""
    given = {'name': 'Prove', 'commands': 'make prove\nmake promote', 'branch': 'next', 'moves': 'main'}
    line = schedule.add(store, OWNER, 'thing', {**given, 'minutes': 60})
    store.set('schedule', {'id': line['id']}, due=now() - 60)
    return schedule.get(store, 'thing', line['id'])


def _asks(store: Store) -> list[str]:
    return [row['question'] for row in store.all("SELECT question FROM asks WHERE project = 'thing'")]


@pytest.fixture
def two(store: Store, project: str) -> Store:
    """The stand-in project of two branches, with one machine that sees main at m0 and next at n0."""
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS})
    _flow(store)
    _sees(store, _branch('main', 'm0', main=True), _branch('next', 'n0', main=True, nxt=True))
    return store


def _landed_on_next(store: Store, key: str, commit: str, next_at: str) -> None:
    """The ticket lands on next by its phase: its command exits with 0 and its machine saw it there."""
    phases.tick(store)
    _hand_in(store, 'success', 'x', _looked(f'story/{key}', 'next', commit, next_at))
    phases.settle(store)


def test_a_ticket_lands_on_next_and_a_job_moves_main_to_the_proven_commit_and_then_it_is_done(
    two: Store,
) -> None:
    _ticket(two, 'T-1', 'landing')
    _sees(two, _branch('main', 'm0', main=True), _branch('next', 'n0', main=True, nxt=True),
          _branch('story/T-1', 'c1'))  # fmt: skip
    _landed_on_next(two, 'T-1', 'c1', 'n1')
    assert _state(two, 'T-1') == 'onmain'  # on next; not done: its work is not on main yet
    _sees(two, _branch('main', 'm0', main=True), _branch('next', 'n1', main=True, nxt=True),
          _branch('story/T-1', 'c1', nxt=True))  # fmt: skip
    phases.tick(two)
    assert _state(two, 'T-1') == 'onmain'
    ticket = two.one("SELECT * FROM tickets WHERE key = 'T-1'")
    why, _ = phases._turn(two, projects.get(two, 'thing'), ticket, PHASES['onmain'])
    assert why == 'It waits until its work is on main, as the machines see it.'

    line = _prove(two)
    schedule.start(two)
    assert _latest(two)['payload']['to'] == 'main' and _latest(two)['payload']['ref'] == 'next'
    _hand_in(two, 'success', 'n1', _looked('', 'main', 'n1', 'n1'))  # main is at exactly n1
    commands.settle_moves(two)
    assert _latest(two)['payload']['verdict'] == 'judged' and _latest(two)['state'] == 'done'
    assert schedule.get(two, 'thing', line['id'])['ran'] == 'n1'

    _sees(two, _branch('main', 'n1', main=True), _branch('next', 'n1', main=True, nxt=True),
          _branch('story/T-1', 'c1', main=True, nxt=True))  # fmt: skip
    branches.tell_outside(two)
    phases.tick(two)
    assert _state(two, 'T-1') == 'done'
    assert _asks(two) == []  # every move was the flow's own: nothing moved outside it


def test_work_that_came_onto_next_meanwhile_is_not_moved_along(two: Store) -> None:
    _prove(two)
    schedule.start(two)  # it proves n1; T-2 came onto next as n2 while it ran, and its command took that too
    _hand_in(two, 'success', 'n1', _looked('', 'main', 'n1', 'n2'))
    commands.settle_moves(two)
    job = _latest(two)
    assert job['state'] == 'failed'
    assert 'main is at commit n2, not at the commit it proved, n1' in job['error']
    assert 'moved along without being proven' in job['error']


def test_a_ticket_that_came_meanwhile_waits_while_main_is_at_the_proven_commit(two: Store) -> None:
    _ticket(two, 'T-1', 'onmain')
    _ticket(two, 'T-2', 'onmain')
    _sees(two, _branch('main', 'n1', main=True), _branch('next', 'n2', main=True, nxt=True),
          _branch('story/T-1', 'c1', main=True, nxt=True), _branch('story/T-2', 'c2', nxt=True))  # fmt: skip
    phases.tick(two)
    assert (_state(two, 'T-1'), _state(two, 'T-2')) == ('done', 'onmain')


def test_a_failing_job_sends_back_the_ticket_it_names_and_main_stays_where_it_was(two: Store) -> None:
    _ticket(two, 'T-1', 'onmain')
    _ticket(two, 'T-2', 'ready')
    line = _prove(two)
    schedule.start(two)
    _hand_in(two, 'failed', 'n1', None, named='T-1')
    assert _state(two, 'T-1') == 'building'
    assert tickets.get(two, 'thing', 'T-1')['position'] < tickets.get(two, 'thing', 'T-2')['position']
    said = [a['text'] for a in two.all("SELECT text FROM activity WHERE ticket = 'T-1' AND kind = 'move'")]
    assert any('Prove failed, and named it' in text for text in said)
    finding = "SELECT key FROM tickets WHERE project = 'thing' AND type = 'finding'"
    assert two.all(finding) == []  # it named its ticket: no new one
    assert schedule.get(two, 'thing', line['id'])['ran'] == ''
    tips = two.all("SELECT commit_sha FROM flow_tips WHERE project = 'thing' AND branch = 'main'")
    assert tips == []  # nothing of the flow put main anywhere


def test_a_failing_job_that_names_no_ticket_makes_a_new_one(two: Store) -> None:
    _prove(two)
    schedule.start(two)
    _hand_in(two, 'failed', 'n1', None)
    finding = "SELECT title FROM tickets WHERE project = 'thing' AND type = 'finding'"
    assert [row['title'] for row in two.all(finding)] == ['Prove failed: make prove']


def test_a_branch_moved_outside_the_flow_is_shown_once(two: Store) -> None:
    _prove(two)  # it gives main an arrow
    branches.tell_outside(two)  # main at m0 is where the flow first found it
    assert _asks(two) == []
    _sees(two, _branch('main', 'm9', main=True), _branch('next', 'n0', main=True, nxt=True))
    branches.tell_outside(two)
    branches.tell_outside(two)
    assert _asks(two) == [
        'main moved outside the flow: it is at commit m9, and no step of the flow put it there. Only a step'
        ' with an arrow to main is meant to move it.'
    ]


def test_a_branch_is_not_shown_while_a_step_that_moves_it_is_open(two: Store) -> None:
    _prove(two)
    branches.tell_outside(two)
    schedule.start(two)
    _sees(two, _branch('main', 'n0', main=True), _branch('next', 'n0', main=True, nxt=True))
    branches.tell_outside(two)  # Prove runs, and may have pushed already
    assert _asks(two) == []


def test_a_ticket_starts_once_the_one_it_waits_for_is_on_next(two: Store) -> None:
    _ticket(two, 'T-1', 'onmain')
    _ticket(two, 'T-2', 'ready', blocked_by=['T-1'])
    _sees(two, _branch('story/T-1', 'c1'))
    t2 = tickets.get(two, 'thing', 'T-2')
    assert tickets.open_blockers(two, 'thing', t2) == ['T-1']
    _sees(two, _branch('story/T-1', 'c1', nxt=True))
    assert tickets.open_blockers(two, 'thing', t2) == []


def test_a_finished_branch_that_is_only_on_next_is_kept_by_the_machines(two: Store) -> None:
    _ticket(two, 'T-1', 'done')
    _ticket(two, 'T-2', 'done')
    _sees(two, _branch('story/T-1', 'c1', nxt=True), _branch('story/T-2', 'c2', main=True, nxt=True))
    (told,) = hub_runner._repos(two)
    assert told['closed'] == ['story/T-2'] and told['branches'] == ['next', 'main']


def test_the_branches_are_the_owners_and_hold_main_and_where_tickets_start(
    store: Store, project: str
) -> None:
    with pytest.raises(Refused, match='hold its main branch, main'):
        projects.update(store, OWNER, 'thing', settings={'branches': ['next']})
    with pytest.raises(Refused, match='next is not one'):
        projects.update(store, OWNER, 'thing', settings={'branches': ['main', 'dev'], 'start': 'next'})
    with pytest.raises(Refused, match='List next and main'):
        projects.update(store, OWNER, 'thing', settings={'start': 'next'})
    with pytest.raises(Refused, match='does not list that branch'):
        steps = {'steps': [{'kind': 'wait', 'on': 'next'}], 'back': 'building'}
        projects.update(store, OWNER, 'thing', settings={'phases': {'built': steps}, 'workers': {}})


def test_a_session_is_told_where_new_work_starts(two: Store) -> None:
    assert words._starts(projects.get(two, 'thing')['settings']) == ' New work starts from next.'


def test_a_project_with_one_branch_works_as_before(store: Store, project: str) -> None:
    settings = projects.get(store, 'thing')['settings']
    assert (settings['branches'], projects.start_of(settings)) == ([], 'main')
    assert words._starts(settings) == ''
    sessions.hello(store, 'box', {**BOX, 'protocol': PROTOCOL, 'repos': ALLOWS})
    _ticket(store, 'T-1', 'built')
    _ticket(store, 'T-2', 'ready', blocked_by=['T-1'])
    _sees(store, _branch('story/T-1', 'c1', main=True, nxt=True))
    assert tickets.open_blockers(store, 'thing', tickets.get(store, 'thing', 'T-2')) == ['T-1']  # until done
    _ticket(store, 'T-3', 'done')
    _sees(store, _branch('story/T-3', 'c3', nxt=True))  # on no main: kept by the old rule too
    (told,) = hub_runner._repos(store)
    assert told['closed'] == ['story/T-3'] and told['branches'] == []
    given = {'name': 'P', 'commands': 'make promote', 'moves': 'main', 'minutes': 5}
    line = schedule.add(store, OWNER, 'thing', given)
    assert line['moves'] == 'main'
    _sees(store, _branch('main', 'm9', main=True))
    branches.tell_outside(store)
    branches.tell_outside(store)
    assert _asks(store) == [] and store.all('SELECT * FROM flow_tips') == []
    # Its run proved m1, and its command put a commit of its own on main after it (m2, with m1 in it): as
    # before, the run passed, for its commit is on main. Only a project that lists its branches asks for
    # exactly the proven commit.
    store.set('schedule', {'id': line['id']}, due=now() - 60)
    schedule.start(store)
    _hand_in(store, 'success', 'm1', _looked('', 'main', 'm1', 'm2'))
    commands.settle_moves(store)
    assert _latest(store)['state'] == 'done' and _latest(store)['payload']['verdict'] == 'judged'
