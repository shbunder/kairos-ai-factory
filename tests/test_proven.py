"""Finished means proven: a person's move closes a ticket only when report, board and main branch agree."""

import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import AGENT, Floor, git, until
from test_agents_door import use as use_at

from kairos import asks, projects, proven, spoken, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import orchestrator, sessions
from kairos.hub import _tick
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key, who_has

HOW = 'All checks passed'
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}


def session_on(store: Store, key: str, role: str = '') -> Who:
    sessions.hello(store, 'box', BOX)
    id = sessions.start(store, OWNER, 'thing', key, role)['id']
    return who_has(store, make_key(store, 'agent', 'a session', 'thing', id)) or AGENT


def sees(store: Store, machine: str = 'box', project: str = 'thing', **more: object) -> None:
    """What a machine tells about the branch of T-1."""
    one = {'name': 'story/T-1', 'at': 1, 'ahead': 2, 'behind': 0, 'files': [], 'remote': True, 'dirty': False}
    told = {**BOX, 'name': machine.title(), 'setup': {project: {}}, 'branches': {project: [{**one, **more}]}}
    sessions.report(store, machine, told)


def state(store: Store, key: str = 'T-1') -> str:
    return tickets.get(store, 'thing', key)['state']


@pytest.fixture
def builder(store: Store, project: str) -> Who:
    """A session opened by hand: the person at work, who closes a ticket. An agent does not move one."""
    sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='building', branch='story/T-1')
    return Who('agent', 'a laptop', 'thing')


def refused(store: Store, who: Who, says: str) -> None:
    with pytest.raises(Refused, match=says):
        proven.move(store, who, 'thing', 'T-1', 'done', HOW)


def shown(store: Store, key: str = 'T-1') -> str:
    """The reason on the ticket, the same on the board and on its own page."""
    with store.change():  # both at one moment: the clock of the hub may run meanwhile
        (card,) = [t for t in tickets.board(store, OWNER, 'thing') if t['key'] == key]
        assert card['unproven'] == tickets.full(store, OWNER, 'thing', key)['unproven']
    return card['unproven'].get('why', '')


def looks(store: Store) -> list[Row]:
    return store.all("SELECT machine, payload FROM jobs WHERE kind = 'see' ORDER BY machine")


@pytest.mark.parametrize('closed', ['done', 'dropped'])
def test_a_session_closes_no_ticket_whose_branch_is_not_on_main(
    store: Store, builder: Who, closed: str
) -> None:
    sees(store)
    for who in (builder, AGENT):
        with pytest.raises(Refused, match='2 commits of story/T-1 not on main, as Box sees it'):
            tickets_move.move(store, who, 'thing', 'T-1', closed, HOW)
    assert state(store) == 'building'
    assert (
        tickets_move.move(store, builder, 'thing', 'T-1', 'built')['state'] == 'built'
    )  # any other state is fine
    sees(store, ahead=0)
    assert tickets_move.move(store, builder, 'thing', 'T-1', closed, HOW)['state'] == closed


def test_the_owner_closes_what_they_want(store: Store, builder: Who) -> None:
    sees(store)
    assert tickets_move.move(store, OWNER, 'thing', 'T-1', 'done')['state'] == 'done'


def test_a_session_says_how_it_was_proven(store: Store, builder: Who) -> None:
    sees(store, ahead=0)
    with pytest.raises(Refused, match='how T-1 was proven'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', '  ')


def test_given_up_is_not_finished_afterwards(store: Store, builder: Who) -> None:
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'dropped')
    sees(store)
    with pytest.raises(Refused, match='not on main'):
        tickets_move.move(store, AGENT, 'thing', 'T-1', 'done', HOW)


