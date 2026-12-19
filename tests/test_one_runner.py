"""One runner per root: a second one, while the first lives, starts nothing and ends nothing. Once the
first is gone, the next one sweeps as it always did."""

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor

import kairos.runner.hold as locks
from kairos.errors import Refused
from kairos.runner.hold import hold
from kairos.runner.run import Runner
from kairos.runner.session import PROGRAM
from kairos.runner.workspace import ONCE

# A stand-in for a session's program: it keeps the session's name in its command, as the sweep looks for it.
PROGRAM_CODE = 'import time; time.sleep(600)'
# A runner, as far as the lock goes: it holds the root and says so, then waits to be killed.
RUNNER_CODE = (
    'import sys, time; from pathlib import Path; from kairos.runner.hold import hold\n'
    'lock = hold(Path(sys.argv[1])); print("held", flush=True); time.sleep(600)'
)


# A runner that starts a session the way the runner does (session.Running, which calls Popen), and then
# only waits to be killed. Its session's program is the one that must not hold the root.
SESSION_RUNNER_CODE = '''
import sys, time
from pathlib import Path
from kairos.runner.agents import Order
from kairos.runner.hold import hold
from kairos.runner.session import Running


class Sleeps:
    """A session's agent, as far as its program goes: the program sleeps and says nothing."""

    def command(self, order):
        return [sys.executable, '-c', 'import time; time.sleep(600)']

    def environment(self, order):
        return {}

    def beside(self, order):
        return list

    def read(self, line):
        return None


root = Path(sys.argv[1])
lock = hold(root)
notes = root / 'sessions' / 'outlives'
notes.mkdir(parents=True)
order = Order('outlives', 'n', 'builder', 'text', root, notes, 'http://127.0.0.1:9', 'k', {}, {})
running = Running(Sleeps(), order, lambda *_: '')
print(running._process.pid, flush=True)
time.sleep(600)
'''


def planted(root: Path, session: str) -> subprocess.Popen[bytes]:
    """A program that a runner which is gone left at work for `session`."""
    notes = root / 'sessions' / session
    notes.mkdir(parents=True)
    program = subprocess.Popen([sys.executable, '-c', PROGRAM_CODE, session], start_new_session=True)
    (notes / PROGRAM).write_text(str(program.pid))
    return program


def stray_folder(root: Path, session: str) -> Path:
    folder = root / 'thing' / ONCE / session
    (folder / 'work').mkdir(parents=True)
    (folder / 'work' / 'notes.txt').write_text('left here\n')
    return folder


def alive(program: subprocess.Popen[bytes]) -> bool:
    return program.poll() is None


def test_a_second_runner_on_a_live_root_refuses_and_touches_nothing(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(locks, 'WAIT', 0.5)
    it = go()
    program = planted(it.root, 'left-by-a-runner')
    folder = stray_folder(it.root, 'left-by-a-runner')
    second = Runner(it.runner.config)  # the second one, on the same root
    refused: list[Refused] = []

    def start() -> None:
        try:
            second.run()
        except Refused as no:
            refused.append(no)

    thread = threading.Thread(target=start, daemon=True)
    thread.start()
    thread.join(20)
    try:
        assert not thread.is_alive(), 'the second runner went on: it is not refused'
        assert len(refused) == 1
        said = refused[0].said
        assert said.endswith('.') and '\n' not in said  # one sentence
        assert alive(program)
        assert (it.root / 'sessions' / 'left-by-a-runner' / PROGRAM).exists()
        assert (folder / 'work' / 'notes.txt').read_text() == 'left here\n'
        assert not it.runner.over.is_set()  # the first one goes on
    finally:
        second.over.set()
        thread.join(30)
        program.kill()
        program.wait()


def test_a_second_runner_waits_for_the_first_to_let_go_before_it_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / 'kairos'
    first = hold(root)
    threading.Timer(0.5, first.close).start()  # a restart: the old runner needs a moment to end

    second = hold(root, wait=10)  # goes on, as the old one has let go
    second.close()


def test_a_second_runner_refuses_after_its_wait(tmp_path: Path) -> None:
    root = tmp_path / 'kairos'
    first = hold(root)
    try:
        started = time.monotonic()
        with pytest.raises(Refused):
            hold(root, wait=0.5)
        assert 0.4 < time.monotonic() - started < 10
    finally:
        first.close()


def test_a_runner_killed_hard_lets_the_root_go_and_the_next_one_sweeps(
    go: Callable[..., Floor], tmp_path: Path
) -> None:
    root = tmp_path / 'kairos'
    gone = subprocess.Popen([sys.executable, '-c', RUNNER_CODE, str(root)], stdout=subprocess.PIPE, text=True)
    try:
        assert gone.stdout is not None and gone.stdout.readline() == 'held\n'
        with pytest.raises(Refused):
            hold(root, wait=0)
        gone.kill()  # the kernel lets go of what it held
        gone.wait()
    finally:
        if gone.poll() is None:
            gone.kill()

    program = planted(root, 'left-by-the-killed-one')
    folder = stray_folder(root, 'left-by-the-killed-one')
    try:
        go()  # a new runner on the same root: it holds it, sweeps, and only then reports
        assert program.wait(timeout=30) < 0  # ended by a signal, as the sweep does
        assert not folder.exists()
    finally:
        if program.poll() is None:
            program.kill()
            program.wait()


def test_a_program_that_outlives_the_runner_does_not_hold_the_root(tmp_path: Path) -> None:
    root = tmp_path / 'kairos'
    gone = subprocess.Popen(
        [sys.executable, '-c', SESSION_RUNNER_CODE, str(root)], stdout=subprocess.PIPE, text=True
    )
    assert gone.stdout is not None
    program = int(gone.stdout.readline())
    try:
        gone.kill()  # the runner dies, its program does not
        gone.wait()
        os.kill(program, 0)  # still there: it outlives the runner
        hold(root, wait=5).close()  # nothing of the program holds the root
    finally:
        subprocess.run(['kill', '-9', str(program)], check=False)


def test_a_wait_says_once_in_one_line_that_another_runner_holds_the_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / 'kairos'
    first = hold(root)
    try:
        with pytest.raises(Refused):
            hold(root, wait=0.5)
    finally:
        first.close()
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert 'another runner holds this folder' in lines[0].lower()
    assert '0.5 seconds' in lines[0]


def test_a_stop_request_during_the_wait_ends_it_at_once(tmp_path: Path) -> None:
    root = tmp_path / 'kairos'
    first = hold(root)
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    try:
        started = time.monotonic()
        with pytest.raises(Refused):
            hold(root, wait=30, stop=stop)
        assert time.monotonic() - started < 5  # not the 30 seconds of the wait
    finally:
        first.close()


@pytest.mark.skipif(os.geteuid() == 0, reason='root may write to any folder')
@pytest.mark.parametrize('mode', [0o555, 0o000], ids=['not writable', 'not readable'])
def test_a_root_that_cannot_be_written_or_read_refuses_with_one_sentence(tmp_path: Path, mode: int) -> None:
    root = tmp_path / 'kairos'
    root.mkdir()
    root.chmod(mode)
    try:
        with pytest.raises(Refused) as caught:
            hold(root, wait=0)
        said = caught.value.said
        assert said.endswith('.') and '\n' not in said  # one sentence, and no traceback
    finally:
        root.chmod(0o755)
