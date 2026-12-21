"""What the session user of a machine may read and write in the runner's folders (KAI-259).

With a session user, the runner and that user share one group: the session user's own. The root, and the
notes of each session, are in that group and set-group-ID, so what is made in them is in the group too. The
runner's process makes its files group-writable (SHARED_UMASK), which lets a session write its worktree and
commit. What the runner's git reads for its own calls is protected by `workspace.protect`, not here.

The notes of a session are read by its session user and written by the runner only: its files are 0640, and
a folder that holds the notes is sticky, so a session removes or renames only what it made itself. Each of
these rules has a test that fails without it (tests/test_shared_folders.py).

A machine without a session user keeps every mode as it was: nothing here is called for it.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SHARED_UMASK = 0o002  # the runner's files and folders are group-writable: what a session writes in its folder
# Setgid and sticky: the group works in it, and what is in it is removed or renamed only by who made it. The
# root (its runner's lock, and each project's folder) and the notes of the sessions are such.
HOLDER_MODE = 0o3770
NOTE_SHARED = 0o640  # a file of a session's notes: read by its session user, written by the runner only
NOTE_OWN = 0o600  # the same, on a machine without a session user


def share(folder: Path, group: int, mode: int = HOLDER_MODE) -> None:
    """Makes `folder` (and its parents) and gives it to `group`, with `mode`. Folders made in it later are in
    the group too, since the folder is set-group-ID."""
    folder.mkdir(parents=True, exist_ok=True)
    os.chown(folder, -1, group)
    folder.chmod(mode)


def note_mode(shared: bool) -> int:
    """The mode of a session's note file: shared with its session user, or the runner's alone."""
    return NOTE_SHARED if shared else NOTE_OWN


def write_note(path: Path, text: str, shared: bool) -> None:
    """A file of a session's notes that the runner writes: with the mode of the machine's sharing."""
    path.write_text(text)
    path.chmod(note_mode(shared))


def make_note(path: Path, shared: bool) -> None:
    """Makes an empty file of a session's notes, if there is none, with its mode; leaves its text as it is."""
    path.touch(mode=note_mode(shared))
    path.chmod(note_mode(shared))


def make_notes(notes: Path, group: int | None) -> None:
    """The folder of one session's notes, in the folder of all of them. `group` None: a machine without a
    session user, where the folder is the runner's alone, as it always was."""
    if group is None:
        notes.mkdir(parents=True, exist_ok=True, mode=0o700)
        return
    share(notes.parent, group, HOLDER_MODE)
    share(notes, group, HOLDER_MODE)


@contextmanager
def umask(shared: bool) -> Iterator[None]:
    """The runner works under SHARED_UMASK on a machine with a session user, else under the umask it has."""
    if not shared:
        yield
        return
    old = os.umask(SHARED_UMASK)
    try:
        yield
    finally:
        os.umask(old)
