"""A program that a session leaves running, as a busy loop or a server it started: in a group of its own, and
once its parent is gone, without one. Its parent stays LINGER seconds first, as the command that started it.

It writes its number to the file it is given, and `<file>.asked` when it is asked to end, which it does not
do: only a KILL ends it. After LIFE seconds it ends itself, so a test that fails leaves nothing for long."""

import os
import signal
import sys
import time
from pathlib import Path

LIFE = 300.0


def main() -> None:
    note, linger = Path(sys.argv[1]), float(sys.argv[2])
    if os.fork():
        time.sleep(linger)
        os._exit(0)
    os.setpgid(0, 0)
    signal.signal(signal.SIGTERM, lambda *_: note.with_name(note.name + '.asked').write_text('TERM'))
    fresh = note.with_name(note.name + '.new')
    fresh.write_text(str(os.getpid()))
    fresh.replace(note)
    end = time.monotonic() + LIFE
    while time.monotonic() < end:
        time.sleep(0.1)


if __name__ == '__main__':
    main()
