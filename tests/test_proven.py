"""Finished means proven: a session closes a ticket only when report, board and main branch agree."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import AGENT, Floor, git, until
from test_agents_door import use as use_at
from test_gates import BOX, session_on

from kairos import asks, floor, projects, proven, tickets
from kairos.errors import Refused
from kairos.hub import _tick
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key

HOW = 'All checks passed'


def sees(store: Store, machine: str = 'box', project: str = 'thing', **more: object) -> None:
    """What a machine tells about the branch of T-1."""
    one = {'name': 'story/T-1', 'at': 1, 'ahead': 2, 'behind': 0, 'files': [], 'remote': True, 'dirty': False}
    told = {**BOX, 'name': machine.title(), 'setup': {project: {}}, 'branches': {project: [{**one, **more}]}}
    floor.report(store, machine, told)


def state(store: Store, key: str = 'T-1') -> str:
    return tickets.get(store, 'thing', key)['state']


@pytest.fixture
def builder(store: Store, project: str) -> Who:
    tickets.add(store, OWNER, project, 'One', key='T-1', state='ready')
    return session_on(store, 'T-1')


class Box:
    """A machine that works on the project. `sees`: what it finds each time it is asked to look again."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.sees: Row = {}
        self.error = ''
        self.looked = 0

    def look(self, after: int = 0, wait: float = 0) -> int:
        """In the place of `store.wait`: the machine does what was asked while the session waits."""
        for job in floor.take(self.store, 'box'):
            if job['kind'] == 'see':
                assert job['space'] == 'thing'
                self.looked += 1
                if not self.error:
                    sees(self.store, **self.sees)
                floor.finished(self.store, 'box', job['id'], self.error)
        return self.store.count


@pytest.fixture
def box(store: Store, builder: Who, monkeypatch: pytest.MonkeyPatch) -> Box:
    one = Box(store)
    sees(store)
    monkeypatch.setattr(store, 'wait', one.look)
    return one


def refused(store: Store, who: Who, says: str) -> None:
    with pytest.raises(Refused, match=says):
        proven.move(store, who, 'thing', 'T-1', 'done', HOW)


@pytest.mark.parametrize('closed', ['done', 'dropped'])
def test_a_session_closes_no_ticket_whose_branch_is_not_on_main(
    store: Store, builder: Who, closed: str
) -> None:
    sees(store)
    for who in (builder, AGENT):
        with pytest.raises(Refused, match='2 commits of story/T-1 not on main, as Box sees it'):
            tickets.move(store, who, 'thing', 'T-1', closed, HOW)
    assert state(store) == 'building'
    assert (
        tickets.move(store, builder, 'thing', 'T-1', 'built')['state'] == 'built'
    )  # any other state is fine
    sees(store, ahead=0)
    assert tickets.move(store, builder, 'thing', 'T-1', closed, HOW)['state'] == closed


def test_the_owner_closes_what_they_want(store: Store, builder: Who) -> None:
    sees(store)
    assert tickets.move(store, OWNER, 'thing', 'T-1', 'done')['state'] == 'done'


def test_a_session_says_how_it_was_proven(store: Store, builder: Who) -> None:
    sees(store, ahead=0)
    with pytest.raises(Refused, match='how T-1 was proven'):
        tickets.move(store, builder, 'thing', 'T-1', 'done', '  ')


def test_given_up_is_not_finished_afterwards(store: Store, builder: Who) -> None:
    tickets.move(store, OWNER, 'thing', 'T-1', 'dropped')
    sees(store)
    with pytest.raises(Refused, match='not on main'):
        tickets.move(store, AGENT, 'thing', 'T-1', 'done', HOW)


def test_what_no_machine_sees_is_not_on_main(store: Store, builder: Who) -> None:
    with pytest.raises(Refused, match=r'No machine sees its branch story/T-1\.'):
        tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_work_that_is_not_committed_is_not_on_main(store: Store, builder: Who) -> None:
    sees(store, ahead=0, dirty=True)
    with pytest.raises(Refused, match='on Box has changes that are not committed'):
        tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_work_that_landed_as_other_commits_counts(store: Store, builder: Who) -> None:
    sees(store, ahead=2, landed=True)
    assert tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'


