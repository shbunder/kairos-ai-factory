"""The runner's side of a slot: where a session's program runs as the session user (KAI-227).

A seat is one start of the slot program (`kairos.runner.slot`). The runner lists the folder it gives the
start, sends the start as the first line of input, and then talks to the seat as it talks to any program:
input, output and its end. Stopping a seat ends its whole control group, so a program that left the group is
ended too.

Two kinds of seat:
- `Units`: a machine with a session user. Each place is a systemd unit `kairos-session-N` that runs the slot
  as the session user, with the socket systemd made for it (deploy/session-user). The runner starts and stops
  the unit, which polkit allows and nothing else, and talks to the slot over that socket.
- `Stand`: the same in this user, for tests and for a machine with no session user: a transient scope of this
  user's systemd. It has the same control group, without root.
"""

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import IO

from kairos.errors import Refused

LISTED = (
    'listed'  # the one folder the runner lists for a start: in the session's notes, or its place's folder
)
SCOPE = 'kairos-stand'  # the name of each scope made here, so that only these are ever ended here
SCOPE_WAIT = 10.0  # seconds for a scope to be there after systemd-run starts
PLACES = 3  # the units kairos-session-1..3, as many as the room of runner.toml is by default
LIST_ROOT = Path('/var/lib/kairos/slots')  # each place's folder: the runner writes the folder it lists there
SOCKETS = Path('/run/kairos')  # where systemd makes each place's socket


def unit_name(place: int) -> str:
    return f'kairos-session-{place}.service'


def socket_path(place: int, sockets: Path = SOCKETS) -> Path:
    return sockets / f'session-{place}.sock'


def _systemctl(unit: str, *words: str) -> subprocess.CompletedProcess[bytes]:
    """systemctl for one unit: a scope of this user's systemd, or a unit of the system's."""
    user = ['--user'] if unit.endswith('.scope') else []
    return subprocess.run(
        ['systemctl', *user, *words, unit],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )


def active(unit: str) -> bool:
    return _systemctl(unit, 'is-active', '--quiet').returncode == 0


def kill(unit: str, how: signal.Signals) -> None:
    """Sends `how` to every process of a scope's control group. ProcessLookupError when none is left."""
    done = _systemctl(unit, 'kill', '--kill-whom=all', f'--signal={how.name}')
    if done.returncode:
        raise ProcessLookupError(unit)


def _stop(unit: str) -> None:
    """Stops a unit, as systemd does: its whole control group. ProcessLookupError when it is not running."""
    if not active(unit):
        raise ProcessLookupError(unit)
    _systemctl(unit, 'stop')


def end(unit: str, wait: float = 10.0) -> None:
    """Ends a unit's control group: TERM, then KILL, and waits until the unit is gone."""
    for how in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError):  # it ended just now
            if unit.endswith('.scope'):
                kill(unit, how)
            else:
                _stop(unit)
        until = time.monotonic() + wait
        while active(unit) and time.monotonic() < until:
            time.sleep(0.1)


