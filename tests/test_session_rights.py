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
    protect(git_dir, ('config', 'refs/remotes'))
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
