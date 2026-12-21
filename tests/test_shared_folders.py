"""What the session user of a machine may read and write in the runner's folders (KAI-259), checked on made-up
folders: the group, the set-group-ID and sticky bits, and the modes of the notes and of the runner's files.

The tests run as this user, so the group that is shared is this user's own group: the session user's group is
the same kind of thing, checked here by its bits. A machine without a session user keeps its modes as
they were.
Each rule has a test that fails without it.
"""

import os
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from kairos.runner import shared, slots
from kairos.runner.workspace import SHARED_CLONE, SHARED_WORKTREE, Workspaces, git_dir_of

GROUP = os.getgid()  # the stand-in's group: this user's own, which a session user of the machine would share


def modes(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def under(git_dir: Path, names: tuple[str, ...]) -> list[Path]:
    found = []
    for name in names:
        top = git_dir / name
        if top.is_dir():
            found += [top, *top.rglob('*')]
        elif top.exists():
            found.append(top)
    return found


@pytest.fixture
def restored_umask() -> Iterator[None]:
    old = os.umask(0o022)  # a usual machine's
    yield
    os.umask(old)


def test_a_folder_made_in_a_shared_folder_is_in_its_group_and_the_group_writes_in_it(
    tmp_path: Path, restored_umask: None
) -> None:
    root = tmp_path / 'kairos'
    shared.share(root, GROUP)
    with shared.umask(True):
        made = root / 'project' / 'work' / 'branch'
        made.mkdir(parents=True)
        (made / 'file.txt').write_text('made by the runner\n')
    for folder in (root, root / 'project', root / 'project' / 'work', made):
        assert folder.stat().st_gid == GROUP, folder
        assert modes(folder) & stat.S_ISGID, folder  # set-group-ID: what is made in it is in the group too
    assert modes(made / 'file.txt') & 0o020  # the group writes what the runner makes, under the shared umask


def test_the_root_is_passable_by_the_group_and_not_by_others(tmp_path: Path, restored_umask: None) -> None:
    root = tmp_path / 'kairos'
    shared.share(root, GROUP)
    assert modes(root) & 0o070 == 0o070  # the group goes into the root and writes there
    assert modes(root) & 0o007 == 0  # and others do not


def test_the_runners_root_and_each_sessions_notes_are_sticky_so_a_session_removes_only_its_own(
    tmp_path: Path, restored_umask: None
) -> None:
    root = tmp_path / 'kairos'
    shared.share(root, GROUP)
    notes = root / 'sessions' / 'one'
    shared.make_notes(notes, GROUP)
    for folder in (root, root / 'sessions', notes):
        assert modes(folder) & stat.S_ISVTX, folder  # sticky: only who made an entry removes or renames it
        assert modes(folder) & stat.S_ISGID, folder
        assert folder.stat().st_gid == GROUP, folder


def test_a_session_reads_its_notes_and_only_the_runner_writes_them(tmp_path: Path) -> None:
    notes = tmp_path / 'notes'
    notes.mkdir()
    shared.write_note(notes / 'prompt.md', 'the role\n', True)
    shared.make_note(notes / 'tools.json', True)
    shared.write_note(notes / 'program', 'unit kairos-session-1.service', True)
    for name in ('prompt.md', 'tools.json', 'program'):
        assert modes(notes / name) == 0o640, (
            name
        )  # the group reads it, others do not, the group does not write


def test_the_notes_of_a_machine_without_a_session_user_keep_the_modes_they_had(
    tmp_path: Path, restored_umask: None
) -> None:
    """Without a session user the notes are as main made them: the prompt and the tools 0600, and the others
    (errors, program, begun) as a plain write gives them under the runner's umask."""
    os.umask(0o022)
    plain = tmp_path / 'plain'
    plain.write_text('x')  # what main's write_text made
    shared.write_note(tmp_path / 'program', '123', False)
    shared.make_note(tmp_path / 'errors.txt', False)
    assert modes(tmp_path / 'program') == modes(plain) == 0o644
    assert modes(tmp_path / 'errors.txt') == 0o644
    shared.make_note(tmp_path / 'tools.json', False, private=True)
    shared.write_note(tmp_path / 'prompt.md', 'the role\n', False, private=True)
    assert modes(tmp_path / 'tools.json') == 0o600
    assert modes(tmp_path / 'prompt.md') == 0o600
    shared.make_notes(tmp_path / 'sessions' / 'two', None)
    assert modes(tmp_path / 'sessions' / 'two') == 0o700  # as it always was


def current_umask() -> int:
    current = os.umask(0)
    os.umask(current)
    return current


def test_the_shared_umask_is_set_only_while_the_runner_works(restored_umask: None) -> None:
    os.umask(0o027)  # what the runner had
    with shared.umask(True):
        assert current_umask() == shared.SHARED_UMASK
    assert current_umask() == 0o027  # the umask of before is back
    with shared.umask(False):  # a machine without a session user keeps the umask it has
        assert current_umask() == 0o027


def test_a_worktree_and_its_git_folder_are_written_by_the_group_and_what_git_reads_is_not(
    repo: Any, tmp_path: Path, restored_umask: None
) -> None:
    spaces = Workspaces(tmp_path / 'kairos', shared=True, group=GROUP)
    with shared.umask(True):
        tree = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    assert tree.stat().st_gid == GROUP and modes(tree) & stat.S_ISGID and modes(tree) & 0o020
    admin = git_dir_of(tree)
    common = spaces.clone('thing') / '.git'
    for folder in (admin, common / 'objects', common / 'refs' / 'heads'):
        assert modes(folder) & 0o020, folder  # the session writes its index, its objects and its branch here
    assert not [p for p in under(admin, SHARED_WORKTREE) if modes(p) & 0o022]
    assert not [p for p in under(common, SHARED_CLONE) if modes(p) & 0o022]


def test_the_places_list_is_read_by_the_session_user_and_never_written_by_it(tmp_path: Path) -> None:
    listed = tmp_path / 'listed'
    slots._list(listed, tmp_path)
    assert listed.read_text() == f'{tmp_path}\n'
    assert modes(listed) == 0o644  # the slot reads the folder it is given; no other user writes the list