class Seat:
    """One start of a scope. Looks like a process to the session: `stdin`, `stdout`, `poll`, `wait`, and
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
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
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


class _Input:
    """The runner's words to a slot over its socket. Closing it ends the input: the slot sees the end, and it
    ends the session. Closing the file alone would not, since the socket would stay open."""

    def __init__(self, conn: socket.socket) -> None:
        self._conn = conn
        self._file = conn.makefile('w', encoding='utf-8')

    def write(self, text: str) -> int:
        return self._file.write(text)

    def flush(self) -> None:
        self._file.flush()

    def close(self) -> None:
        with contextlib.suppress(OSError):  # it may be gone already
            self._conn.shutdown(socket.SHUT_WR)
        self._file.close()


class UnitSeat:
    """One start of a place's unit. The runner's connection to the slot is its input and output, and its end
    is the end of the unit. The place is free again once its seat has ended."""

    def __init__(self, conn: socket.socket, unit: str, free: Callable[[], None], ctl: 'Ctl') -> None:
        self.unit = unit
        self._conn = conn
        self._free = free
        self._ctl = ctl
        self._code: int | None = None
        self.stdin = _Input(conn)
        self.stdout = conn.makefile('r', encoding='utf-8')

    @property
    def marker(self) -> str:
        return f'unit {self.unit}'

    def poll(self) -> int | None:
        if self._code is None and not self._ctl.active(self.unit):
            self._code = self._ctl.status(self.unit)
            self._conn.close()
            self._free()
        return self._code

    def wait(self, timeout: float | None = None) -> int:
        until = None if timeout is None else time.monotonic() + timeout
        while (code := self.poll()) is None:
            if until is not None and time.monotonic() > until:
                raise subprocess.TimeoutExpired(self.unit, timeout or 0)
            time.sleep(0.05)
        return code

    def kill(self, how: signal.Signals) -> None:
        """Stops the unit: systemd ends all its processes. Stopping is what polkit allows; no other signal."""
        self._ctl.stop(self.unit)


class Ctl:
    """What the runner asks of systemd for a place's unit: start, stop, whether it runs, and how it ended.
    The calls to change a unit are only start and stop, which polkit allows. A test puts its own in."""

    def start(self, unit: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ['systemctl', 'start', unit],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )

    def stop(self, unit: str) -> None:
        if not self.active(unit):
            raise ProcessLookupError(unit)
        subprocess.run(
            ['systemctl', 'stop', unit],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )

    def active(self, unit: str) -> bool:
        return _systemctl(unit, 'is-active', '--quiet').returncode == 0

    def status(self, unit: str) -> int:
        done = subprocess.run(
            ['systemctl', 'show', '--property=ExecMainStatus', '--value', unit],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
        return int(done.stdout.strip() or 0) if done.returncode == 0 else 0


type Places = Stand | Units  # where a runner's sessions run: a session user's places, or this user's stand-in


class Units:
    """The places of a machine with a session user: one unit for each, started and stopped by the runner."""

    def __init__(
        self, lists: Path = LIST_ROOT, sockets: Path = SOCKETS, places: int = PLACES, ctl: Ctl | None = None
    ) -> None:
        self.lists = lists
        self.sockets = sockets
        self.ctl = ctl or Ctl()
        self._free = set(range(1, places + 1))
        self._lock = threading.Lock()

    def start(
        self, folder: Path, notes: Path, command: list[str], env: dict[str, str], stderr: IO[str]
    ) -> UnitSeat:
        """Takes a free place, lists `folder` for it, starts its unit, and sends the start over its socket."""
        with self._lock:
            if not self._free:
                raise Refused('Every place of this machine is in use.')
            place = min(self._free)
            self._free.discard(place)

        def free() -> None:
            with self._lock:
                self._free.add(place)

        try:
            where = self.lists / str(place)
            where.mkdir(parents=True, exist_ok=True)
            (where / LISTED).write_text(f'{folder}\n')
            unit = unit_name(place)
            done = self.ctl.start(unit)
            if done.returncode:
                raise Refused(f'The place {place} did not start: {done.stderr.strip()[-300:]}')
            seat = UnitSeat(_connect(socket_path(place, self.sockets)), unit, free, self.ctl)
            seat.stdin.write(json.dumps({'folder': str(folder), 'argv': command, 'env': env}) + '\n')
            seat.stdin.flush()
            return seat
        except BaseException:
            free()
            raise


def _connect(path: Path, wait: float = 10.0) -> socket.socket:
    """The connection to a place's socket. systemd makes the socket, so it is there before the unit starts."""
    until = time.monotonic() + wait
    while True:
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.connect(str(path))
            return conn
        except OSError as problem:
            conn.close()
            if time.monotonic() > until:
                raise Refused(f'The place did not answer at {path}: {problem}') from None
            time.sleep(0.05)
