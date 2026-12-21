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
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import IO

from kairos.errors import Refused
from kairos.runner.slot_git import WAIT as GIT_WAIT

LISTED = (
    'listed'  # the one folder the runner lists for a start: in the session's notes, or its place's folder
)
SCOPE = 'kairos-stand'  # the name of each scope made here, so that only these are ever ended here
SCOPE_WAIT = 10.0  # seconds for a scope to be there after systemd-run starts
PLACES = 3  # the units kairos-session-1..3 that are shipped: as many as the room of runner.toml is by default
PROBE_TAKES = 60.0  # seconds a look at Claude waits for a free place, before it says nothing this time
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

    def _launch(self, listed: Path, stderr: IO[str] | int) -> tuple[subprocess.Popen[str], str]:
        """A slot in a scope of this user, listing what is in `listed`. Its input and output are pipes."""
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
        # The scope is made a moment after systemd-run starts: a stop before it is there would end nothing.
        until = time.monotonic() + SCOPE_WAIT
        while not active(unit) and popen.poll() is None and time.monotonic() < until:
            time.sleep(0.02)
        return popen, unit

    def start(
        self, folder: Path, notes: Path, command: list[str], env: dict[str, str], stderr: IO[str]
    ) -> Seat:
        """Lists `folder` for this start, begins the slot, and sends it the start as its first line."""
        listed = notes / LISTED
        _list(listed, folder)
        popen, unit = self._launch(listed, stderr)
        seat = Seat(popen, unit)
        if popen.stdin is None:  # it is a pipe, as asked above
            raise Refused('The slot could not be given its start.')
        popen.stdin.write(json.dumps(_request(folder, command, env, once=False, wait=0)) + '\n')
        popen.stdin.flush()
        return seat

    def probe(
        self, folder: Path, command: list[str], env: dict[str, str], wait: float, patient: bool = True
    ) -> str:
        """What `command` prints as this user, in `folder`, when it ends in time. '' otherwise. `patient` is
        not used here: a stand-in has no places to wait for."""
        with tempfile.TemporaryDirectory(prefix='kairos-look-') as made:
            listed = Path(made) / LISTED
            _list(listed, folder)
            popen, _ = self._launch(listed, subprocess.DEVNULL)
            if popen.stdin is None or popen.stdout is None:  # both are pipes, as asked above
                return ''
            popen.stdin.write(json.dumps(_request(folder, command, env, once=True, wait=wait)) + '\n')
            popen.stdin.close()
            said = popen.stdout.read()
            code = popen.wait()
        return said if code == 0 else ''

    def git(self, listed: list[Path], request: dict[str, object]) -> tuple[int, str]:
        """One git verb of the session side, run by the slot in this user's scope: its status and its answer.
        The folders in `listed` are the only ones it may name (slot_git.py)."""
        with tempfile.TemporaryDirectory(prefix='kairos-git-') as made:
            file = Path(made) / LISTED
            _list(file, *listed)
            popen, unit = self._launch(file, subprocess.DEVNULL)
            if popen.stdin is None or popen.stdout is None:  # both are pipes, as asked above
                return 1, ''
            popen.stdin.write(json.dumps(request) + '\n')
            popen.stdin.close()
            said = popen.stdout.read()
            try:
                code = popen.wait(timeout=GIT_WAIT + 30)
            except subprocess.TimeoutExpired:
                end(unit)
                popen.wait()
                return 1, ''
        return code, said


def _list(file: Path, *folders: Path) -> None:
    """The folders a start may use, in a file that the session user can read and never write."""
    file.write_text(''.join(f'{folder}\n' for folder in folders))
    file.chmod(0o644)


def _request(
    folder: Path, command: list[str], env: dict[str, str], once: bool, wait: float
) -> dict[str, object]:
    """The first line a slot is given: what to start, where, and with what environment. `once`: the command
    runs to its end and what it prints is the whole answer, with no session after it (see slot.py)."""
    return {'folder': str(folder), 'argv': command, 'env': env, 'once': once, 'wait': wait}


def installed_places(room: int, ctl: 'Ctl | None' = None) -> list[int]:
    """The places of a session user that systemd knows, from 1 up to `room`. A place needs its unit and its
    socket. The first one missing ends the list: the places after it are not used, and the runner says so."""
    ctl = ctl or Ctl()
    found = []
    for place in range(1, room + 1):
        if not (ctl.installed(unit_name(place)) and ctl.installed(socket_unit_name(place))):
            break
        found.append(place)
    return found


