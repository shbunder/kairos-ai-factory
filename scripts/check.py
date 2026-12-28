#!/usr/bin/env python3
"""`make check`: everything that must pass, one whole check at a time on a machine.

The quick steps run side by side, then the tests, then the coverage floor. What the steps say goes to a file
outside the checkout, as a landing removes its own. Here it prints what failed, where the rest is, and how
long it took. A check that starts while another of the same user runs waits for it: the tests take most of the
machine's cores, so two at once would only slow each other down, and tests of the page would time out.

A step of a phase has a time limit (60 minutes on the board of Kairos), and its wait counts in it. A check
that is broken off counts as failed, and its ticket is sent back for nothing. So it gives up its wait in
time, and writes `retry` to the file that KAIROS_RESULT names: the step could not run, and is tried again.
Without that file nobody has set a limit, and it waits as long as it takes (KAI-383).

KAIROS_TEST_WORKERS sets on how many workers the tests run; without it the number follows the machine
(tests/conftest.py).
"""

import fcntl
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parent.parent
FOLDER = Path.home() / '.cache' / 'kairos' / 'check'  # of this user: its lock, and what the last checks said
KEEP = 20  # the files of the last checks that stay
MOST = 40  # lines shown of a step that failed
LONGEST_WAIT = 35 * 60  # seconds a step waits for its turn: 25 of its 60 minutes are left for the check
PLACES = 'src tests plugin scripts'
QUICK = {
    'format': f'uv run --no-sync ruff format --check {PLACES}',
    'lint': f'uv run --no-sync ruff check {PLACES}',
    'types': 'uv run --no-sync pyrefly check src',
    'imports': 'uv run --no-sync lint-imports',
    'rules': 'uv run --no-sync python scripts/rules.py',
    'the page': 'ls src/kairos/web/js/*.js | '
    "xargs -P 8 -I FILE sh -c 'node --check --input-type=module < FILE'",
    'clash marks': "! grep -rnE '^(<{7}|\\|{7}|={7}|>{7})( |$)' --include='*.js' --include='*.css' "
    "--include='*.html' src/kairos/web",
}
ENDS = {'tests': ' passed', 'coverage': 'TOTAL'}  # the line shown of a step that passed, by a word in it
SYNC = {'packages': 'uv sync --inexact --quiet'}
# A page test that cannot start Chromium fails here, and never skips (KAI-247).
TESTS = {'tests': 'KAIROS_CHROME_REQUIRED=1 uv run --no-sync pytest'}
# It fails under the floor, where pytest's own word on that comes after its exit status (KAI-120).
FLOOR = {'coverage': 'uv run --no-sync coverage report'}


class Late(Exception):
    """The wait for another check took too long for the time limit of the step."""


def main() -> int:
    """Runs the check and returns its exit status."""
    try:
        return _check()
    except Late:
        Path(os.environ['KAIROS_RESULT']).write_text('retry')
        print(f'make check did not run: it waited {_clock(LONGEST_WAIT)} for other checks. Try it again.')
        return 1


def _check() -> int:
    (FOLDER / 'said').mkdir(parents=True, exist_ok=True)
    asked = time.monotonic()
    with _alone() as lock:
        began = time.monotonic()
        said = _file()
        passed = all(_side_by_side(steps, said, lock) for steps in (SYNC, QUICK, TESTS, FLOOR))
        took = time.monotonic() - began
    waited = f' It waited {_clock(began - asked)} for another check first.' if began - asked >= 1 else ''
    print(f'make check {"passed" if passed else "FAILED"} in {_clock(took)}.{waited} All it said: {said}')
    return 0 if passed else 1


@contextmanager
def _alone() -> Iterator[int]:
    """Holds this user's lock on the machine, and says so when it has to wait. The steps inherit it: when this
    program is killed and its tests go on, the next check still waits for them."""
    with (FOLDER / 'lock').open('a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.seek(0)
            print(f'Another check runs on this machine ({lock.read().strip()}): waiting for it.', flush=True)
            _wait_for(lock)
        lock.truncate(0)
        lock.write(f'in {ROOT}, since {time.strftime("%H:%M")}')
        lock.flush()
        yield lock.fileno()


def _wait_for(lock: IO[str]) -> None:
    """Waits for the lock in one call. Asking for it again and again would let every check that waits in one
    call go first. An alarm ends the wait of a step."""
    if os.environ.get('KAIROS_RESULT'):
        signal.signal(signal.SIGALRM, _late)
        signal.alarm(LONGEST_WAIT)
    fcntl.flock(lock, fcntl.LOCK_EX)
    signal.alarm(0)


def _late(number: int, frame: object) -> None:
    raise Late


def _file() -> Path:
    """A new file for what the steps say; the oldest ones go."""
    folder = FOLDER / 'said'
    for old in sorted(folder.glob('*.log'))[: 1 - KEEP]:
        old.unlink(missing_ok=True)
    return folder / f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}.log'


def _side_by_side(steps: dict[str, str], said: Path, lock: int) -> bool:
    """Runs these commands at once, adds what they say to the file, and prints what failed."""
    going = {}
    for name, command in steps.items():
        out = said.with_suffix(f'.{name.replace(" ", "-")}').open('w+')
        going[name] = (
            subprocess.Popen(
                ['sh', '-c', command],
                cwd=ROOT,
                stdout=out,
                stderr=subprocess.STDOUT,
                pass_fds=(lock,),
            ),
            out,
        )
    passed = True
    for name, (step, out) in going.items():
        failed = step.wait() != 0
        with out:
            out.seek(0)
            text = out.read()
        Path(out.name).unlink()
        with said.open('a') as whole:
            whole.write(f'==== {name}: {steps[name]}\n{text}\n')
        if failed:
            passed = False
            print(f'{name} failed:', *_what_failed(text), sep='\n  ', flush=True)
        elif name in ENDS:
            skips = [line for line in text.splitlines() if line.startswith('SKIPPED ')]
            print(f'{name}: {_last(text, ENDS[name])}', *skips, sep='\n  ', flush=True)
    return passed


def _what_failed(text: str) -> list[str]:
    """The lines to show of a step that failed: of the tests, each with its reason; else the end."""
    lines = [line for line in text.splitlines() if line.strip()]
    named = [line for line in lines if line.startswith(('FAILED ', 'ERROR '))]
    if not named:
        return lines[-MOST:]
    # pytest cuts a reason to the width of the screen, so the first line of each is shown whole as well, once
    starts = (line for before, line in pairwise(lines) if line[:2] == 'E ' and before[:2] != 'E ')
    reasons = dict.fromkeys(starts)
    skipped = [f'... and {len(named) - MOST} more'] if len(named) > MOST else []
    return [*named[:MOST], *skipped, *list(reasons)[:MOST], lines[-1]]


def _last(text: str, word: str) -> str:
    """The last line with this word in it, its spaces made one."""
    return ' '.join(next((line for line in reversed(text.splitlines()) if word in line), '').split())


def _clock(seconds: float) -> str:
    return f'{int(seconds) // 60} min {int(seconds) % 60:02} s'


if __name__ == '__main__':
    sys.exit(main())