@pytest.mark.parametrize(
    ('old', 'new', 'closes'),
    [
        ({'at': 1}, {'at': 1}, True),  # the same commit; this one looked at main longer ago
        ({'at': 1}, {'at': 2}, True),  # somebody went on with what was pushed here
        ({'at': 1, 'remote': False}, {'at': 2}, False),  # never pushed, so it is only here
        ({'at': 3}, {'at': 2}, False),  # more was done here since
    ],
)
def test_two_machines_that_see_different_things(
    store: Store, builder: Who, old: Row, new: Row, closes: bool
) -> None:
    sees(store, 'laptop', **old)
    sees(store, 'box', ahead=0, **new)
    if closes:
        tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)
    else:
        with pytest.raises(Refused, match='as Laptop sees it'):
            tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_branch_of_a_further_repository_is_its_own(store: Store, builder: Who) -> None:
    more = [{'name': 'kit', 'address': 'https://github.com/someone/kit.git', 'branch': 'trunk'}]
    projects.update(store, OWNER, 'thing', repos=more)
    tickets.edit(store, OWNER, 'thing', 'T-1', repo='kit')
    sees(store, ahead=0)  # the branch of that name in the first repository
    sees(store, project='thing.kit')
    with pytest.raises(Refused, match='kit:story/T-1 not on trunk'):
        tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_gate_takes_along_only_what_is_on_main(store: Store, builder: Who) -> None:
    tickets.add(store, OWNER, 'thing', 'Both', key='G-1', type='gate', covers=['T-1'])
    for key in ('T-1', 'G-1'):
        tickets.move(store, OWNER, 'thing', key, 'landed')
    sees(store)
    with pytest.raises(Refused, match='G-1 does not close: T-1: 2 commits'):
        tickets.move(store, AGENT, 'thing', 'G-1', 'done', HOW)
    assert (state(store), state(store, 'G-1')) == ('landed', 'landed')
    sees(store, ahead=0)
    tickets.move(store, AGENT, 'thing', 'G-1', 'done', HOW)
    assert state(store) == 'done'


def test_there_is_no_way_around_by_adding_or_editing(store: Store, builder: Who) -> None:
    sees(store)
    with pytest.raises(Refused, match='not on main'):
        tickets.add(store, AGENT, 'thing', 'Two', state='done', branch='story/T-1')
    with pytest.raises(Refused, match='Only people take the branch'):
        tickets.edit(store, AGENT, 'thing', 'T-1', branch='')


def test_a_ticket_is_not_proven_by_calling_its_branch_the_main_branch(store: Store, builder: Who) -> None:
    sees(store)
    tickets.edit(store, AGENT, 'thing', 'T-1', branch='main')
    with pytest.raises(Refused, match='Its branch is main, the main branch itself'):
        tickets.move(store, AGENT, 'thing', 'T-1', 'done', HOW)
    said = tickets.full(store, OWNER, 'thing', 'T-1')['activity'][0]
    assert said['text'] == 'Changed branch. The branch was story/T-1 and is main' and said['by'] == AGENT.name


def test_a_ticket_is_not_proven_by_calling_the_main_branch_its_branch(store: Store, builder: Who) -> None:
    sees(store)
    projects.update(store, AGENT, 'thing', settings={'branch': 'story/T-1'})
    with pytest.raises(Refused, match='Its branch is story/T-1, the main branch itself'):
        tickets.move(store, AGENT, 'thing', 'T-1', 'done', HOW)
    (said,) = store.all("SELECT text, by FROM activity WHERE kind = 'project' AND text LIKE 'The main%'")
    assert said == {'text': 'The main branch is now story/T-1. It was main', 'by': AGENT.name}


def test_a_branch_that_is_elsewhere_at_another_commit_is_not_proven(store: Store, builder: Who) -> None:
    sees(store, 'laptop', at=2, ahead=0, landed=True)
    sees(store, 'box', at=1, ahead=0, landed=True, apart=True)
    with pytest.raises(Refused, match='at another commit on Box than on the server'):
        tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_branch_deleted_after_it_landed_still_counts(store: Store, builder: Who) -> None:
    sees(store, ahead=0, landed=True)
    for _ in range(2):
        floor.report(store, 'box', {**BOX, 'branches': {'thing': []}})
    assert floor.branches(store, OWNER, 'thing') == []
    assert tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'