def test_what_no_machine_sees_is_not_on_main(store: Store, builder: Who) -> None:
    with pytest.raises(Refused, match=r'No machine sees its branch story/T-1\.'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_work_that_is_not_committed_is_not_on_main(store: Store, builder: Who) -> None:
    sees(store, ahead=0, dirty=True)
    with pytest.raises(Refused, match='on Box has changes that are not committed'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_work_that_landed_as_other_commits_counts(store: Store, builder: Who) -> None:
    sees(store, ahead=2, landed=True)
    assert tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'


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
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)
    else:
        with pytest.raises(Refused, match='as Laptop sees it'):
            tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_there_is_no_way_around_by_adding_or_editing(store: Store, builder: Who) -> None:
    sees(store)
    with pytest.raises(Refused, match='Nobody adds a ticket in Done'):  # nobody adds in a closed state
        tickets_write.add(store, AGENT, 'thing', 'Two', state='done', branch='story/T-1')
    with pytest.raises(Refused, match='Only people take the branch'):
        tickets_write.edit(store, AGENT, 'thing', 'T-1', branch='')


def test_a_ticket_is_not_proven_by_calling_its_branch_the_main_branch(store: Store, builder: Who) -> None:
    sees(store)
    tickets_write.edit(store, AGENT, 'thing', 'T-1', branch='main')
    with pytest.raises(Refused, match='Its branch is main, the main branch itself'):
        tickets_move.move(store, AGENT, 'thing', 'T-1', 'done', HOW)
    said = tickets.full(store, OWNER, 'thing', 'T-1')['activity'][0]
    assert said['text'] == 'Changed branch. The branch was story/T-1 and is main' and said['by'] == AGENT.name


def test_a_ticket_is_not_proven_by_calling_the_main_branch_its_branch(store: Store, builder: Who) -> None:
    sees(store)
    with pytest.raises(Refused, match="Only the owner can change a project's settings"):
        projects.update(store, AGENT, 'thing', settings={'branch': 'story/T-1'})
    projects.update(store, OWNER, 'thing', settings={'branch': 'story/T-1'})  # also when the owner did it
    with pytest.raises(Refused, match='Its branch is story/T-1, the main branch itself'):
        tickets_move.move(store, AGENT, 'thing', 'T-1', 'done', HOW)
    (said,) = store.all("SELECT text, by FROM activity WHERE kind = 'project' AND text LIKE 'The main%'")
    assert said == {'text': 'The main branch is now story/T-1. It was main', 'by': OWNER.name}


IN = {'landed': True, 'ahead': 0}


@pytest.mark.parametrize(
    ('own', 'server', 'closes'),
    [
        ({'at': 2, **IN}, {'at': 1, **IN}, True),  # only main was pushed from here
        ({'at': 1, **IN}, {'at': 2, **IN}, True),  # an old copy here
        ({'at': 1, **IN}, {'at': 2, 'ahead': 1, 'landed': False}, False),  # more was pushed from elsewhere
        ({'at': 3, **IN}, {'at': 2, 'ahead': 1, 'landed': False}, False),  # also when that is the older one
    ],
)
def test_the_commit_on_the_server_counts_too(
    store: Store, builder: Who, own: Row, server: Row, closes: bool
) -> None:
    ids = {'commit': 'a', 'there': {'commit': 'b', **server}}
    sees(store, pushed=False, **own, **ids)
    if closes:
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)
    else:
        with pytest.raises(Refused, match='1 commit of story/T-1 on the server not on main, as Box'):
            tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_two_commits_of_the_same_second_are_two(store: Store, builder: Who) -> None:
    sees(store, 'laptop', commit='a', **IN)
    sees(store, 'box', commit='b', landed=False)
    with pytest.raises(Refused, match='as Box sees it'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_machine_that_is_off_with_an_older_copy_holds_nothing_up(store: Store, builder: Who) -> None:
    sees(store, 'laptop', commit='a', at=1, pushed=True, landed=False)
    sees(store, 'box', commit='c', at=3, ahead=0, landed=True, there={'commit': 'b', 'at': 2, **IN})
    assert tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'


def test_a_commit_only_one_machine_has_does_not_make_a_pushed_one_old(store: Store, builder: Who) -> None:
    # The laptop's commit is newer, on main, and was never pushed; box's pushed one is what the server has.
    sees(store, 'laptop', commit='a', at=5, pushed=False, remote=False, landed=True, ahead=0)
    sees(store, 'box', commit='b', at=3, ahead=1, landed=False)
    with pytest.raises(Refused, match='not on main, as Box sees it'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_an_older_pushed_copy_with_changes_not_committed_is_said(store: Store, builder: Who) -> None:
    sees(store, 'laptop', commit='a', at=1, pushed=True, landed=False, dirty=True)
    sees(store, 'box', commit='c', at=3, ahead=0, landed=True, there={'commit': 'b', 'at': 2, **IN})
    with pytest.raises(Refused, match='on Laptop has changes that are not committed'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_what_is_only_on_one_machine_counts_however_old(store: Store, builder: Who) -> None:
    there = {'commit': 'b', 'at': 2, **IN}
    sees(store, 'laptop', commit='a', at=1, pushed=False, landed=False, there=there)
    sees(store, 'box', commit='b', at=2, pushed=True, **IN)
    with pytest.raises(Refused, match='as Laptop sees it'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_branch_deleted_after_it_landed_still_counts(store: Store, builder: Who) -> None:
    sees(store, ahead=0, landed=True)
    for _ in range(2):
        sessions.report(store, 'box', {**BOX, 'branches': {'thing': []}})
    assert floor_machines.branches(store, OWNER, 'thing') == []
    assert tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)['state'] == 'done'


@pytest.mark.parametrize(
    'last', [{}, {'landed': True, 'dirty': True}, {'landed': True, 'there': {'ahead': 1, 'landed': False}}]
)
def test_a_branch_deleted_before_it_landed_does_not(store: Store, builder: Who, last: Row) -> None:
    sees(store, **last)
    sessions.report(store, 'box', {**BOX, 'branches': {'thing': []}})
    with pytest.raises(Refused, match='No machine sees its branch'):
        tickets_move.move(store, builder, 'thing', 'T-1', 'done', HOW)


def test_a_refusal_is_on_the_ticket_and_the_owner_is_asked_nothing(store: Store, builder: Who) -> None:
    sees(store)
    for _ in range(2):
        refused(store, builder, 'T-1 does not close: 2 commits of story/T-1 not on main, as Box sees it')
    assert shown(store) == '2 commits of story/T-1 not on main, as Box sees it.'
    assert state(store) == 'building' and asks.waiting(store, OWNER) == []
    told = [a for a in tickets.full(store, OWNER, 'thing', 'T-1')['activity'] if a['kind'] == 'unproven']
    assert [a['by'] for a in told] == [builder.name]  # once, however often it tries
    # Not checked here any more: that a refused session that ends holds up no next start. It was for an
    # agent's refused close, and an agent no longer closes a ticket (KAI-333); a person's session has none.


def test_the_reason_follows_what_the_machines_see_and_goes(store: Store, builder: Who) -> None:
    sees(store)
    refused(store, builder, '2 commits')
    tickets_move.move(store, builder, 'thing', 'T-1', 'built')
    sees(store, ahead=0, dirty=True)  # another difference is still one
    proven.settle(store)
    assert shown(store) == 'The folder of story/T-1 on Box has changes that are not committed.'
    sees(store, ahead=0)
    proven.settle(store)
    assert shown(store) == '' and state(store) == 'built'


def test_a_project_that_is_gone_does_not_stop_the_round_for_the_others(store: Store, builder: Who) -> None:
    sees(store)
    refused(store, builder, '2 commits')
    gone = {'state': 'done', 'why': 'Said before.'}
    store.add(
        'tickets', project='gone', key='G-1', title='Gone', state='building', branch='story/G-1',
        unproven=gone, position=1, created=1, updated=1,
    )  # fmt: skip
    sees(store, ahead=0)
    proven.settle(store)
    assert shown(store) == ''
    assert tickets.get(store, 'gone', 'G-1')['unproven'] == gone


def test_the_clock_of_the_hub_takes_the_reason_away(store: Store, builder: Who) -> None:
    sees(store)
    refused(store, builder, '2 commits')
    sees(store, ahead=0)
    over = threading.Event()
    clock = threading.Thread(target=_tick, args=(store, over, 0.01))
    clock.start()
    try:
        until(lambda: shown(store) == '')
    finally:
        over.set()
        clock.join()


def test_the_reason_goes_when_the_owner_closes_it(store: Store, builder: Who) -> None:
    sees(store)
    refused(store, builder, '2 commits')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'done')
    assert shown(store) == ''


def test_the_orchestrator_hears_it_as_news(store: Store, builder: Who) -> None:
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})
    sees(store)
    orchestrator.wake(store)  # from here on it is news
    refused(store, builder, '2 commits')
    assert orchestrator.wake(store) == ['thing']
    (said,) = store.all("SELECT text FROM messages WHERE who = 'Kairos'")
    reason = '2 commits of story/T-1 not on main, as Box sees it.'
    says = f'{spoken.SAYS["unproven"]} | ticket: "T-1" | reason: "{reason}"'
    assert f'Session "{builder.name}" | {says}' in said['text']


