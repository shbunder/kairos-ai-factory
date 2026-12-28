"""The one runner of a root: it holds the root's lock file for as long as its process lives.

The lock is an `flock` on the file. The kernel lets it go when the process ends, also when it is killed
hard, so a runner that is gone never keeps the root. The file is opened without inheritance (Python's
default), and the programs of sessions are started without the runner's files, so a program that outlives
the runner holds nothing.
"""

import fcntl
import math
import os
import threading
import time
from pathlib import Path
from typing import IO

from kairos.errors import Refused

LOCK = 'runner.lock'
# A runner that was asked to end may need a moment to end its programs: a new one waits this long.
WAIT = 60.0
TRY = 0.2  # how often the lock is tried while it waits

REFUSED = (
    'Another runner is already at work on this folder, so this one does not start: '
    'the sessions that runner works on are left as they are.'
)
UNUSABLE = (
    'This runner cannot use its folder, so it does not start: the folder that holds its work must be one '
    'this user can read and write.'
)


def hold(root: Path, wait: float | None = None, stop: threading.Event | None = None) -> IO[str]:
    """The lock of `root`, kept until the returned file is closed or the process ends. When another runner
    that is alive holds it, this says so once, waits `wait` seconds (`WAIT` when not given; `math.inf`
    waits until it is free), then refuses with one sentence. A set `stop` ends the wait at once, with the
    same refusal. Nothing else in `root` is touched by it."""
    wait = WAIT if wait is None else wait
    try:
        root.mkdir(parents=True, exist_ok=True)
        os.listdir(root)  # it can be read
        file = (root / LOCK).open('a')  # it can be written
    except OSError:
        raise Refused(UNUSABLE) from None
    until = time.monotonic() + wait
    said = False
    while True:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return file
        except BlockingIOError:
            if not said:
                how = (
                    'waits for it to end, and starts then'
                    if math.isinf(wait)
                    else f'waits up to {wait:g} seconds for it to end, then does not start'
                )
                print(f'kairos: Another runner holds this folder. This one {how}.', flush=True)
                said = True
            if (stop is not None and stop.is_set()) or time.monotonic() >= until:
                file.close()
                raise Refused(REFUSED) from None
            if stop is not None:
                stop.wait(TRY)  # wakes at once when the stop is set
            else:
                time.sleep(TRY)
