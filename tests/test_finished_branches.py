"""A branch whose work is on the main branch goes, everywhere, and nothing is lost with it."""

import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import Floor, git, until
from test_gates import BOX, session_on

from kairos import floor, hub, landed, tickets
from kairos.errors import Refused
from kairos.runner import workspace
from kairos.runner.workspace import Workspaces
from kairos.store import Row, Store
from kairos.who import OWNER

NAME = 'story/T-1'


@pytest.fixture
def spaces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspaces:
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)  # its folder was handed out long ago
    return Workspaces(tmp_path / 'work')


def work(spaces: Workspaces, repo: Path, name: str = NAME, push: bool = True) -> Path:
    """A branch with one commit of its own, in a folder of its own."""
    folder = spaces.for_branch('thing', str(repo), 'main', name)
    (folder / name.replace('/', '-')).write_text('work')
    git(folder, 'add', '.')
    git(folder, 'commit', '-q', '-m', f'Work on {name}')
    if push:
        git(folder, 'push', '-q', 'origin', name)
    return folder


def land(folder: Path, name: str = NAME) -> None:
    git(folder, 'fetch', '-q', 'origin')
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    git(folder, 'merge', '-q', '--no-ff', '-m', f'Land {name}', name)
    git(folder, 'push', '-q', 'origin', 'HEAD:main')
    git(folder, 'checkout', '-q', name)


def tidy(
    spaces: Workspaces, free: list[str], closed: list[str] | None = None, busy: set[str] | None = None
) -> list[str]:
    return spaces.tidy('thing', 'main', spaces.branches('thing', 'main'), closed or [], free, busy or set())


def there(repo: Path) -> list[str]:
    return git(repo, 'branch', '--format=%(refname:short)').split()


