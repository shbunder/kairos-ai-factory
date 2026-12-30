"""A finished branch goes, on the machines and on the server, and nothing is lost with it (KAI-208).

The hub says which may go: `finished.for_machines`. The runner looks once more at the commits and the folder,
on real git here, and removes: `Workspaces.remove`. Each reason to keep a branch has a test that fails when
the rule for it is taken out."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import Floor, People, git, until

from kairos import PROTOCOL, hub_runner, landed, projects, schedule, tickets, tickets_group, tickets_write
from kairos.errors import Refused
from kairos.floor import finished, jobs, sessions
from kairos.floor.shared import _job
from kairos.runner import workspace
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store, now
from kairos.who import OWNER

NAME = 'story/T-1'
BOX = {
    'name': 'Box',
    'agents': ['claude-code'],
    'room': 9,
    'repos': ['github.com/someone/*'],
    'protocol': PROTOCOL,
}


# What the hub lets go. The machines are stand-ins that tell what they see, as a runner does.


def seen(name: str = NAME, commit: str = 'c1', ahead: int = 0, **more: Any) -> Row:
    return {
        'name': name, 'commit': commit, 'at': 1, 'ahead': ahead, 'landed': not ahead, 'behind': 0,
        'files': [], 'subject': 'Paint it', 'remote': True, 'pushed': True, 'there': None, 'folder': '',
        'dirty': False, **more,
    }  # fmt: skip


def says(store: Store, *rows: Row, machine: str = 'box') -> None:
    sessions.report(store, machine, {**BOX, 'branches': {'thing': list(rows)}})


def ticket(store: Store, key: str = 'T-1', state: str = 'done', branch: str = '') -> None:
    tickets_write.add(store, OWNER, 'thing', key, key=key)
    store.set('tickets', {'project': 'thing', 'key': key}, branch=branch or f'story/{key}', state=state)


def free(store: Store) -> list[str]:
    (told,) = hub_runner._repos(store)
    return told['finished']


@pytest.fixture
def over(store: Store, project: str) -> Store:
    """T-1 is done, and all of its branch is on main."""
    ticket(store)
    says(store, seen())
    assert free(store) == [NAME]
    return store


def test_a_branch_with_a_commit_that_is_not_on_main_stays_though_its_ticket_is_done(over: Store) -> None:
    says(over, seen(ahead=1))
    assert free(over) == []
    says(over, seen(ahead=1, landed=True))  # it came to main as another commit: its own are nowhere else
    assert free(over) == []
    says(over, seen(there={'commit': 'c2', 'at': 2, 'ahead': 1, 'landed': False}))  # pushed from elsewhere
    assert free(over) == []


def test_a_branch_that_is_only_on_the_other_branch_of_the_project_stays(over: Store) -> None:
    projects.update(over, OWNER, 'thing', settings={'branches': ['next', 'main'], 'start': 'next'})
    says(over, seen(ahead=1, on_branches={'next': True}))
    assert free(over) == []
    says(over, seen(on_branches={'next': True}))
    assert free(over) == [NAME]


def test_a_commit_on_another_machine_that_is_not_on_main_keeps_it(over: Store) -> None:
    says(over, seen(commit='c2', ahead=1, remote=False), machine='mac')
    assert free(over) == []
    says(over, seen(ahead=1), machine='mac')  # the same commit: it looked at main longer ago
    assert free(over) == [NAME]


def test_changes_that_are_not_committed_on_one_machine_keep_it_on_every_other(over: Store) -> None:
    says(over, seen(folder='/work/T-1', dirty=True), machine='mac')
    assert free(over) == []  # or the box would take it from the server
    says(over, seen(folder='/work/T-1'), machine='mac')
    assert free(over) == [NAME]


def test_an_open_ticket_keeps_its_branch(over: Store) -> None:
    over.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='building')
    assert free(over) == [] and hub_runner._repos(over)[0]['closed'] == []
    over.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='done')
    ticket(over, 'T-2', 'ready', NAME)  # another ticket, on the same branch
    assert free(over) == [] and hub_runner._repos(over)[0]['closed'] == []


def test_a_group_keeps_its_branch_until_each_of_its_tickets_is_closed(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, 'thing', key, key=key)
    tickets_group.make(store, OWNER, 'thing', ['T-1', 'T-2'])
    says(store, seen('group/T-1'))
    for key, state in (('T-1', 'done'), ('T-2', 'ready')):
        store.set('tickets', {'project': 'thing', 'key': key}, state=state)
    assert free(store) == [] and hub_runner._repos(store)[0]['closed'] == []
    for key, state in (('T-1', 'ready'), ('T-2', 'dropped')):
        store.set('tickets', {'project': 'thing', 'key': key}, state=state)
    assert free(store) == [] and hub_runner._repos(store)[0]['closed'] == []
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='done')
    assert free(store) == ['group/T-1'] and hub_runner._repos(store)[0]['closed'] == ['group/T-1']


@pytest.mark.parametrize('state', ['queued', 'working', 'waiting', 'held'])
def test_a_session_keeps_the_branch_it_works_on(over: Store, state: str) -> None:
    fields = {'project': 'thing', 'machine': 'mac', 'started': now(), 'updated': now()}
    over.add('sessions', id='s', branch=NAME, state=state, **fields)
    assert free(over) == [] and hub_runner._repos(over)[0]['closed'] == []
    over.set('sessions', {'id': 's'}, state='ended')
    assert free(over) == [NAME]


def test_a_session_that_has_the_closed_ticket_keeps_its_branch(over: Store) -> None:
    over.set('tickets', {'project': 'thing', 'key': 'T-1'}, session='by-hand')
    assert free(over) == []


@pytest.mark.parametrize(
    'given',
    [
        {'ref': NAME},  # a step of a phase that runs on the branch
        {'ref': 'main', 'branches': NAME, 'to': 'main'},  # one that lands it
        {
            'ref': 'main',
            'group': [{'ticket': 'T-9', 'branch': 'story/T-9'}, {'ticket': 'T-1', 'branch': NAME}],
        },
        {'branches': f'story/T-9, {NAME}'},  # as the owner typed them
    ],
)
def test_a_step_or_a_job_that_waits_or_runs_on_a_branch_keeps_it(over: Store, given: Row) -> None:
    sessions.hello(over, 'box', BOX)
    says(over, seen())
    job = _job(over, 'box', 'command', '', {'project': 'thing', 'command': 'make check', **given})
    assert free(over) == []  # it waits to run
    assert [one['id'] for one in jobs.take(over, 'box')] == [job]
    assert free(over) == []  # it runs
    payload = over.one('SELECT payload FROM jobs WHERE id = ?', job)['payload']
    over.set('jobs', {'id': job}, state='done', payload={**payload, 'verdict': 'pending'})
    assert free(over) == []  # it is judged by where the branch is
    over.set('jobs', {'id': job}, payload={**payload, 'verdict': 'judged'})
    assert free(over) == [NAME]


@pytest.mark.parametrize('which', ['branch', 'moves'])
def test_a_line_of_the_schedule_keeps_the_branch_it_names(over: Store, which: str) -> None:
    schedule.add(over, OWNER, 'thing', {'name': 'P', 'commands': 'make', 'minutes': 5, which: NAME})
    assert free(over) == []


def test_a_branch_somebody_named_is_theirs(over: Store) -> None:
    ticket(over, 'T-2', branch='develop')
    says(over, seen(), seen('develop'), seen('try/one'), seen('story/unknown'))
    assert free(over) == [NAME]


# What the runner removes, on real git.


@pytest.fixture
def spaces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspaces:
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)  # its folder was handed out long ago
    return Workspaces(tmp_path / 'work')


def work(spaces: Workspaces, repo: Path, name: str = NAME) -> Path:
    """A branch with one commit of its own, in a folder of its own, pushed."""
    folder = spaces.for_branch('thing', str(repo), 'main', name)
    (folder / name.replace('/', '-')).write_text('work')
    git(folder, 'add', '.')
    git(folder, 'commit', '-q', '-m', f'Work on {name}')
    git(folder, 'push', '-q', 'origin', name)
    return folder


def land(folder: Path, name: str = NAME, to: str = 'main') -> None:
    git(folder, 'fetch', '-q', 'origin')
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    git(folder, 'merge', '-q', '--no-ff', '-m', f'Land {name}', name)
    # A builder's folder refuses a push to main: it is a reviewer or `make land` that lands.
    git(folder, 'push', '-q', '--no-verify', 'origin', f'HEAD:refs/heads/{to}')
    git(folder, 'checkout', '-q', name)


def look(spaces: Workspaces, repo: Path) -> list[Row]:
    spaces.refresh('thing', str(repo))
    return spaces.branches('thing', 'main')


def remove(
    spaces: Workspaces, repo: Path, *names: str, told: list[Row] | None = None, busy: tuple[str, ...] = ()
) -> list[str]:
    its = {'id': 'thing', 'repo': str(repo), 'branch': 'main', 'finished': list(names or (NAME,))}
    return spaces.remove(its, look(spaces, repo) if told is None else told, busy)


def there(repo: Path) -> list[str]:
    return git(repo, 'branch', '--format=%(refname:short)').split()


def here(spaces: Workspaces) -> list[str]:
    return git(spaces.clone('thing'), 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split()


def test_a_finished_branch_goes_everywhere_and_can_be_made_again(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    commit = git(folder, 'rev-parse', 'HEAD')
    land(folder)
    assert remove(spaces, repo) == [
        f'removed the finished branch {NAME} here; its last commit is {commit}',
        f'removed from the server: {NAME}',
    ]
    assert not folder.exists() and NAME not in here(spaces) + there(repo)
    assert spaces.branches('thing', 'main') == [] and look(spaces, repo) == []
    git(spaces.clone('thing'), 'push', '-q', 'origin', f'{commit}:refs/heads/{NAME}')  # as Settings says
    assert git(repo, 'rev-parse', NAME) == commit


def test_a_commit_that_is_not_on_main_keeps_it_whatever_the_hub_says(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    assert remove(spaces, repo) == []
    land(folder, to='next')  # its work is on the other branch of a project with two
    assert remove(spaces, repo) == []
    assert folder.exists() and NAME in there(repo)


def test_work_that_landed_as_another_commit_keeps_its_branch(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    git(folder, 'merge', '-q', '--squash', NAME)
    git(folder, 'commit', '-q', '-m', 'Squashed')
    git(folder, 'push', '-q', 'origin', 'HEAD:main')
    git(folder, 'checkout', '-q', NAME)
    (one,) = look(spaces, repo)
    assert one['landed'] and one['ahead'] == 1
    assert remove(spaces, repo) == [] and NAME in there(repo)


@pytest.mark.parametrize('detached', [False, True])
def test_a_folder_with_changes_that_are_not_committed_is_not_touched(
    spaces: Workspaces, repo: Path, detached: bool
) -> None:
    folder = work(spaces, repo)
    land(folder)
    if detached:  # as a landing leaves it
        git(folder, 'checkout', '-q', '--detach', 'origin/main')
    told = look(spaces, repo)
    (folder / 'new').write_text('not committed')
    assert remove(spaces, repo, told=told) == []
    assert spaces.tidy('thing', [NAME]) == []
    assert (folder / 'new').read_text() == 'not committed'
    assert NAME in there(repo) and NAME in here(spaces)
    assert 'not committed' in spaces.kept[str(folder)]
    (folder / 'new').unlink()
    assert remove(spaces, repo) and not folder.exists()


def test_a_folder_somebody_works_in_stays(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    (folder / 'src').mkdir()
    land(folder)
    assert remove(spaces, repo, busy=(str(folder),)) == []
    assert remove(spaces, repo, busy=(str(folder / 'src'),)) == []
    assert spaces.tidy('thing', [NAME], (str(folder / 'src'),)) == []
    assert folder.exists() and NAME in there(repo)


def test_a_folder_that_was_just_handed_out_stays(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = work(spaces, repo)
    land(folder)
    monkeypatch.setattr(workspace, 'GIVEN', 300.0)
    spaces._given.clear()  # it was made long ago; now a session that wakes gets it again
    assert spaces.for_branch('thing', str(repo), 'main', NAME) == folder
    assert remove(spaces, repo) == [] and spaces.tidy('thing', [NAME]) == []
    assert folder.exists() and NAME in there(repo)


def test_a_commit_made_after_the_hub_was_told_keeps_it(
    spaces: Workspaces, repo: Path, tmp_path: Path
) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = look(spaces, repo)
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'More')
    assert remove(spaces, repo, told=told) == [] and folder.exists()
    git(folder, 'reset', '-q', '--hard', 'HEAD~1')
    git(spaces.clone('thing'), 'reflog', 'expire', '--expire=now', '--all')
    other = tmp_path / 'other'  # and one that somebody else pushed
    git(tmp_path, 'clone', '-q', '-b', NAME, str(repo), str(other))
    git(other, 'commit', '-q', '--allow-empty', '-m', 'More')
    git(other, 'push', '-q', 'origin', NAME)
    assert remove(spaces, repo, told=told) == [] and folder.exists()
    # Also when it comes between the last look and the removal: the server compares.
    (said,) = spaces._take_off('thing', str(repo), {NAME: told[0]['commit']})
    assert said.startswith(f'the server kept {NAME}: ')
    assert git(repo, 'rev-parse', NAME) == git(other, 'rev-parse', 'HEAD')


def test_a_branch_that_moved_waits_until_the_hub_knows_its_last_commit(
    spaces: Workspaces, repo: Path
) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = look(spaces, repo)
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'More')
    git(folder, 'push', '-q', 'origin', NAME)
    land(folder)  # that is on main too, but the list would name the commit before it
    look(spaces, repo)
    assert remove(spaces, repo, told=told) == [] and folder.exists()
    assert remove(spaces, repo) and not folder.exists()


def test_work_taken_back_from_main_meanwhile_keeps_its_branch(spaces: Workspaces, repo: Path) -> None:
    before = git(repo, 'rev-parse', 'main')
    folder = work(spaces, repo)
    land(folder)
    told = look(spaces, repo)
    git(repo, 'update-ref', 'refs/heads/main', before)
    assert remove(spaces, repo, told=told) == []
    assert NAME in there(repo) and folder.exists()


def test_a_commit_that_was_amended_away_keeps_it(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    git(folder, 'commit', '-q', '--amend', '-m', 'Other words')
    git(folder, 'push', '-q', '--force', 'origin', NAME)
    land(folder)
    assert remove(spaces, repo) == [] and folder.exists()
    git(folder, 'checkout', '-q', '--detach')
    git(spaces.clone('thing'), 'worktree', 'remove', str(folder))
    assert remove(spaces, repo) == [] and NAME in there(repo)  # also without its folder


def test_a_folder_that_stands_on_no_branch_goes_and_on_another_one_stays(
    spaces: Workspaces, repo: Path
) -> None:
    folder = work(spaces, repo)
    land(folder)
    git(folder, 'checkout', '-q', '-b', 'mine')
    assert remove(spaces, repo) == [] and folder.exists()
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    remove(spaces, repo)
    assert not folder.exists() and there(repo) == ['main']


def test_a_folder_elsewhere_is_somebodys_own(spaces: Workspaces, repo: Path, tmp_path: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = look(spaces, repo)
    git(spaces.clone('thing'), 'worktree', 'move', str(folder), str(tmp_path / 'mine'))
    assert remove(spaces, repo, told=told) == []
    assert (tmp_path / 'mine').exists() and NAME in there(repo)


def test_a_folder_that_is_locked_or_holds_a_worktree_stays(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    main, told = spaces.clone('thing'), look(spaces, repo)
    git(main, 'worktree', 'lock', str(folder))
    assert remove(spaces, repo, told=told) == [] and 'locked' in spaces.kept[str(folder)]
    git(main, 'worktree', 'unlock', str(folder))
    (main / '.git' / 'info' / 'exclude').write_text('.wt\n')
    git(folder, 'worktree', 'add', '-q', '-b', 'helper', '.wt/h')
    assert remove(spaces, repo, told=told) == [] and 'a git worktree' in spaces.kept[str(folder)]
    assert folder.exists() and NAME in there(repo)


def test_a_folder_that_somebody_deleted_holds_nothing_up(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    folder.rename(folder.with_name('moved-by-hand'))
    remove(spaces, repo, told=look(spaces, repo))
    assert there(repo) == ['main'] and here(spaces) == ['main']


def test_many_go_in_rounds_and_what_stays_takes_no_place(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace, 'AT_ONCE', 1)
    names = [NAME, 'story/T-2', 'story/T-3']
    for name in names:
        land(work(spaces, repo, name), name)
    (spaces._own_folder('thing', NAME) / 'new').write_text('not committed')
    remove(spaces, repo, *names)
    assert there(repo) == ['main', NAME, 'story/T-3']
    remove(spaces, repo, *names)
    assert there(repo) == ['main', NAME]


def test_what_the_server_keeps_is_tried_again_later(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = work(spaces, repo)
    land(folder)
    real = spaces._git

    def slow(where: Path, *words: str, **more: Any) -> str:
        if words[0] == 'push':
            raise subprocess.TimeoutExpired('git', 60)
        return real(where, *words, **more)

    monkeypatch.setattr(spaces, '_git', slow)
    assert remove(spaces, repo)[-1] == f'the server kept {NAME}: The server of the repository did not answer.'
    monkeypatch.setattr(spaces, '_git', real)
    assert remove(spaces, repo) == [] and NAME in there(repo)
    monkeypatch.setattr(workspace, 'TRY_AGAIN', 0.0)
    assert remove(spaces, repo) == [f'removed from the server: {NAME}']


def test_a_file_that_cannot_be_deleted_does_not_block_the_next_session(
    spaces: Workspaces, repo: Path
) -> None:
    folder = work(spaces, repo)
    land(folder)
    real, left = spaces.throw_away, []
    spaces.throw_away = left.append  # type: ignore[method-assign]
    remove(spaces, repo)
    assert left and left[0].exists() and not folder.exists()
    again = spaces.for_branch('thing', str(repo), 'main', NAME)
    assert again == folder and git(again, 'branch', '--show-current') == NAME
    real(left[0])
    assert not left[0].exists()


# The list of what was removed.


def removed(store: Store) -> list[tuple[str, str, str | None]]:
    return [(one['name'], one['commit'], one['ticket']) for one in finished.removed(store, OWNER, 'thing')]


def test_the_list_keeps_the_last_commit_once(over: Store) -> None:
    says(over, seen(commit='c0', at=0), machine='mac')
    says(over, seen(behind=3))
    assert removed(over) == []  # it is still there
    says(over)
    says(over, machine='mac')  # it had an older commit of it
    assert removed(over) == [(NAME, 'c1', 'T-1')]
    says(over, seen(commit='c5', at=5))  # a later session on the ticket
    says(over)
    assert sorted(removed(over)) == [(NAME, 'c1', 'T-1'), (NAME, 'c5', 'T-1')]


def test_the_list_holds_only_what_is_all_on_main_and_never_main_itself(over: Store) -> None:
    says(over, seen('try/one', ahead=1), seen('try/two', ahead=1, landed=True), seen('main'))
    over.run('DELETE FROM removed_branches')
    says(over)
    assert removed(over) == []


def test_a_branch_that_was_brought_back_is_left_alone(over: Store) -> None:
    says(over)
    says(over, seen())
    assert free(over) == [] and removed(over) == []
    says(over, seen())
    assert free(over) == []  # and it stays so
    says(over, seen(commit='c2', at=2))  # it is worked on again, and that landed
    assert free(over) == [NAME] and removed(over) == [(NAME, 'c1', 'T-1')]


def test_a_branch_that_was_brought_back_and_is_gone_again_is_in_the_list(over: Store) -> None:
    for _ in range(2):  # each time somebody brings it back, and then deletes it by hand
        says(over)
        assert removed(over) == [(NAME, 'c1', 'T-1')]
        says(over, seen())
        assert removed(over) == [] and free(over) == []
    says(over, seen(), machine='mac')
    says(over)
    assert removed(over) == []  # the mac still has it
    says(over, machine='mac')
    assert removed(over) == [(NAME, 'c1', 'T-1')]


def test_who_may_not_see_the_project_does_not_see_the_list(people: People) -> None:
    for id in ('thing', 'other'):
        projects.create(people.store, OWNER, id, id.title())
    guest = people.invite('bob', other='guest')
    assert guest.get('/api/projects/thing/branches/removed').status_code in (403, 404)
    assert guest.get('/api/projects/other/branches/removed').json() == []


# The whole way: a hub that listens, and a runner.


@pytest.fixture
def landed_one(
    go: Callable[..., Floor], repo: Path, monkeypatch: pytest.MonkeyPatch, asked_before: None
) -> tuple[Floor, Path]:
    """T-1 is done and its work is on main. Its session is over, and the hub was not told
    of the landing yet."""
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(sessions.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    until(lambda: all(one.gone for one in list(it.runner.running.values())))
    folder = work(it.runner.spaces, repo)
    land(folder)
    it.store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='done', session=None)
    return it, folder


def again(it: Floor) -> None:
    it.runner._fetched.clear()  # three minutes later
    it.runner.report()


def test_a_removed_branch_stands_in_the_list_and_its_ticket_stays_proven(
    landed_one: tuple[Floor, Path], repo: Path
) -> None:
    it, folder = landed_one
    commit = git(folder, 'rev-parse', 'HEAD')
    again(it)
    again(it)
    again(it)
    assert not folder.exists() and NAME not in there(repo)
    assert removed(it.store) == [(NAME, commit, 'T-1')]
    assert landed.differences(it.store, 'thing', tickets.get(it.store, 'thing', 'T-1')) == []
    git(repo, 'branch', NAME, removed(it.store)[0][1])  # from what the list says
    assert git(repo, 'log', '-1', '--format=%s', NAME) == f'Work on {NAME}'
    again(it)
    again(it)
    assert NAME in there(repo)


def test_nothing_goes_when_the_hub_did_not_take_the_report(
    landed_one: tuple[Floor, Path], repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    it, folder = landed_one
    it.runner._projects = hub_runner._repos(it.store)
    it.runner._projects[0]['finished'] = [NAME]

    def away(*_: object, **__: object) -> None:
        raise Refused('The hub is away.')

    monkeypatch.setattr(it.runner, 'post', away)
    with pytest.raises(Refused):
        again(it)
    assert folder.exists() and NAME in there(repo)


def test_a_session_at_work_in_the_folder_keeps_it(
    landed_one: tuple[Floor, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    it, folder = landed_one
    its = {**hub_runner._repos(it.store)[0], 'finished': [NAME]}
    told = {'thing': look(it.runner.spaces, Path(its['repo']))}
    monkeypatch.setattr(it.runner, '_projects', [its])

    def tidied(others: list[Row]) -> bool:
        it.runner._to_tidy = {'thing'}
        it.runner._tidy(told, others)
        return not folder.exists()

    assert not tidied([{'folder': str(folder)}])  # opened by hand
    ours = SimpleNamespace(order=SimpleNamespace(folder=folder), gone=False)
    it.runner.running['x'] = ours  # type: ignore[assignment]
    assert not tidied([])
    ours.gone = True
    assert tidied([])
    it.runner.running.pop('x')


def test_nothing_goes_when_the_machine_cannot_tell_who_is_there(
    landed_one: tuple[Floor, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    it, folder = landed_one
    monkeypatch.setattr(it.runner, '_others', lambda: None)
    again(it)
    again(it)
    assert folder.exists()