@pytest.mark.parametrize('last', [{}, {'landed': True, 'dirty': True}, {'landed': True, 'apart': True}])
def test_a_branch_deleted_before_it_landed_does_not(store: Store, builder: Who, last: Row) -> None:
    sees(store, **last)
    floor.report(store, 'box', {**BOX, 'branches': {'thing': []}})
    with pytest.raises(Refused, match='No machine sees its branch'):
        tickets.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_difference_waits_for_the_owner_and_nothing_starts_meanwhile(
    store: Store, builder: Who, box: Box
) -> None:
    projects.update(store, OWNER, 'thing', settings={'auto': True})
    for _ in range(2):
        refused(store, builder, 'not on main.*the owner was asked')
    (ask,) = asks.waiting(store, OWNER)  # once, however often it tries
    assert ask['ticket'] == 'T-1' and '2 commits of story/T-1 not on main, as Box sees it' in ask['question']
    floor.end(store, builder.session or '', 'ended')
    proven.settle(store)
    assert floor.dispatch(store) == []
    asks.answer(store, OWNER, ask['id'], 'Seen')
    assert floor.dispatch(store) == ['T-1']


def test_the_question_and_the_hold_go_when_the_difference_is_gone(
    store: Store, builder: Who, box: Box
) -> None:
    projects.update(store, OWNER, 'thing', settings={'auto': True})
    refused(store, builder, 'the owner was asked')
    floor.end(store, builder.session or '', 'ended')
    sees(store, ahead=0)
    proven.settle(store)
    assert asks.waiting(store, OWNER) == []
    assert floor.dispatch(store) == ['T-1']


def test_the_clock_of_the_hub_takes_the_question_away(store: Store, builder: Who, box: Box) -> None:
    refused(store, builder, 'the owner was asked')
    sees(store, ahead=0)
    over = threading.Event()
    clock = threading.Thread(target=_tick, args=(store, over, 0.01))
    clock.start()
    try:
        until(lambda: asks.waiting(store, OWNER) == [])
    finally:
        over.set()
        clock.join()


def test_the_question_goes_when_the_ticket_moves(store: Store, builder: Who, box: Box) -> None:
    refused(store, builder, 'the owner was asked')
    tickets.move(store, builder, 'thing', 'T-1', 'built')
    assert asks.waiting(store, OWNER) == []


def test_what_the_owner_answered_is_not_asked_again(store: Store, builder: Who, box: Box) -> None:
    refused(store, builder, 'the owner was asked')
    asks.answer(store, OWNER, asks.waiting(store, OWNER)[0]['id'], 'Seen')
    box.sees = {'ahead': 3, 'at': 2}  # one more commit is the same kind of difference
    refused(store, builder, '3 commits.*the owner answered about this before')
    assert asks.waiting(store, OWNER) == []
    box.sees = {'ahead': 3, 'at': 2, 'dirty': True}  # this is another kind
    refused(store, builder, 'the owner was asked')
    assert 'not committed' in asks.waiting(store, OWNER)[0]['question']


def test_a_session_that_just_landed_waits_for_the_machine_to_look(
    store: Store, builder: Who, box: Box
) -> None:
    box.sees = {'ahead': 0}
    assert proven.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'
    assert box.looked == 1 and asks.waiting(store, OWNER) == []


def test_nobody_is_asked_before_a_machine_looked(
    store: Store, builder: Who, box: Box, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proven, 'LOOK', 0)  # the machine is slow
    for _ in range(2):
        refused(store, builder, 'No machine looked again yet. Try again')
    assert asks.waiting(store, OWNER) == []
    monkeypatch.setattr(proven, 'LOOK', 20)
    refused(store, builder, 'the owner was asked')
    assert box.looked == 1  # the request that was open is not left again


def test_a_machine_that_could_not_fetch_did_not_look(store: Store, builder: Who, box: Box) -> None:
    box.error = 'git fetch: no such repository'
    refused(store, builder, 'No machine looked again yet. Try again')
    assert box.looked == 1 and asks.waiting(store, OWNER) == []


