"""A branch whose work is on the main branch goes, everywhere, and nothing is lost with it."""

from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git, until
from test_gates import session_on

from kairos import floor, hub, landed, tickets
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
    return spaces.tidy('thing', spaces.branches('thing', 'main'), closed or [], free, busy or set())


def there(repo: Path) -> list[str]:
    return git(repo, 'branch', '--format=%(refname:short)').split()


def here(spaces: Workspaces) -> list[str]:
    return git(spaces.clone('thing'), 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split()


def test_what_landed_goes_from_the_machine_and_from_the_server(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    commit = git(folder, 'rev-parse', 'HEAD')
    land(folder)
    said = tidy(spaces, [NAME])
    assert said == [f'{NAME}: removed the folder and the branch here', f'removed from the server: {NAME}']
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
    assert spaces.for_branch('thing', str(repo), 'main', NAME) == folder
    assert tidy(spaces, [NAME]) == []
    assert folder.exists() and NAME in there(repo)


def test_changes_that_are_not_committed_keep_it(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = spaces.branches('thing', 'main')
    (folder / 'new').write_text('not committed')
    assert spaces.tidy('thing', told, [], [NAME], set()) == []
    assert (folder / 'new').exists() and NAME in there(repo)


def test_a_commit_made_after_the_hub_was_told_keeps_it(spaces: Workspaces, repo: Path) -> None:
    folder = work(spaces, repo)
    land(folder)
    told = spaces.branches('thing', 'main')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'More')
    assert spaces.tidy('thing', told, [], [NAME], set()) == []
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
    said = tidy(spaces, [NAME])  # this machine did not see it yet
    assert said[-1].startswith('not removed from the server: 1.')
    assert git(repo, 'rev-parse', NAME) == git(other, 'rev-parse', 'HEAD')
    assert tidy(spaces, [NAME]) == []  # it does not ask again at every round


def test_one_that_cannot_go_holds_up_no_other(spaces: Workspaces, repo: Path, tmp_path: Path) -> None:
    for name in (NAME, 'story/T-2'):
        land(work(spaces, repo, name), name)
    git(spaces.clone('thing'), 'worktree', 'lock', str(tmp_path / 'work' / 'thing' / 'work' / 'story--T-1'))
    said = tidy(spaces, [NAME, 'story/T-2'])
    assert any(line.startswith(f'{NAME} stays here:') for line in said)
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
    assert tidy(spaces, [NAME], [NAME]) == [f'{NAME}: removed the folder here']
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
