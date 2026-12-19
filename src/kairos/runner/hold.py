"""The one runner of a root: it holds the root's lock file for as long as its process lives.

The lock is an `flock` on the file. The kernel lets it go when the process ends, also when it is killed
hard, so a runner that is gone never keeps the root. The file is opened without inheritance (Python's
default), and the programs of sessions are started without the runner's files, so a program that outlives
the runner holds nothing.
"""

import fcntl
import time
from pathlib import Path
from typing import IO

from kairos.errors import Refused

LOCK = 'runner.lock'
# A runner that was asked to end may need a moment to end its programs: a new one waits this long.
WAIT = 60.0
TRY = 0.2  # how often the lock is tried while it waits


def hold(root: Path, wait: float | None = None) -> IO[str]:
    """The lock of `root`, kept until the returned file is closed or the process ends. When another runner
    that is alive holds it, this waits `wait` seconds (`WAIT` when not given), then refuses with one
    sentence. Nothing else in `root` is touched by it."""
    root.mkdir(parents=True, exist_ok=True)
    file = (root / LOCK).open('a')
    until = time.monotonic() + (WAIT if wait is None else wait)
    while True:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return file
        except BlockingIOError:
            if time.monotonic() >= until:
                file.close()
                raise Refused(
                    'Another runner is already at work on this folder, so this one does not start: '
                    'the sessions that runner works on are left as they are.'
                ) from None
            time.sleep(TRY)
