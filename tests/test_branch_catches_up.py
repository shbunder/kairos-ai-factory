"""The folder of a branch when a session starts in it: it has what the server has of that branch, or the start
is refused. Nothing in the folder is thrown away for that."""

from pathlib import Path

import pytest
from conftest import git

from kairos.errors import Refused
from kairos.runner.workspace import Workspaces

BRANCH = 'story/T-1'


def folder_of(spaces: Workspaces, repo: Path) -> Path:
    return spaces.for_branch('thing', str(repo), 'main', BRANCH)


def commit(folder: Path, name: str, text: str, push: bool = True) -> str:
    (folder / name).write_text(text)
    git(folder, 'add', '-f', name)
    git(folder, 'commit', '-qm', text)
    if push:
        git(folder, 'push', '-q', 'origin', f'HEAD:{BRANCH}')
    return git(folder, 'rev-parse', 'HEAD')


@pytest.fixture
def two(tmp_path: Path, repo: Path) -> tuple[Workspaces, Path, Path]:
    """Two machines with the branch at the same commit: the first one, its folder, and that of the other."""
    here, other = Workspaces(tmp_path / 'A'), Workspaces(tmp_path / 'B')
    mine = folder_of(here, repo)
    commit(mine, 'work', 'one')
    return here, mine, folder_of(other, repo)


def test_a_folder_behind_the_server_is_moved_forward(two: tuple[Workspaces, Path, Path], repo: Path) -> None:
    here, mine, theirs = two
    newest = commit(theirs, 'work', 'two')
    assert folder_of(here, repo) == mine
    assert git(mine, 'rev-parse', 'HEAD') == newest and (mine / 'work').read_text() == 'two'
    assert git(mine, 'branch', '--show-current') == BRANCH


def test_a_branch_whose_folder_is_gone_is_made_again_at_the_servers_commit(
    two: tuple[Workspaces, Path, Path], repo: Path
) -> None:
    here, mine, theirs = two
    git(here.clone('thing'), 'worktree', 'remove', str(mine))
    newest = commit(theirs, 'work', 'two')
    assert git(folder_of(here, repo), 'rev-parse', 'HEAD') == newest


def test_a_changed_file_the_newer_commits_leave_alone_stays_as_it_is(
    two: tuple[Workspaces, Path, Path], repo: Path
) -> None:
    here, mine, theirs = two
    (mine / 'README.md').write_text('half done')
    newest = commit(theirs, 'work', 'two')
    folder_of(here, repo)
    assert git(mine, 'rev-parse', 'HEAD') == newest and (mine / 'README.md').read_text() == 'half done'


@pytest.mark.parametrize('ignored', [False, True])
def test_a_file_the_newer_commits_would_write_over_refuses_the_start(
    two: tuple[Workspaces, Path, Path], repo: Path, ignored: bool
) -> None:
    here, mine, theirs = two
    if ignored:
        (here.clone('thing') / '.git' / 'info' / 'exclude').write_text('notes\n')
    (mine / 'notes').write_text('mine')
    before = git(mine, 'rev-parse', 'HEAD')
    commit(theirs, 'notes', 'two')
    with pytest.raises(Refused, match='files of its own') as no:
        folder_of(here, repo)
    assert BRANCH in no.value.said and str(mine) in no.value.said and no.value.why == 'setting'
    assert git(mine, 'rev-parse', 'HEAD') == before and (mine / 'notes').read_text() == 'mine'


def test_commits_of_its_own_beside_newer_ones_refuse_the_start_and_stay(
    two: tuple[Workspaces, Path, Path], repo: Path
) -> None:
    here, mine, theirs = two
    commit(theirs, 'work', 'two')
    own = commit(mine, 'other', 'mine', push=False)
    with pytest.raises(Refused, match='commits of its own'):
        folder_of(here, repo)
    assert git(mine, 'rev-parse', 'HEAD') == own


def test_a_folder_that_left_its_branch_does_not_start_on_older_code(
    two: tuple[Workspaces, Path, Path], repo: Path
) -> None:
    here, mine, theirs = two
    git(mine, 'checkout', '-q', '--detach')
    commit(theirs, 'work', 'two')
    with pytest.raises(Refused, match='is not on that branch'):
        folder_of(here, repo)


def test_a_builder_goes_on_with_commits_and_changes_it_did_not_push(
    two: tuple[Workspaces, Path, Path], repo: Path
) -> None:
    here, mine, _ = two
    own = commit(mine, 'other', 'mine', push=False)
    (mine / 'work').write_text('half done')
    assert folder_of(here, repo) == mine
    assert git(mine, 'rev-parse', 'HEAD') == own and (mine / 'work').read_text() == 'half done'


def test_a_builder_goes_on_after_it_rewrote_commits_it_had_pushed(
    two: tuple[Workspaces, Path, Path], repo: Path
) -> None:
    """The server has only what this folder had before: there is nothing newer to miss."""
    here, mine, _ = two
    git(mine, 'commit', '-q', '--amend', '-m', 'better words')
    own = git(mine, 'rev-parse', 'HEAD')
    folder_of(here, repo)
    assert git(mine, 'rev-parse', 'HEAD') == own
