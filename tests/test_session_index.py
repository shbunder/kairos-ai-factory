"""Where the index of a worktree and of a copy is, and that every git call of the runner, and the session's
environment, names it (KAI-259).

The index is not in the git folder of a worktree or a copy: that folder is sticky with a session user (see
test_session_rights.py), and a session's index.lock could not be renamed over an index the runner made there.
So the index is in the project's `index` folder, and GIT_INDEX_FILE names it. Without that, git reads an
empty index and shows every file as deleted: the tests below look at a clean folder, which shows that.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.workspace import Workspaces, git_dir_of, git_env, index_of


@pytest.fixture
def usual_umask() -> Iterator[None]:
    old = os.umask(0o002)
    yield
    os.umask(old)


def test_a_worktree_keeps_its_index_outside_its_git_folder_and_is_clean(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    assert not (git_dir_of(tree) / 'index').exists()
    assert index_of(tree).is_file()
    assert index_of(tree).parent.name == 'index'
    assert spaces._git(tree, 'status', '--porcelain') == ''  # not every file shown as deleted


def test_a_copy_keeps_its_index_outside_its_git_folder_and_is_clean(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    copy = spaces.for_once('thing', str(repo), 'main', 'S-1')
    assert not (git_dir_of(copy) / 'index').exists()
    assert index_of(copy).is_file()
    assert spaces._git(copy, 'status', '--porcelain') == ''


def test_an_index_left_in_the_git_folder_is_moved_to_its_place(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """A worktree made before the index had a place of its own: its index is moved there."""
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    place = index_of(tree)
    kept = place.read_bytes()
    place.unlink()
    (git_dir_of(tree) / 'index').write_bytes(kept)  # the old layout
    spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    assert not (git_dir_of(tree) / 'index').exists()
    assert place.read_bytes() == kept


def test_git_names_the_index_of_a_worktree_only_when_it_is_given_the_folder(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    assert git_env(folder=tree)['GIT_INDEX_FILE'] == str(index_of(tree))
    assert 'GIT_INDEX_FILE' not in git_env()  # the clone's own index is not this one
    clone = spaces.clone('thing')
    assert 'GIT_INDEX_FILE' not in git_env(folder=clone)


def test_the_environment_of_a_session_names_the_index_of_its_folder(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    notes = tmp_path / 'notes'
    notes.mkdir()
    order = Order('s', 'n', 'builder', 'text', tree, notes, 'http://127.0.0.1:9', 'k', {}, {})
    assert ClaudeCode().environment(order)['GIT_INDEX_FILE'] == str(index_of(tree))


def test_a_session_environment_given_to_the_runner_never_names_another_index(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """The runner's own calls on the clone do not take the index a session's environment names."""
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    given = {'GIT_INDEX_FILE': str(index_of(tree))}
    assert 'GIT_INDEX_FILE' not in git_env(given=given)
    assert git_env(given=given, folder=tree)['GIT_INDEX_FILE'] == str(index_of(tree))


def test_removing_a_copy_removes_its_index(repo: Path, tmp_path: Path, usual_umask: None) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    copy = spaces.for_once('thing', str(repo), 'main', 'S-1')
    place = index_of(copy)
    assert place.is_file()
    spaces.throw_away(copy)
    assert not place.exists()


def test_a_folder_that_is_no_worktree_or_copy_of_the_runner_has_no_index_of_its_own(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """The name of a folder alone is not enough: a folder named `work` may hold a clone (KAI-259)."""
    spaces = Workspaces(tmp_path / 'work', shared=True)  # the root itself is named `work`
    clone = spaces.refresh('thing', str(repo))
    assert index_of(clone) is None
    assert index_of(clone.parent) is None  # the project's folder, in the root named `work`
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    assert index_of(tree) is not None
    assert index_of(Path('/tmp/nowhere/thing/work/a')) is None  # no clone of the runner there
