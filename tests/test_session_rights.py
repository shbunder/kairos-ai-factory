"""What the runner's git reads is not writable by a session user (KAI-227).

With a session user, the work folders are shared with it, so the files and folders that git reads for the
runner's own calls lose the write right of the group and of others: a clone's config, hooks, packed refs and
remote refs; a worktree's config.worktree, commondir and gitdir; a scheduled copy's config and hooks. The
tests run under the usual umask of a machine (002), which gives git's own files a group write right: without
the rule, these tests find it. A machine without a session user keeps its files as they were.
"""

import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from kairos.runner.workspace import (
    SHARED_CLONE,
    SHARED_ONCE,
    SHARED_WORKTREE,
    Workspaces,
    git_dir_of,
    index_of,
    protect,
)


@pytest.fixture
def usual_umask() -> Iterator[None]:
    """What a machine's usual umask makes of the files git writes: writable by the group."""
    old = os.umask(0o002)
    yield
    os.umask(old)


def under(git_dir: Path, names: tuple[str, ...]) -> list[Path]:
    """The files and folders of these names in a git folder, and what is in the folders among them."""
    found = []
    for name in names:
        top = git_dir / name
        if top.is_dir():
            found += [top, *top.rglob('*')]
        elif top.exists():
            found.append(top)
    return found


def writable_by_others(path: Path) -> bool:
    return bool(path.stat().st_mode & 0o022)


def test_what_git_reads_in_a_clone_is_not_writable_by_the_group_or_others(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    git_dir = spaces.refresh('thing', str(repo)) / '.git'
    kept = under(git_dir, SHARED_CLONE)
    # what there is to protect: git reads these for its own calls, and a session could change what they say
    # by path, not by name: refs/remotes/origin/HEAD is not the clone's HEAD
    assert {str(p.relative_to(git_dir)) for p in kept} >= {
        'config',
        'packed-refs',
        'hooks',
        'refs/remotes',
        'HEAD',
        'info',
    }
    assert not [p for p in kept if writable_by_others(p)]


def test_what_git_reads_in_a_worktree_and_in_a_copy_on_a_schedule_is_not(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    admin = git_dir_of(tree)
    assert (admin / 'commondir').is_file() and (admin / 'gitdir').is_file()
    assert {str(p.relative_to(admin)) for p in under(admin, SHARED_WORKTREE)} >= {
        'commondir',
        'gitdir',
        'HEAD',
    }
    assert not [p for p in under(admin, SHARED_WORKTREE) if writable_by_others(p)]

    copy = spaces.for_once('thing', str(repo), 'main', 'S-1')
    once = git_dir_of(copy)
    assert (once / 'config').is_file()
    assert not [p for p in under(once, SHARED_ONCE) if writable_by_others(p)]


def test_a_machine_without_a_session_user_keeps_its_files_as_they_were(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos')  # not shared: no session user
    git_dir = spaces.refresh('thing', str(repo)) / '.git'
    assert writable_by_others(git_dir / 'config')


def test_the_rule_takes_the_group_and_others_write_right_and_keeps_the_owners(tmp_path: Path) -> None:
    git_dir = tmp_path / 'git'
    (git_dir / 'refs' / 'remotes').mkdir(parents=True)
    config = git_dir / 'config'
    config.write_text('[core]\n')
    config.chmod(0o664)
    (git_dir / 'refs' / 'remotes').chmod(0o775)
    protect(git_dir, ('config', 'refs/remotes'), tmp_path)
    assert config.stat().st_mode & 0o777 == 0o644  # the owner writes it still
    assert (git_dir / 'refs' / 'remotes').stat().st_mode & 0o777 == 0o755


def sticky(folder: Path) -> bool:
    return bool(folder.stat().st_mode & stat.S_ISVTX)


def test_the_folder_that_holds_each_protected_name_is_sticky(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """A rename needs write on the folder that holds a file. A session in the group could rename a protected
    file away and put its own in its place, unless the folder is sticky: then only the owner of an entry
    replaces it, and the runner owns every name here. Checked by the mode bit; the rename itself needs a
    second user, which is among the owner's steps (docs/install.md)."""
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    git_dir = spaces.refresh('thing', str(repo)) / '.git'
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    copy = spaces.for_once('thing', str(repo), 'main', 'S-1')
    for root, names in (
        (git_dir, SHARED_CLONE),
        (git_dir_of(tree), SHARED_WORKTREE),
        (git_dir_of(copy), SHARED_ONCE),
    ):
        for name in names:
            holder = (root / name).parent
            if (root / name).exists():
                assert holder.is_dir() and sticky(holder), (holder, name)


def test_a_machine_without_a_session_user_has_no_sticky_folder(repo: Path, tmp_path: Path) -> None:
    spaces = Workspaces(tmp_path / 'kairos')  # not shared
    git_dir = spaces.refresh('thing', str(repo)) / '.git'
    assert not sticky(git_dir)
    assert not sticky(git_dir / 'refs')


def test_every_folder_above_a_protected_name_up_to_the_root_is_sticky(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """The folder that holds a protected name is not enough: a session in the group could rename the folder
    that holds it (the clone's `main`, its `.git`, the `worktrees` of the clone, a worktree's administration
    folder, the project's folder) and put its own in its place. Each of those is sticky too, up to the root.
    Checked by the mode bit; the rename itself needs a second user (docs/install.md, step 13)."""
    root = tmp_path / 'kairos'
    spaces = Workspaces(root, shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    copy = spaces.for_once('thing', str(repo), 'main', 'S-1')
    clone = spaces.for_reading(
        'thing', str(repo), 'main'
    )  # the clone's folder; its git folder is `.git` in it
    for git_dir, names in (
        (clone / '.git', SHARED_CLONE),
        (git_dir_of(tree), SHARED_WORKTREE),
        (git_dir_of(copy), SHARED_ONCE),
    ):
        for name in names:
            if not (git_dir / name).exists():
                continue
            folder = (git_dir / name).parent
            assert sticky(folder), folder
            while folder != root:  # every folder above it, up to the root of the work
                assert root in folder.parents, (folder, root)
                folder = folder.parent
                assert sticky(folder), folder
    assert sticky(root)
    assert sticky(root / 'thing')


def test_the_index_folder_of_the_work_is_not_sticky_so_a_session_can_replace_its_index(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """A session commits by renaming its index.lock over its index: that needs a folder it can write and that
    is not sticky. The index folder is outside the protected folders, so it stays so."""
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    copy = spaces.for_once('thing', str(repo), 'main', 'S-1')
    for folder in (tree, copy):
        index = index_of(folder)
        assert index is not None and index.is_file()
        assert not sticky(index.parent), index.parent


def test_the_clone_index_is_not_writable_by_others_after_the_checkout_of_main(
    repo: Path, tmp_path: Path, usual_umask: None
) -> None:
    """The checkout of main rewrites the clone's index with the usual umask, so the rule runs after it too."""
    spaces = Workspaces(tmp_path / 'kairos', shared=True)
    folder = spaces.for_reading('thing', str(repo), 'main')
    index = folder / '.git' / 'index'
    assert index.is_file()
    assert not writable_by_others(index)