def here(spaces: Workspaces) -> list[str]:
    return git(spaces.clone('thing'), 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split()


def test_what_landed_goes_from_the_machine_and_from_the_server(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    commit = git(folder, 'rev-parse', 'HEAD')
    land(folder)
    said = tidy(spaces, [NAME])
    assert said == [f'removed {NAME} here', f'removed from the server: {NAME}']
    assert not folder.exists()
    assert NAME not in here(spaces) + there(repo)
    assert git(repo, 'branch', '--contains', commit, '--format=%(refname:short)') == 'main'
    assert spaces.branches('thing', 'main') == []
    assert tidy(spaces, [NAME]) == []


def test_what_is_not_on_main_stays(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    assert tidy(spaces, [NAME]) == []
    assert folder.exists() and NAME in there(repo)


def test_a_branch_somebody_has_stays(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    assert tidy(spaces, []) == []
    assert tidy(spaces, [NAME], busy={str(folder)}) == []
    assert folder.exists() and NAME in there(repo)


def test_a_folder_that_was_just_handed_out_stays(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = work(spaces, repo)
    land(folder)
    monkeypatch.setattr(workspace, 'GIVEN', 300.0)
    spaces._given.clear()  # it was made long ago; now a session that wakes gets it again
    assert spaces.for_branch('thing', str(repo), 'main', NAME) == folder
    assert tidy(spaces, [NAME]) == []
    assert folder.exists() and NAME in there(repo)


def test_changes_that_are_not_committed_keep_it(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = spaces.branches('thing', 'main')
    (folder / 'new').write_text('not committed')
    assert spaces.tidy('thing', 'main', told, [], [NAME], set()) == []
    assert (folder / 'new').exists() and NAME in there(repo)


def test_a_commit_made_after_the_hub_was_told_keeps_it(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = spaces.branches('thing', 'main')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'More')
    assert spaces.tidy('thing', 'main', told, [], [NAME], set()) == []
    assert folder.exists() and NAME in there(repo)


def test_what_somebody_else_pushed_meanwhile_is_not_removed(
    spaces: Workspaces, repo: Path, tmp_path: Path
) -> None:
    folder = work(spaces, repo)
    land(folder)
    other = tmp_path / 'other'
    git(tmp_path, 'clone', '-q', '-b', NAME, str(repo), str(other))
    git(other, 'commit', '-q', '--allow-empty', '-m', 'More')
    git(other, 'push', '-q', 'origin', NAME)
    told = spaces.branches('thing', 'main')  # this machine did not see it yet
    assert spaces.tidy('thing', 'main', told, [], [NAME], set()) == []
    (one,) = told
    assert spaces._take_off(spaces.clone('thing'), [one])[0].startswith('not removed from the server: 1.')
    assert git(repo, 'rev-parse', NAME) == git(other, 'rev-parse', 'HEAD')


def test_one_that_cannot_go_holds_up_no_other(spaces: Workspaces, repo: Path, tmp_path: Path) -> None:
    for name in (NAME, 'story/T-2'):
        land(work(spaces, repo, name), name)
    git(spaces.clone('thing'), 'worktree', 'lock', str(tmp_path / 'work' / 'thing' / 'work' / 'story--T-1'))
    said = tidy(spaces, [NAME, 'story/T-2'])
    assert any(line.startswith(f'{NAME} stays here:') for line in said)
    assert (tmp_path / 'work/thing/work/story--T-1').exists()
    assert tidy(spaces, [NAME]) == []  # not again at every round
    assert there(repo) == ['main', NAME] and here(spaces)[-1] == NAME


def test_many_go_in_rounds(spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace, 'AT_ONCE', 2)
    names = ['story/T-1', 'story/T-2', 'story/T-3']
    for name in names:
        land(work(spaces, repo, name), name)
    tidy(spaces, names)
    assert len(there(repo)) == len(here(spaces)) == 2  # main, and the one that is left
    tidy(spaces, names)
    assert there(repo) == ['main']


def test_work_that_landed_as_another_commit_keeps_its_branch(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'Another in between')
    git(folder, 'merge', '-q', '--squash', NAME)
    git(folder, 'commit', '-q', '-m', 'Squashed')
    git(folder, 'push', '-q', 'origin', 'HEAD:main')
    git(folder, 'checkout', '-q', NAME)
    (one,) = spaces.branches('thing', 'main')
    assert one['landed'] and one['ahead'] == 1
    assert tidy(spaces, [NAME]) == []
    assert NAME in there(repo)


def test_of_a_dropped_ticket_only_the_folder_goes(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo, push=False)
    assert tidy(spaces, [NAME], [NAME]) == []  # not on the server yet
    git(folder, 'push', '-q', 'origin', NAME)
    assert tidy(spaces, [NAME], [NAME]) == [f'removed the folder of {NAME} here']
    assert not folder.exists()
    assert NAME in there(repo) and NAME in here(spaces)


def test_the_hub_names_no_branch_that_somebody_has(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        tickets.add(store, OWNER, project, key, key=key, state='ready')
    session_on(store, 'T-1')
    tickets.edit(store, OWNER, project, 'T-1', branch=NAME)
    tickets.edit(store, OWNER, project, 'T-2', branch=NAME)  # the same branch: somebody has it
    tickets.edit(store, OWNER, project, 'T-3', branch='main')
    (told,) = hub._repos(store)
    assert (told['free'], told['closed']) == ([], [])


def test_a_finished_branch_is_kept_in_the_list_and_proves_its_ticket(
    go: Callable[..., Floor], repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)
    it = go()
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(floor.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    folder = work(it.runner.spaces, repo)
    commit = git(folder, 'rev-parse', 'HEAD')
    land(folder)

    def listed(finished: bool = True) -> list[Row]:
        it.runner.report()
        return floor.branches(it.store, OWNER, 'thing', finished)

    (one,) = until(lambda: (found := listed()) and found[0]['gone'] and found)
    assert (one['name'], one['ticket'], one['commit'], one['places']) == (NAME, 'T-1', commit, [])
    assert listed(finished=False) == []
    assert NAME not in there(repo)
    assert landed.differences(it.store, 'thing', tickets.get(it.store, 'thing', 'T-1')) == []


def test_a_hub_from_before_this_is_reported_to_as_always(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    before = hub._repos
    monkeypatch.setattr(
        hub, '_repos', lambda store: [{k: v for k, v in one.items() if k != 'free'} for one in before(store)]
    )
    it.runner.report()
    assert [one['id'] for one in it.runner._projects] == ['thing']
    assert 'free' not in it.runner._projects[0]


def test_newer_work_on_the_server_keeps_a_branch_that_is_on_main_here(
    spaces: Workspaces, repo: Path, tmp_path: Path
) -> None:
    folder = work(spaces, repo)
    land(folder)
    other = tmp_path / 'other'
    git(tmp_path, 'clone', '-q', '-b', NAME, str(repo), str(other))
    git(other, 'commit', '-q', '--allow-empty', '-m', 'More')
    git(other, 'push', '-q', 'origin', NAME)
    spaces.refresh('thing', str(repo))
    (one,) = spaces.branches('thing', 'main')
    assert (one['ahead'], one['there']['ahead']) == (0, 1)
    assert tidy(spaces, [NAME]) == []
    assert git(repo, 'rev-parse', NAME) == git(other, 'rev-parse', 'HEAD') and folder.exists()


def test_work_taken_back_from_main_meanwhile_keeps_its_branch(spaces: Workspaces, repo: Path) -> None:
    before = git(repo, 'rev-parse', 'main')
    folder = work(spaces, repo)
    land(folder)
    told = spaces.branches('thing', 'main')
    git(repo, 'update-ref', 'refs/heads/main', before)
    assert spaces.tidy('thing', 'main', told, [], [NAME], set()) == []
    assert NAME in there(repo) and folder.exists()


def test_a_folder_that_stands_on_no_branch_is_guarded_too(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = work(spaces, repo)
    land(folder)
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    assert tidy(spaces, [NAME], busy={str(folder / 'src')}) == []
    (folder / 'new').write_text('not committed')
    assert tidy(spaces, [NAME]) == []
    git(folder, 'add', '.')
    git(folder, 'commit', '-q', '-m', 'On no branch')
    assert tidy(spaces, [NAME]) == []
    git(folder, 'checkout', '-q', '-b', 'mine')
    assert tidy(spaces, [NAME]) == []
    git(folder, 'checkout', '-q', '-b', 'just-begun', 'origin/main')
    assert tidy(spaces, [NAME]) == []
    assert folder.exists() and NAME in there(repo)
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    tidy(spaces, [NAME])
    assert not folder.exists() and there(repo) == ['main']


def test_a_session_gets_its_branch_back_after_a_landing(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    assert git(spaces.for_branch('thing', str(repo), 'main', NAME), 'branch', '--show-current') == NAME
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    (folder / 'new').write_text('not committed')
    assert git(spaces.for_branch('thing', str(repo), 'main', NAME), 'branch', '--show-current') == ''
    (folder / 'new').unlink()
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'On no branch')
    own = git(folder, 'rev-parse', 'HEAD')
    assert git(spaces.for_branch('thing', str(repo), 'main', NAME), 'rev-parse', 'HEAD') == own


def test_a_file_that_cannot_be_deleted_does_not_block_the_ticket(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    (folder / '.gitignore').write_text('out\n')
    git(folder, 'add', '.gitignore')
    git(folder, 'commit', '-q', '-m', 'Ignore')
    (folder / 'out').mkdir()
    (folder / 'out' / 'file').write_text('of another user')
    land(folder)
    git(folder, 'push', '-q', 'origin', NAME)
    (folder / 'out').chmod(0o500)
    tidy(spaces, [NAME])
    assert there(repo) == ['main']
    again = spaces.for_branch('thing', str(repo), 'main', NAME)
    assert again == folder and git(again, 'branch', '--show-current') == NAME
    for left in (spaces.root / 'thing' / 'once').glob('*/out'):
        left.chmod(0o700)


def test_what_the_hub_heard_as_not_committed_stays(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    (folder / 'new').write_text('for a moment')
    told = spaces.branches('thing', 'main')
    (folder / 'new').unlink()
    assert spaces.tidy('thing', 'main', told, [], [NAME], set()) == []  # the hub would not keep the proof
    assert folder.exists() and NAME in there(repo)


def test_a_folder_elsewhere_is_somebodys_own(spaces: Workspaces, repo: Path, tmp_path: Path) -> None:
    land(work(spaces, repo))
    main = spaces.clone('thing')
    git(main, 'worktree', 'move', str(tmp_path / 'work/thing/work/story--T-1'), str(tmp_path / 'mine'))
    assert tidy(spaces, [NAME]) == []
    assert (tmp_path / 'mine').exists() and NAME in there(repo)


def test_a_server_that_does_not_answer_is_asked_later(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    land(work(spaces, repo))
    real = spaces._git

    def slow(folder: Path, *words: str, wait: float = 300) -> str:
        if words[0] == 'push':
            assert '--no-verify' in words
            raise subprocess.TimeoutExpired('git', wait)
        return real(folder, *words, wait=wait)

    monkeypatch.setattr(spaces, '_git', slow)
    assert tidy(spaces, [NAME])[-1].startswith('not removed from the server: 1. The server')
    assert tidy(spaces, [NAME]) == []
    monkeypatch.setattr(workspace, 'AGAIN', 0.0)
    monkeypatch.setattr(spaces, '_git', real)
    assert tidy(spaces, [NAME]) == [f'removed {NAME} here', f'removed from the server: {NAME}']


def test_a_branch_somebody_named_is_theirs(store: Store, project: str) -> None:
    for key, branch in (('T-1', 'develop'), ('T-2', 'story/T-2')):
        tickets.add(store, OWNER, project, key, key=key, state='ready')
        tickets.edit(store, OWNER, project, key, branch=branch)
    (told,) = hub._repos(store)
    assert told['free'] == ['story/T-2']


@pytest.fixture
def finished(go: Callable[..., Floor], repo: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Floor, Path]:
    """A ticket that nobody has, whose work landed."""
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)
    it = go()
    monkeypatch.setattr(it.runner, '_tidy', lambda *_: None)  # until the test says so
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    it.reaches(floor.start(it.store, OWNER, 'thing', 'T-1')['id'], 'ended')
    until(lambda: all(one.gone for one in list(it.runner.running.values())))
    folder = work(it.runner.spaces, repo)
    land(folder)
    it.runner.report()
    monkeypatch.undo()
    monkeypatch.setattr(workspace, 'GIVEN', 0.0)
    return it, folder


def test_a_session_opened_by_hand_keeps_its_folder(
    finished: tuple[Floor, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    it, folder = finished
    told = {'thing': it.runner.spaces.branches('thing', 'main')}
    it.runner._tidy(told, [{'folder': str(folder)}])
    assert folder.exists()
    monkeypatch.setattr(it.runner, '_others', lambda: None)  # it does not know who is there
    it.runner.report()
    assert folder.exists()


def test_a_session_at_work_keeps_its_folder(finished: tuple[Floor, Path]) -> None:
    it, folder = finished
    order = SimpleNamespace(folder=folder)
    it.runner.running['x'] = SimpleNamespace(order=order, gone=False)  # type: ignore[assignment]
    it.runner._tidy({'thing': it.runner.spaces.branches('thing', 'main')}, [])
    it.runner.running.pop('x')
    assert folder.exists()


def test_nothing_goes_before_the_hub_heard_of_it(
    finished: tuple[Floor, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    it, folder = finished

    def away(*_: object, **__: object) -> None:
        raise Refused('The hub is away.')

    with monkeypatch.context() as now:
        now.setattr(it.runner, 'post', away)
        with pytest.raises(Refused):
            it.runner.report()
        assert folder.exists()


ROW = {'name': NAME, 'commit': 'a' * 40, 'at': 1, 'ahead': 0, 'landed': True, 'remote': True, 'dirty': False}


def says(store: Store, machine: str, *rows: Row) -> None:
    floor.report(store, machine, {**BOX, 'branches': {'thing': [{'folder': '', **one} for one in rows]}})


def test_it_is_open_as_long_as_one_machine_has_it(store: Store, project: str) -> None:
    for machine in ('one', 'two'):
        says(store, machine, ROW)
    says(store, 'one')
    (line,) = floor.branches(store, OWNER, 'thing', finished=True)
    assert not line['gone'] and [one['machine'] for one in line['places']] == ['two']
    says(store, 'two')
    assert floor.branches(store, OWNER, 'thing', finished=True)[0]['gone']


def test_a_later_session_without_work_does_not_take_the_place_in_the_archive(
    store: Store, project: str
) -> None:
    says(store, 'one', ROW)
    says(store, 'one')
    empty = {**ROW, 'commit': 'b' * 40, 'at': 2}
    says(store, 'one', empty)
    says(store, 'one', {**empty, 'dirty': True})
    says(store, 'one')
    assert floor.branches(store, OWNER, 'thing', finished=True)[0]['commit'] == 'a' * 40
    says(store, 'one', {**empty, 'ahead': 1, 'landed': False})
    says(store, 'one', empty)
    says(store, 'one')
    assert floor.branches(store, OWNER, 'thing', finished=True)[0]['commit'] == 'b' * 40


def test_folders_that_may_not_go_hold_up_no_other(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace, 'AT_ONCE', 1)
    names = [NAME, 'story/T-2', 'story/T-3', 'story/T-4']
    folders = [work(spaces, repo, name) for name in names]
    for folder, name in zip(folders, names, strict=True):
        land(folder, name)
    for folder in folders[:3]:
        git(folder, 'checkout', '-q', '--detach', 'origin/main')
    (folders[0] / 'new').write_text('not committed')
    git(folders[1], 'commit', '-q', '--allow-empty', '-m', 'On no branch')
    git(folders[2], 'checkout', '-q', '-b', 'mine')
    tidy(spaces, names)
    assert there(repo) == ['main', *names[:3]]
    real, asked = spaces._git, []
    monkeypatch.setattr(spaces, '_git', lambda *a, **k: asked.append(a[1]) or real(*a, **k))
    assert tidy(spaces, names) == []
    assert 'fetch' not in asked  # nothing can go, so the server is not asked


def test_a_server_that_is_away_is_left_alone_for_a_while(
    spaces: Workspaces, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = work(spaces, repo)
    land(folder)
    repo.rename(repo.with_name('away.git'))
    assert 'does not answer' in tidy(spaces, [NAME])[0]
    assert tidy(spaces, [NAME]) == [] and folder.exists()
    repo.with_name('away.git').rename(repo)
    assert tidy(spaces, [NAME]) == []
    monkeypatch.setattr(workspace, 'UNHEARD', 0.0)
    tidy(spaces, [NAME])
    assert there(repo) == ['main']


def test_a_branch_that_stands_in_another_folder_still_starts(
    spaces: Workspaces, repo: Path, tmp_path: Path
) -> None:
    folder = work(spaces, repo)
    git(folder, 'checkout', '-q', '--detach', 'origin/main')
    git(spaces.clone('thing'), 'worktree', 'add', '-q', str(tmp_path / 'mine'), NAME)
    assert spaces.for_branch('thing', str(repo), 'main', NAME) == folder


def test_a_worktree_inside_a_folder_keeps_it(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    (folder / '.gitignore').write_text('.wt\n')
    git(folder, 'add', '.gitignore')
    git(folder, 'commit', '-q', '-m', 'Ignore')
    git(folder, 'push', '-q', 'origin', NAME)
    land(folder)
    git(folder, 'worktree', 'add', '-q', '-b', 'helper', '.wt/h')
    (folder / '.wt' / 'h' / 'new').write_text('not committed')
    assert tidy(spaces, [NAME]) == [f'{NAME} stays here: another worktree stands in its folder.']
    assert (folder / '.wt' / 'h' / 'new').exists() and NAME in there(repo)