def test_the_machines_that_are_on_are_asked_to_look_again(store: Store, builder: Who) -> None:
    for name in ('box', 'laptop'):
        sees(store, name)
    sees(store, 'other', project='elsewhere')
    store.run("UPDATE machines SET seen = 0 WHERE id = 'laptop'")
    for _ in range(2):  # one that still waits there is enough
        refused(store, builder, 'asked to look again: .*try again in half a minute')
    assert looks(store) == [{'machine': 'box', 'payload': {'project': 'thing'}}]
    floor_jobs.take(store, 'box')  # it may have looked before this try
    refused(store, builder, 'asked to look again')
    assert len(looks(store)) == 2


def test_with_every_machine_off_the_session_hears_at_once_what_is_known(store: Store, builder: Who) -> None:
    sees(store)
    store.run('UPDATE machines SET seen = 0')
    refused(store, builder, '2 commits of story/T-1 not on main.*No machine that is on works with')
    assert shown(store).startswith('2 commits') and looks(store) == []


def test_the_tool_keeps_the_rule(store: Store, address: str, builder: Who) -> None:
    sees(store)
    key = make_key(store, 'agent', 'laptop')
    with pytest.raises(Exception, match='not on main'):
        use_at(address, key, 'move_ticket', project='thing', key='T-1', state='done', why=HOW)
    assert shown(store).startswith('2 commits')


