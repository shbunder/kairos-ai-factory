"""Finished means proven: a session closes a ticket only when report, board and main branch agree."""

from pathlib import Path

import pytest
from conftest import AGENT, git
from test_agents_door import use as use_at
from test_gates import BOX, session_on

from kairos import asks, floor, projects, proven, tickets
from kairos.errors import Refused
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key

HOW = 'All checks passed'


def sees(store: Store, machine: str = 'box', project: str = 'thing', **more: object) -> None:
    """What a machine tells about the branch of T-1."""
    one = {'name': 'story/T-1', 'at': 1, 'ahead': 2, 'behind': 0, 'files': [], 'remote': True, 'dirty': False}
    told = {**BOX, 'name': machine.title(), 'branches': {project: [{**one, **more}]}}
    floor.report(store, machine, told)


def state(store: Store, key: str = 'T-1') -> str:
    return tickets.get(store, 'thing', key)['state']


@pytest.fixture
def builder(store: Store, project: str) -> Who:
    tickets.add(store, OWNER, project, 'One', key='T-1', state='ready')
    return session_on(store, 'T-1')


@pytest.fixture
def now_or_never(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proven, 'LOOK', 0)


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


@pytest.mark.usefixtures('now_or_never')
def test_a_difference_waits_for_the_owner_and_nothing_starts_meanwhile(store: Store, builder: Who) -> None:
    projects.update(store, OWNER, 'thing', settings={'auto': True})
    sees(store)
    for _ in range(2):
        with pytest.raises(Refused, match='not on main'):
            proven.move(store, builder, 'thing', 'T-1', 'done', HOW)
    (ask,) = asks.waiting(store, OWNER)  # once, however often it tries
    assert ask['ticket'] == 'T-1' and '2 commits of story/T-1 not on main, as Box sees it' in ask['question']
    floor.end(store, builder.session or '', 'ended')
    assert floor.dispatch(store) == []
    asks.answer(store, OWNER, ask['id'], 'Seen')
    assert floor.dispatch(store) == ['T-1']


@pytest.mark.usefixtures('now_or_never')
def test_the_question_goes_when_the_ticket_moves(store: Store, builder: Who) -> None:
    sees(store)
    with pytest.raises(Refused, match='not on main'):
        proven.move(store, builder, 'thing', 'T-1', 'done', HOW)
    sees(store, ahead=0)
    proven.move(store, builder, 'thing', 'T-1', 'done', HOW)
    assert asks.waiting(store, OWNER) == []


def test_a_session_that_just_landed_waits_for_the_machine_to_look(
    store: Store, builder: Who, monkeypatch: pytest.MonkeyPatch
) -> None:
    sees(store)
    waited = []

    def look(after: int, wait: float) -> int:
        waited.append(wait)
        sees(store, ahead=0)
        return store.count

    monkeypatch.setattr(store, 'wait', look)
    assert proven.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'
    assert len(waited) == 1 and asks.waiting(store, OWNER) == []


@pytest.mark.usefixtures('now_or_never')
def test_the_tool_keeps_the_rule(store: Store, address: str, builder: Who) -> None:
    sees(store)
    key = make_key(store, 'agent', 'laptop')
    with pytest.raises(Exception, match='not on main'):
        use_at(address, key, 'move_ticket', project='thing', key='T-1', state='done', why=HOW)
    assert len(asks.waiting(store, OWNER)) == 1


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
