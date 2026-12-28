#!/usr/bin/env python3
"""A busy machine, made on purpose, to try the page tests on (KAI-394).

    python3 scripts/busy.py            # until Ctrl-C
    python3 scripts/busy.py 600        # for 600 seconds

Three loads at once, as a machine has when other checks, simulators and builds run beside the tests and it
swaps:
- every core gets two programs that only count, so that every program waits its turn for a core;
- `WRITERS` programs write to the disk without a pause, and wait for each part to be on it, so that every
  program that reads or writes a file waits its turn for the disk (at most `WRITERS` x `FILE` bytes at once,
  in a folder of the temporary folder that goes when it ends);
- the Chromium of the tests (the ones with a profile in the tests' own folder) is held still now and then,
  for up to `HELD` seconds, as a starved or swapped-out program is: it then answers nothing until it goes on.

It touches no other program. When it ends, also by Ctrl-C, every Chromium it held goes on.
"""

import contextlib
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HELD = 1.5  # the longest a Chromium is held still at once, in seconds
EVERY = 0.25  # how often a Chromium that runs may be held, in seconds
CHANCE = 0.2  # the chance that it is held then
MARK = f'kairos-tests-{os.getuid()}'  # a Chromium of the tests has its profile in this folder
WRITERS = 4
FILE = 512 * 2**20  # bytes a writer writes before it starts again
PART = 4 * 2**20  # bytes it writes before it waits for them to be on the disk


def _count() -> None:
    while True:
        pass


def _write(folder: str, n: int) -> None:
    block = os.urandom(PART)
    path = os.path.join(folder, f'{n}')
    while True:
        with open(path, 'wb') as out:
            for _ in range(FILE // PART):
                out.write(block)
                os.fsync(out.fileno())
        os.remove(path)


def _start(work: object) -> int:
    pid = os.fork()
    if pid == 0:  # a load: it never comes back here
        work()  # type: ignore[operator]
        os._exit(0)
    return pid


def _chromium() -> set[int]:
    """Every process of the tests' Chromium: the browsers, and all that they started."""
    listing = subprocess.run(['ps', '-Ao', 'pid=,ppid=,command='], capture_output=True, text=True).stdout
    children: dict[int, list[int]] = {}
    found: list[int] = []
    for line in listing.splitlines():
        pid, ppid, *rest = line.split(None, 2)
        command = rest[0] if rest else ''
        children.setdefault(int(ppid), []).append(int(pid))
        if '--remote-debugging-port' in command and MARK in command:
            found.append(int(pid))
    every: set[int] = set()
    while found:
        one = found.pop()
        if one not in every:
            every.add(one)
            found += children.get(one, [])
    return every


def _signal(pids: set[int], sig: int) -> None:
    for pid in pids:
        with contextlib.suppress(OSError):  # it ended meanwhile
            os.kill(pid, sig)


def main() -> int:
    """Loads the machine for the seconds given, or until it is stopped."""
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else float('inf')
    folder = tempfile.mkdtemp(prefix='kairos-busy-')
    workers = {_start(_count) for _ in range(2 * (os.cpu_count() or 1))}
    workers |= {_start(lambda n=n: _write(folder, n)) for n in range(WRITERS)}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that `finally` lets every Chromium go on
    held: dict[int, float] = {}  # a Chromium held still, and when it goes on
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            now = time.monotonic()
            free = {pid for pid, until in held.items() if until <= now}
            _signal(free, signal.SIGCONT)
            for pid in free:
                del held[pid]
            for pid in _chromium() - set(held):
                if random.random() < CHANCE:  # noqa: S311 (a load, not a secret)
                    held[pid] = now + random.uniform(0, HELD)  # noqa: S311
                    _signal({pid}, signal.SIGSTOP)
            time.sleep(EVERY)
    except KeyboardInterrupt:
        pass
    finally:
        _signal(set(held), signal.SIGCONT)
        _signal(workers, signal.SIGTERM)
        for pid in workers:
            os.waitpid(pid, 0)
        shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