def test_what_landed_from_another_computer_is_seen_at_once(go: Callable[..., Floor], repo: Path) -> None:
    it = go()
    projects.update(it.store, OWNER, 'thing', settings={'phases': {}})  # only then must done work be on main
    until(lambda: any('thing' in (m['report'].get('setup') or {}) for m in floor_machines.machines(it.store)))
    tickets_write.add(it.store, OWNER, 'thing', 'One', key='T-1')
    tickets_write.edit(it.store, OWNER, 'thing', 'T-1', branch='story/T-1')
    first = repo.parent / 'first'
    git(first, 'checkout', '-q', '-b', 'story/T-1')
    (first / 'README.md').write_text('# Blue thing\n')
    git(first, 'commit', '-q', '-a', '-m', 'Work')
    git(first, 'push', '-q', str(repo), 'story/T-1')

    def closes() -> bool:
        try:
            return proven.move(it.store, AGENT, 'thing', 'T-1', 'done', HOW)['state'] == 'done'
        except Refused:
            return False

    assert not closes()
    until(
        lambda: not closes() and shown(it.store).startswith('1 commit of story/T-1 not on main, as Big Box')
    )
    git(first, 'push', '-q', str(repo), 'story/T-1:main')
    until(closes)  # long before the three minutes of its own round


def test_a_runner_tells_of_the_commit_on_the_server(repo: Path, tmp_path: Path) -> None:
    first, spaces = tmp_path / 'first', Workspaces(tmp_path / 'work')
    folder = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')

    def seen() -> tuple[bool, bool, bool | None]:
        """Its own commit: on main, on the server. And whether the server's is on main, when it is another."""
        spaces.refresh('thing', str(repo))
        (one,) = spaces.branches('thing', 'main')
        return one['landed'], one['pushed'], one['there'] and one['there']['landed']

    def more(where: Path, to: str) -> None:
        (where / f'{to[-3:]}.txt').write_text('More\n')
        git(where, 'add', '.')
        git(where, 'commit', '-q', '-m', 'More')
        git(where, 'push', '-q', str(repo), f'HEAD:refs/heads/{to}')

    assert seen() == (True, False, None)  # only here
    git(first, 'push', '-q', str(repo), 'main:refs/heads/story/T-1')
    assert seen() == (True, True, None)
    more(folder, 'main')  # landed from here; the branch on the server stays behind
    assert seen() == (True, False, True)
    more(first, 'story/T-1')  # and then somebody else pushed to it
    assert seen() == (True, False, False)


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