def socket_unit_name(place: int) -> str:
    return f'kairos-session-{place}.socket'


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

    def installed(self, unit: str) -> bool:
        """Whether systemd knows this unit: its file is there. Reading it needs no right of the runner's."""
        return (
            subprocess.run(
                ['systemctl', 'cat', unit],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=60,
                check=False,
            ).returncode
            == 0
        )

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
        self.count = places  # the places there are: the room of the machine, as far as systemd knows them
        self._free = set(range(1, places + 1))
        self._lock = threading.Lock()

    def _take(self, wait: float = 0.0) -> int | None:
        """A free place, taken for one start; None when none is free within `wait` seconds."""
        until = time.monotonic() + wait
        while True:
            with self._lock:
                if self._free:
                    place = min(self._free)
                    self._free.discard(place)
                    return place
            if time.monotonic() >= until:
                return None
            time.sleep(0.05)

    def _give_back(self, place: int) -> None:
        with self._lock:
            self._free.add(place)

    def start(
        self, folder: Path, notes: Path, command: list[str], env: dict[str, str], stderr: IO[str]
    ) -> UnitSeat:
        """Takes a free place, lists `folder` for it, starts its unit, and sends the start over its socket."""
        place = self._take()
        if place is None:
            raise Refused('Every place of this machine is in use.')

        def free() -> None:  # the place is free again once its seat has ended, or when it did not start
            self._give_back(place)

        try:
            where = self.lists / str(place)
            where.mkdir(parents=True, exist_ok=True)
            _list(where / LISTED, folder)
            unit = unit_name(place)
            done = self.ctl.start(unit)
            if done.returncode:
                raise Refused(f'The place {place} did not start: {done.stderr.strip()[-300:]}')
            seat = UnitSeat(_connect(socket_path(place, self.sockets)), unit, free, self.ctl)
            seat.stdin.write(json.dumps(_request(folder, command, env, once=False, wait=0)) + '\n')
            seat.stdin.flush()
            return seat
        except BaseException:
            free()
            raise

    def probe(
        self, folder: Path, command: list[str], env: dict[str, str], wait: float, patient: bool = True
    ) -> str:
        """What `command` prints as this user, in `folder`: a place is taken for it, for as long as it runs.
        '' when no place is free (within a minute if `patient`, else at once), or when the command does not
        end in time or fails."""
        place = self._take(PROBE_TAKES if patient else 0.0)
        if place is None:
            return ''
        try:
            where = self.lists / str(place)
            where.mkdir(parents=True, exist_ok=True)
            _list(where / LISTED, folder)
            unit = unit_name(place)
            if self.ctl.start(unit).returncode:
                return ''
            conn = _connect(socket_path(place, self.sockets))
            conn.settimeout(wait + 30)
            with conn:
                conn.sendall(
                    (json.dumps(_request(folder, command, env, once=True, wait=wait)) + '\n').encode()
                )
                said = b''
                while chunk := conn.recv(65536):
                    said += chunk
            until = time.monotonic() + wait + 30
            while self.ctl.active(unit) and time.monotonic() < until:
                time.sleep(0.1)
            return said.decode('utf-8', 'replace') if self.ctl.status(unit) == 0 else ''
        except (OSError, Refused):
            return ''
        finally:
            self._give_back(place)

    def git(self, listed: list[Path], request: dict[str, object]) -> tuple[int, str]:
        """One git verb of the session side, in a place of its own: its status and its answer. The folders in
        `listed` are the only ones it may name (slot_git.py). Status 1 and no answer when no place starts."""
        place = self._take(PROBE_TAKES)
        if place is None:
            raise Refused('Every place of this machine is in use.')
        try:
            where = self.lists / str(place)
            where.mkdir(parents=True, exist_ok=True)
            _list(where / LISTED, *listed)
            unit = unit_name(place)
            if self.ctl.start(unit).returncode:
                return 1, ''
            conn = _connect(socket_path(place, self.sockets))
            conn.settimeout(GIT_WAIT + 30)
            with conn:
                conn.sendall((json.dumps(request) + '\n').encode())
                conn.shutdown(socket.SHUT_WR)
                said = b''
                while chunk := conn.recv(65536):
                    said += chunk
            until = time.monotonic() + GIT_WAIT + 30
            while self.ctl.active(unit) and time.monotonic() < until:
                time.sleep(0.1)
            return self.ctl.status(unit), said.decode('utf-8', 'replace')
        except OSError:
            return 1, ''
        finally:
            self._give_back(place)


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
