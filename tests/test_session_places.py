"""The runner's places of a session user (KAI-227), tested without systemd: a place is taken for a start, its
unit is started, the start goes over the place's socket to the slot, the words come back, and the place is
free again once its session has ended. Systemd's calls are a fake that says what they did.
"""

import io
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from kairos.errors import Refused
from kairos.runner import run as run_mod
from kairos.runner import slot, slots
from kairos.runner.config import Config
from kairos.runner.run import Runner


class FakeCtl(slots.Ctl):
    """Systemd for a test: a unit runs from its start until its slot ends, and each call is written down."""

    def __init__(self, start_code: int = 0) -> None:
        self.started: list[str] = []
        self.stopped: list[str] = []
        self.running: set[str] = set()
        self.start_code = start_code

    def start(self, unit: str) -> subprocess.CompletedProcess[str]:
        self.started.append(unit)
        if self.start_code == 0:
            self.running.add(unit)
        return subprocess.CompletedProcess(
            [], self.start_code, '', 'refused by the test' if self.start_code else ''
        )

    def stop(self, unit: str) -> None:
        if unit not in self.running:
            raise ProcessLookupError(unit)
        self.stopped.append(unit)
        self.running.discard(unit)

    def active(self, unit: str) -> bool:
        return unit in self.running

    def status(self, unit: str) -> int:
        return 0


@pytest.fixture
def sockets() -> Iterator[Path]:
    """A folder for the sockets, short enough for a socket's path (a long one is refused)."""
    folder = Path(tempfile.mkdtemp(prefix='kv-', dir='/tmp'))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def place_listens(path: Path, listed: Path, ctl: FakeCtl, unit: str) -> threading.Thread:
    """What systemd does for a place, here in a thread: the socket is there before the start, and the slot is
    the one connection's program. When the slot ends, the unit is no longer running."""
    path.unlink(missing_ok=True)  # a socket of an earlier start stays as a file
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listening.bind(str(path))
    listening.listen(1)

    def run() -> None:
        try:
            slot.accept(listening, listed)
        finally:
            ctl.running.discard(unit)
            listening.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def claude_that_says_back(tmp_path: Path) -> dict[str, str]:
    """The environment of a start: its claude says back what it hears."""
    bin = tmp_path / 'bin'
    bin.mkdir(exist_ok=True)
    (bin / 'claude').write_text('#!/bin/sh\nexec cat\n')
    (bin / 'claude').chmod(0o755)
    return {'PATH': f'{bin}:{os.environ["PATH"]}'}


def test_a_start_goes_over_the_place_and_the_words_come_back(tmp_path: Path, sockets: Path) -> None:
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    ctl = FakeCtl()
    units = slots.Units(lists=lists, sockets=sockets, places=3, ctl=ctl)
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')
    # The place's listing is written before its socket is used: the slot reads it at the start.
    seat = units.start(folder, tmp_path, ['claude'], claude_that_says_back(tmp_path), io.StringIO())

    assert ctl.started == ['kairos-session-1.service']
    assert (lists / '1' / slots.LISTED).read_text() == f'{folder}\n'  # the one folder it lists
    seat.stdin.write('hello\n')
    seat.stdin.flush()
    assert seat.stdout.readline() == 'hello\n'

    seat.stdin.close()  # the session is over: the slot ends, and so does the unit
    assert seat.wait(10) == 0
    assert units._free == {1, 2, 3}  # the place is free again


def test_a_place_is_taken_while_its_session_runs(tmp_path: Path, sockets: Path) -> None:
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    ctl = FakeCtl()
    units = slots.Units(lists=lists, sockets=sockets, places=1, ctl=ctl)
    env = claude_that_says_back(tmp_path)
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')
    first = units.start(folder, tmp_path, ['claude'], env, io.StringIO())

    with pytest.raises(Refused, match='in use'):
        units.start(folder, tmp_path, ['claude'], env, io.StringIO())  # no second start on a taken place

    first.stdin.close()
    first.wait(10)
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')
    again = units.start(folder, tmp_path, ['claude'], env, io.StringIO())  # the place is free: it starts
    again.stdin.close()
    again.wait(10)
    assert ctl.started == ['kairos-session-1.service', 'kairos-session-1.service']


def test_a_stop_is_the_units_stop_and_a_place_that_did_not_start_is_free(
    tmp_path: Path, sockets: Path
) -> None:
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    ctl = FakeCtl(start_code=1)  # systemd refuses to start the unit
    units = slots.Units(lists=lists, sockets=sockets, places=2, ctl=ctl)
    with pytest.raises(Refused, match='did not start'):
        units.start(folder, tmp_path, ['claude'], {}, io.StringIO())
    assert units._free == {1, 2}  # a place that did not start is free

    ctl.start_code = 0
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')
    seat = units.start(folder, tmp_path, ['claude'], claude_that_says_back(tmp_path), io.StringIO())
    seat.kill(signal.SIGTERM)  # the unit is stopped, as polkit allows; not signalled one process at a time
    assert ctl.stopped == ['kairos-session-1.service']
    seat.stdin.close()


def test_a_runner_that_names_a_session_user_starts_no_session(tmp_path: Path) -> None:
    """Naming a session user is not ready yet: the places are not all there, so no session starts while it is
    named, and the runner says so in one sentence. Without the name, sessions run as before."""
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    named = Runner(Config(**told, root=tmp_path / 'a', session_user='kairos-session'), known={})
    assert named.seats is None  # the places are not made from the name
    with pytest.raises(Refused, match='not ready yet'):
        named._open({'session': 'one'})  # the refusal comes before anything is read or started
    with pytest.raises(Refused, match='not ready yet'):
        named._look({'session': 'one'})
    assert named.running == {}
    assert run_mod.NOT_READY.endswith('.') and '. ' not in run_mod.NOT_READY  # one sentence
    assert Runner(Config(**told, root=tmp_path / 'b'), known={}).seats is None
