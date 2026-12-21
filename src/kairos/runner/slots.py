"""The runner's side of a slot: where a session's program runs as the session user (KAI-227).

A seat is one start of the slot program (`kairos.runner.slot`). The runner writes the folder it lists, sends
the start as the first line of input, and then talks to the seat as it talks to any program: input, output and
its end. Stopping a seat ends its whole control group, so a program that left the group is ended too.

`Stand` makes seats in the runner's own user, as a transient systemd scope from the user's own systemd. It
stands in for the units of a machine with a session user: the same control group, without root, so a test can
show the stop. Nothing here runs a program as another user.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import IO

from kairos.errors import Refused

LISTED = 'listed'  # in the session's notes: the one folder the runner lists for the start
SCOPE = 'kairos-stand'  # the name of each scope made here, so that only these are ever ended here
SCOPE_WAIT = 10.0  # seconds for a scope to be there after systemd-run starts


def _systemctl(*words: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ['systemctl', '--user', *words],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )


def active(unit: str) -> bool:
    return _systemctl('is-active', '--quiet', unit).returncode == 0


def kill(unit: str, how: signal.Signals) -> None:
    """Sends `how` to every process of the unit's control group. ProcessLookupError when none is left."""
    done = _systemctl('kill', '--kill-whom=all', f'--signal={how.name}', unit)
    if done.returncode:
        raise ProcessLookupError(unit)


def end(unit: str, wait: float = 10.0) -> None:
    """Ends the unit's control group: TERM, then KILL, and waits until the unit is gone."""
    for how in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError):  # it ended just now
            kill(unit, how)
        until = time.monotonic() + wait
        while active(unit) and time.monotonic() < until:
            time.sleep(0.1)


class Seat:
    """One start of the slot. Looks like a process to the session: `stdin`, `stdout`, `poll`, `wait`, and
    `kill` of its whole control group."""

    def __init__(self, popen: subprocess.Popen[str], unit: str) -> None:
        self._popen = popen
        self.unit = unit

    @property
    def marker(self) -> str:
        """What the session's notes say of this start, so that a runner that is gone can end it."""
        return f'unit {self.unit}'

    @property
    def stdin(self) -> IO[str] | None:
        return self._popen.stdin

    @property
    def stdout(self) -> IO[str] | None:
        return self._popen.stdout

    def poll(self) -> int | None:
        return self._popen.poll()

    def wait(self, timeout: float | None = None) -> int:
        return self._popen.wait(timeout)

    def kill(self, how: signal.Signals) -> None:
        kill(self.unit, how)


class Stand:
    """Makes seats in the runner's own user: one transient scope for each start."""

    def there(self) -> bool:
        """Whether this user's systemd can make a scope here, such as on a machine with a user manager."""
        name = f'{SCOPE}-probe-{uuid.uuid4().hex[:8]}'
        done = subprocess.run(
            ['systemd-run', '--user', '--scope', '--quiet', '--collect', f'--unit={name}', 'true'],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=60, check=False,
        )  # fmt: skip
        return done.returncode == 0

    def start(
        self, folder: Path, notes: Path, command: list[str], env: dict[str, str], stderr: IO[str]
    ) -> Seat:
        """Lists `folder` for this start, begins the slot, and sends it the start as its first line."""
        listed = notes / LISTED
        listed.write_text(f'{folder}\n')
        unit = f'{SCOPE}-{uuid.uuid4().hex[:12]}.scope'  # the name systemctl knows it by
        popen = subprocess.Popen(
            [
                'systemd-run',
                '--user',
                '--scope',
                '--quiet',
                '--collect',
                f'--unit={unit}',
                # The slot itself gets no environment of the runner's: only the way to find programs.
                shutil.which('env') or '/usr/bin/env',
                '-i',
                f'PATH={os.environ.get("PATH", "")}',
                sys.executable,
                '-I',
                '-m',
                'kairos.runner.slot',
                '--listed',
                str(listed),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            bufsize=1,
        )
        seat = Seat(popen, unit)
        # The scope is made a moment after systemd-run starts: a stop before it is there would end nothing.
        until = time.monotonic() + SCOPE_WAIT
        while not active(unit) and popen.poll() is None and time.monotonic() < until:
            time.sleep(0.02)
        request = {'folder': str(folder), 'argv': command, 'env': env}
        if popen.stdin is None:  # it is a pipe, as asked above
            raise Refused('The slot could not be given its start.')
        popen.stdin.write(json.dumps(request) + '\n')
        popen.stdin.flush()
        return seat
