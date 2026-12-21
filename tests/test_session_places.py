"""The runner's places of a session user (KAI-227), tested without systemd: a place is taken for a start, its
unit is started, the start goes over the place's socket to the slot, the words come back, and the place is
free again once its session has ended. Systemd's calls are a fake that says what they did.
"""

import io
import os
import pwd
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from kairos.errors import Refused
from kairos.runner import run as run_mod
from kairos.runner import slot, slots
from kairos.runner.agents.claude_cloud import ClaudeCloud
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.runner.slots import Stand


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

    def installed(self, unit: str) -> bool:
        return True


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


def claude_that_says_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, says: str = 'exec cat'
) -> dict[str, str]:
    """A claude of the place, found on the place's own path (this process's here), which runs `says`. A
    start's environment is given no path of its own: the slot does not take one from the runner."""
    bin = tmp_path / 'bin'
    bin.mkdir(exist_ok=True)
    (bin / 'claude').write_text(f'#!/bin/sh\n{says}\n')
    (bin / 'claude').chmod(0o755)
    monkeypatch.setenv('PATH', f'{bin}:{os.environ["PATH"]}')
    return {}


def test_a_start_goes_over_the_place_and_the_words_come_back(
    tmp_path: Path, sockets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    ctl = FakeCtl()
    units = slots.Units(lists=lists, sockets=sockets, places=3, ctl=ctl)
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')
    # The place's listing is written before its socket is used: the slot reads it at the start.
    seat = units.start(
        folder, tmp_path, ['claude'], claude_that_says_back(tmp_path, monkeypatch), io.StringIO()
    )

    assert ctl.started == ['kairos-session-1.service']
    assert (lists / '1' / slots.LISTED).read_text() == f'{folder}\n'  # the one folder it lists
    seat.stdin.write('hello\n')
    seat.stdin.flush()
    assert seat.stdout.readline() == 'hello\n'

    seat.stdin.close()  # the session is over: the slot ends, and so does the unit
    assert seat.wait(10) == 0
    assert units._free == {1, 2, 3}  # the place is free again


def test_a_place_is_taken_while_its_session_runs(
    tmp_path: Path, sockets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    ctl = FakeCtl()
    units = slots.Units(lists=lists, sockets=sockets, places=1, ctl=ctl)
    env = claude_that_says_back(tmp_path, monkeypatch)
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
    tmp_path: Path, sockets: Path, monkeypatch: pytest.MonkeyPatch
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
    seat = units.start(
        folder, tmp_path, ['claude'], claude_that_says_back(tmp_path, monkeypatch), io.StringIO()
    )
    seat.kill(signal.SIGTERM)  # the unit is stopped, as polkit allows; not signalled one process at a time
    assert ctl.stopped == ['kairos-session-1.service']
    seat.stdin.close()


def one_sentence(text: str) -> bool:
    """A sentence in plain words: it ends with its full stop, and no full stop ends another in it."""
    return text.endswith('.') and '. ' not in text


def test_a_look_at_claude_goes_over_a_place_and_says_what_it_prints(
    tmp_path: Path, sockets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner's looks at Claude (version, sign-in, plan) are asked as the session user: in a place."""
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    env = claude_that_says_back(tmp_path, monkeypatch, says='echo "2.1.0 (Claude Code)"')
    ctl = FakeCtl()
    units = slots.Units(lists=lists, sockets=sockets, places=1, ctl=ctl)
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')

    said = units.probe(folder, ['claude', '--version'], env, 10)

    assert said == '2.1.0 (Claude Code)\n'
    assert ctl.started == ['kairos-session-1.service']
    assert units._free == {1}  # the place is free again once the look is over


def test_a_look_that_does_not_end_in_time_says_nothing(
    tmp_path: Path, sockets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lists, folder = tmp_path / 'lists', tmp_path / 'folder'
    folder.mkdir()
    env = claude_that_says_back(tmp_path, monkeypatch, says='sleep 5; echo late')
    ctl = FakeCtl()
    units = slots.Units(lists=lists, sockets=sockets, places=1, ctl=ctl)
    place_listens(slots.socket_path(1, sockets), lists / '1' / slots.LISTED, ctl, 'kairos-session-1.service')
    assert units.probe(folder, ['claude', '--version'], env, 1) == ''
    assert units._free == {1}


def test_a_report_does_not_wait_for_a_place_to_look_at_claude(tmp_path: Path, sockets: Path) -> None:
    """With every place taken by sessions, a look that is not patient says nothing at once: the report that
    asks it must not wait. A patient look (the plan's) waits for a free place, or says nothing."""
    folder = tmp_path / 'folder'
    folder.mkdir()
    units = slots.Units(lists=tmp_path / 'lists', sockets=sockets, places=1, ctl=FakeCtl())
    units._free.clear()  # the one place is taken by a session
    started = time.monotonic()
    assert units.probe(folder, ['claude', '--version'], {}, 1, patient=False) == ''
    assert time.monotonic() - started < 5


def test_a_look_in_a_scope_of_this_user_says_what_it_prints(
    stand: Stand, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / 'folder'
    folder.mkdir()
    env = claude_that_says_back(tmp_path, monkeypatch, says='echo "2.1.0 (Claude Code)"')
    assert stand.probe(folder, ['claude', '--version'], env, 30) == '2.1.0 (Claude Code)\n'


def test_the_places_are_the_ones_systemd_knows_and_the_first_missing_ends_them() -> None:
    class Some(FakeCtl):
        def installed(self, unit: str) -> bool:
            return unit != 'kairos-session-2.socket'  # place 2 has no socket: 3 is not used either

    assert slots.installed_places(3, Some()) == [1]
    assert slots.installed_places(3, FakeCtl()) == [1, 2, 3]
    assert slots.installed_places(1, FakeCtl()) == [1]


def test_fewer_places_than_the_room_is_said_in_one_sentence() -> None:
    assert run_mod.few_places(3, 3) == ''
    assert run_mod.few_places(3, 4) == ''
    for places in (0, 1, 2):
        line = run_mod.few_places(3, places)
        assert 'room for 3 sessions' in line and f'{places} ' in line
        assert one_sentence(line), line
    assert one_sentence(run_mod.NO_PLACES) and one_sentence(run_mod.CLOUD_REFUSED)


def test_a_machine_without_a_session_user_has_no_places(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    assert run_mod.places_of(Config(**told, root=tmp_path)) == (None, None)


def test_a_session_user_that_is_no_user_here_is_said_in_a_sentence(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    with pytest.raises(Refused, match='kairos-no-such-user-259') as no:
        run_mod.places_of(Config(**told, root=tmp_path, session_user='kairos-no-such-user-259'))
    assert one_sentence(no.value.said)


def test_a_session_user_gives_its_places_and_its_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(run_mod.slots, 'installed_places', lambda room, ctl=None: [1, 2])
    seats, group = run_mod.places_of(Config(**told, root=tmp_path, session_user=me.pw_name, room=3))
    assert isinstance(seats, slots.Units) and seats.count == 2  # what systemd knows, as far as the room
    assert group == me.pw_gid  # the group the session user shares with this runner


class Seats:
    """Places for a test: each look at Claude is written down, and answers the version."""

    def __init__(self) -> None:
        self.asked: list[tuple[Path, list[str], float]] = []
        self.patience: list[bool] = []  # whether each look was willing to wait for a place

    def probe(
        self, folder: Path, command: list[str], env: dict[str, str], wait: float, patient: bool = True
    ) -> str:
        self.asked.append((folder, command, wait))
        self.patience.append(patient)
        return '2.1.0 (Claude Code)\n'

    def start(self, *args: object) -> None:
        raise AssertionError('a look is not a start')


def test_a_look_at_claude_is_asked_in_a_place_with_the_runners_folder(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    seats = Seats()
    runner = Runner(
        Config(**told, root=tmp_path / 'kairos', session_user='kairos-session'),
        known={'claude-code': ClaudeCode()},
        seats=seats,  # type: ignore[arg-type]
        group=os.getgid(),
    )
    look = runner._asking({'PATH': '/x'})
    assert look is not None
    assert look('claude', '--version') == '2.1.0 (Claude Code)'  # what the runner's looks take: stripped
    assert seats.asked == [(tmp_path / 'kairos' / 'probe', ['claude', '--version'], 20)]
    assert (tmp_path / 'kairos' / 'probe').is_dir()
    assert ClaudeCode().state({}, look)['version'] == '2.1.0 (Claude Code)'


def test_a_machine_without_a_session_user_asks_its_own_looks(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    runner = Runner(Config(**told, root=tmp_path), known={'claude-code': ClaudeCode()})
    assert runner._asking({}) is None  # ClaudeCode asks as this runner's own user


def test_a_place_less_session_user_refuses_a_start_in_one_sentence(tmp_path: Path) -> None:
    # The places' sentences come once sessions start in places (step 2): here the places are the test's own.
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    runner = Runner(
        Config(**told, root=tmp_path / 'a'),
        known={'claude-code': ClaudeCode()},
        seats=slots.Units(places=0, ctl=FakeCtl()),
        group=os.getgid(),
    )
    with pytest.raises(Refused) as no:
        runner._open({'session': 'one', 'agent': 'claude-code'})
    assert no.value.said == run_mod.NO_PLACES
    assert runner.running == {}


def test_a_cloud_session_is_refused_in_one_sentence_on_a_machine_with_a_session_user(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    # The places' sentences come once sessions start in places (step 2): here the places are the test's own.
    runner = Runner(
        Config(
            **told,
            root=tmp_path / 'a',
            agents=('claude-code', 'claude-cloud'),
        ),
        known={'claude-code': ClaudeCode(), 'claude-cloud': ClaudeCloud()},
        seats=slots.Units(places=1, ctl=FakeCtl()),
        group=os.getgid(),
    )
    assert 'claude-cloud' not in runner.agents  # it is not offered on this machine
    with pytest.raises(Refused) as no:
        runner._open({'session': 'one', 'agent': 'claude-cloud'})
    assert no.value.said == run_mod.CLOUD_REFUSED
    assert one_sentence(run_mod.CLOUD_REFUSED)
    assert run_mod.CLOUD_REFUSED in runner._said_of_places()  # and said at the start, too


def test_the_runner_says_as_whom_its_sessions_run_and_how_many_places_it_has(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    owner = Runner(Config(**told, root=tmp_path / 'a'), known={})
    assert owner.about()['run_as'] == 'owner'
    assert owner.about()['room'] == 3
    named = Runner(
        Config(**told, root=tmp_path / 'b', session_user='kairos-session', room=3),
        known={},
        seats=slots.Units(places=2, ctl=FakeCtl()),
        group=os.getgid(),
    )
    assert named.about()['run_as'] == 'session_user'
    assert named.about()['room'] == 2  # fewer places than the room: the hub hands out no more than there are
    assert named._said_of_places() == [run_mod.few_places(3, 2)]


def test_the_report_asks_claude_for_its_sessions_without_waiting_for_a_place(tmp_path: Path) -> None:
    """The report of sessions asks `claude agents` in a place, but never waits there: a report is not held up
    by sessions that have every place. The plan's looks wait (see the test above)."""
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    seats = Seats()

    class Lists(ClaudeCode):
        def others(self, environment: dict[str, str], ask: object = None) -> list:
            assert ask is not None
            ask('claude', 'agents', '--json')  # what the look answers does not matter here
            return []

    runner = Runner(
        Config(**told, root=tmp_path / 'kairos', session_user='kairos-session'),
        known={'claude-code': Lists()},
        seats=seats,  # type: ignore[arg-type]
        group=os.getgid(),
    )
    assert runner._others() == []
    assert seats.patience == [False]