def test_no_machine_that_is_on_is_no_question(store: Store, builder: Who) -> None:
    sees(store)
    store.run('UPDATE machines SET seen = 0')
    refused(store, builder, 'No machine looked again yet. Try again')
    assert asks.waiting(store, OWNER) == [] and store.all("SELECT * FROM jobs WHERE kind = 'see'") == []


def test_a_hub_that_stops_lets_a_waiting_session_go(store: Store, builder: Who) -> None:
    sees(store)
    threading.Timer(0.2, store.stop_waiting).start()
    started = time.monotonic()
    refused(store, builder, 'No machine looked again yet')
    assert time.monotonic() - started < 5 and asks.waiting(store, OWNER) == []


def test_the_tool_keeps_the_rule(store: Store, address: str, builder: Who, box: Box) -> None:
    key = make_key(store, 'agent', 'laptop')
    with pytest.raises(Exception, match='not on main'):
        use_at(address, key, 'move_ticket', project='thing', key='T-1', state='done', why=HOW)
    assert len(asks.waiting(store, OWNER)) == 1


def test_what_landed_from_another_computer_is_seen_at_once(go: Callable[..., Floor], repo: Path) -> None:
    it = go()
    until(lambda: any('thing' in (m['report'].get('setup') or {}) for m in floor.machines(it.store)))
    tickets.add(it.store, OWNER, 'thing', 'One', key='T-1')
    tickets.edit(it.store, OWNER, 'thing', 'T-1', branch='story/T-1')
    first = repo.parent / 'first'
    git(first, 'checkout', '-q', '-b', 'story/T-1')
    (first / 'README.md').write_text('# Blue thing\n')
    git(first, 'commit', '-q', '-a', '-m', 'Work')
    git(first, 'push', '-q', str(repo), 'story/T-1')
    with pytest.raises(Refused, match=r'1 commit of story/T-1 not on main, as Big Box sees it.*was asked'):
        proven.move(it.store, AGENT, 'thing', 'T-1', 'done', HOW)
    git(first, 'push', '-q', str(repo), 'story/T-1:main')
    assert proven.move(it.store, AGENT, 'thing', 'T-1', 'done', HOW)['state'] == 'done'
    assert asks.waiting(it.store, OWNER) == []


def test_a_runner_sees_that_the_server_has_another_commit(repo: Path, tmp_path: Path) -> None:
    first, spaces = tmp_path / 'first', Workspaces(tmp_path / 'work')
    spaces.for_branch('thing', str(repo), 'main', 'story/T-1')

    def apart() -> tuple[bool, bool]:
        spaces.refresh('thing', str(repo))
        (one,) = spaces.branches('thing', 'main')
        return one['remote'], one['apart']

    assert apart() == (False, False)  # only here
    git(first, 'push', '-q', str(repo), 'main:refs/heads/story/T-1')
    assert apart() == (True, False)
    git(first, 'commit', '-q', '-m', 'More', '--allow-empty')
    git(first, 'push', '-q', str(repo), 'main:refs/heads/story/T-1')
    assert apart() == (True, True)


def test_a_runner_sees_work_that_was_squashed(repo: Path, tmp_path: Path) -> None:
    first, spaces = tmp_path / 'first', Workspaces(tmp_path / 'work')

    def landed() -> dict[str, bool]:
        spaces.refresh('thing', str(repo))
        return {b['name']: b['landed'] for b in spaces.branches('thing', 'main')}

    git(first, 'checkout', '-q', '-b', 'story/T-1')
    for word in ('Blue', 'Navy'):
        (first / 'README.md').write_text(f'# {word} thing\n')
        git(first, 'commit', '-q', '-a', '-m', word)
    git(first, 'push', '-q', str(repo), 'story/T-1')
    assert landed() == {'story/T-1': False}
    git(first, 'checkout', '-q', 'main')
    git(first, 'merge', '-q', '--squash', 'story/T-1')
    git(first, 'commit', '-q', '-m', 'T-1')
    git(first, 'push', '-q', str(repo), 'main')
    assert landed() == {'story/T-1': True}
    (first / 'README.md').write_text('# Red thing\n')  # what comes later does not undo it
    git(first, 'commit', '-q', '-a', '-m', 'Red')
    git(first, 'push', '-q', str(repo), 'main')
    assert landed() == {'story/T-1': True}
