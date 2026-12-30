"""`make check` (KAI-361): one whole check at a time on a machine, short output, and how long it took.

Each test runs the real scripts/check.py in a folder of its own, with a stand-in for `uv` and `node`: no
linter and no test of Kairos runs in it. The home folder is the test's, and so is the lock.
"""

import contextlib
import os
import runpy
import select
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from collections.abc import Generator
from pathlib import Path

import conftest
import pytest
from chrome import PATIENT
from conftest import SECOND_WAYS, until

TOP = Path(__file__).resolve().parent.parent
# What each step does is in a file named after its program; without one it passes and says nothing.
UV = """#!/bin/sh
echo "$@" >> "$CHECK_LOG"
for name in pytest coverage pyrefly; do
  case " $* " in *" $name "*) if [ -f "$CHECK_DOES/$name" ]; then . "$CHECK_DOES/$name"; fi;; esac
done
"""
PASSES = (
    'echo "..... [100%]"; echo "SKIPPED [1] tests/test_a.py:3: no uv here"; '
    'echo "7 passed, 1 skipped in 3.21s"'
)


NODE = """#!/bin/sh
if [ -f "$CHECK_DOES/node" ]; then . "$CHECK_DOES/node"; fi
"""


class Checkout:
    """A folder with the real script, and stand-ins for what it calls."""

    def __init__(self, folder: Path) -> None:
        self.root, self.does, self.log = folder / 'checkout', folder / 'does', folder / 'calls.log'
        (self.root / 'scripts').mkdir(parents=True)
        shutil.copy(TOP / 'scripts' / 'check.py', self.root / 'scripts')
        js = self.root / 'src' / 'kairos' / 'web' / 'js'
        js.mkdir(parents=True)
        (js / 'a.js').write_text('')
        self.does.mkdir()
        programs = folder / 'programs'
        programs.mkdir()
        for name, text in (('uv', UV), ('node', NODE)):
            (programs / name).write_text(text)
            (programs / name).chmod(0o755)
        self.env = {
            **os.environ,
            'PATH': f'{programs}:{os.environ["PATH"]}',
            'CHECK_LOG': str(self.log),
            'CHECK_DOES': str(self.does),
        }
        self.started: list[subprocess.Popen[str]] = []
        self.does_in('pytest', PASSES)
        self.does_in('coverage', 'echo "TOTAL   100   7   93%"')

    def does_in(self, program: str, script: str) -> None:
        (self.does / program).write_text(script + '\n')

    def waits_at_most(self, seconds: int) -> None:
        """The limit of a step's wait, made short in this copy of the script."""
        script, limit = self.root / 'scripts' / 'check.py', 'LONGEST_WAIT = 35 * 60'
        text = script.read_text()
        assert limit in text
        script.write_text(text.replace(limit, f'LONGEST_WAIT = {seconds}'))

    def start(self) -> subprocess.Popen[str]:
        one = subprocess.Popen(
            [sys.executable, 'scripts/check.py'],
            cwd=self.root,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        self.started.append(one)
        return one

    def end(self) -> None:
        """Ends every check that was started, with its steps: none is left when a test fails."""
        for one in self.started:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(one.pid, signal.SIGKILL)
            one.wait(timeout=30)
            if one.stdout is not None:
                one.stdout.close()

    def check(self) -> tuple[int, str]:
        going = self.start()
        said, _ = going.communicate(timeout=60)
        return going.returncode, said


@pytest.fixture
def checkout(tmp_path: Path) -> Generator[Checkout]:
    one = Checkout(tmp_path)
    yield one
    one.end()


def _first_line(check: subprocess.Popen[str]) -> str:
    """The first line it says. One that says nothing fails the test: it would wait for ever."""
    assert check.stdout is not None
    assert select.select([check.stdout], [], [], PATIENT)[0], 'It says nothing: not that it waits, either.'
    return check.stdout.readline()


def _whole(said: str) -> str:
    """What the file holds that the last line names."""
    return Path(said.strip().splitlines()[-1].split('All it said: ')[1]).read_text()


def test_a_check_that_passes_says_little_and_how_long_it_took(checkout: Checkout) -> None:
    status, said = checkout.check()
    assert status == 0, said
    lines = said.splitlines()
    assert lines[:3] == [
        'tests: 7 passed, 1 skipped in 3.21s',
        '  SKIPPED [1] tests/test_a.py:3: no uv here',
        'coverage: TOTAL 100 7 93%',
    ]
    assert lines[3].startswith('make check passed in 0 min 0') and len(lines) == 4
    assert '..... [100%]' in _whole(said)
    calls = checkout.log.read_text()
    for step in (
        'ruff format --check',
        'ruff check',
        'pyrefly check src',
        'lint-imports',
        'pytest',
        'coverage',
    ):
        assert step in calls, step


def test_a_failed_test_is_named_with_its_whole_reason(checkout: Checkout) -> None:
    reason = 'no Chromium that starts here: ' + 'x' * 200
    checkout.does_in(
        'pytest',
        f'echo "a lot of text"; echo "E   Failed: {reason}"; echo "FAILED tests/test_a.py::test_b - Fai..."; '
        'echo "1 failed, 6 passed in 3s"; exit 1',
    )
    status, said = checkout.check()
    assert status == 1
    assert 'tests failed:\n  FAILED tests/test_a.py::test_b' in said and reason in said
    assert '1 failed, 6 passed in 3s' in said and 'make check FAILED in' in said
    assert 'a lot of text' not in said and 'a lot of text' in _whole(said)


def test_the_real_pytest_names_what_failed_the_way_the_check_reads_it(tmp_path: Path) -> None:
    """With the options of pyproject.toml: without them pytest lists no failure, nor can the check."""
    options = tomllib.loads((TOP / 'pyproject.toml').read_text())['tool']['pytest']['ini_options']['addopts']
    shown = next(word for word in options.split() if word.startswith('-r'))
    (tmp_path / 'test_one.py').write_text("def test_it():\n    raise ValueError('it is blue')\n")
    pytest_ = [sys.executable, '-m', 'pytest', '-q', shown, '-p', 'no:cacheprovider', 'test_one.py']
    done = subprocess.run(pytest_, cwd=tmp_path, capture_output=True, text=True)
    lines = runpy.run_path(str(TOP / 'scripts' / 'check.py'))['_what_failed'](done.stdout)
    assert lines[0].startswith('FAILED test_one.py::test_it')
    assert 'E       ValueError: it is blue' in lines and '1 failed in' in lines[-1]


def test_a_quick_step_that_fails_stops_before_the_tests(checkout: Checkout) -> None:
    checkout.does_in('pyrefly', 'echo "a type is wrong"; exit 1')
    status, said = checkout.check()
    assert status == 1 and 'types failed:\n  a type is wrong' in said
    assert 'pytest' not in checkout.log.read_text()


def test_a_mistake_in_a_file_of_the_page_fails(checkout: Checkout) -> None:
    checkout.does_in('node', 'echo "SyntaxError: Unexpected token"; exit 1')
    status, said = checkout.check()
    assert status == 1 and 'the page failed:' in said and 'SyntaxError: Unexpected token' in said


def test_a_merge_mark_in_the_page_fails(checkout: Checkout) -> None:
    (checkout.root / 'src' / 'kairos' / 'web' / 'js' / 'a.js').write_text('<<<<<<< HEAD\n')
    status, said = checkout.check()
    assert status == 1 and 'clash marks failed:' in said and 'a.js:1:<<<<<<< HEAD' in said


def test_under_the_coverage_floor_the_check_fails(checkout: Checkout) -> None:
    checkout.does_in('coverage', 'echo "Coverage failure: total of 90 is less than fail-under=91"; exit 2')
    status, said = checkout.check()
    assert status == 1 and 'fail-under=91' in said


def test_a_second_check_waits_for_the_first(checkout: Checkout) -> None:
    gate = checkout.does / 'go'
    checkout.does_in(
        'pytest', f'echo began >> "$CHECK_LOG"; until [ -f {gate} ]; do sleep 0.05; done; {PASSES}'
    )
    first = checkout.start()
    until(lambda: checkout.log.exists() and 'began' in checkout.log.read_text())
    second = checkout.start()
    waits = _first_line(second)
    assert waits.startswith(f'Another check runs on this machine (in {checkout.root}, since ')
    assert checkout.log.read_text().count('began') == 1
    gate.touch()
    assert 'make check passed' in first.communicate(timeout=60)[0]
    said = second.communicate(timeout=60)[0]
    assert second.returncode == 0 and 'make check passed' in said
    assert checkout.log.read_text().count('began') == 2


def test_the_tests_of_a_check_that_was_killed_still_hold_the_next_one(checkout: Checkout) -> None:
    gate = checkout.does / 'go'
    checkout.does_in(
        'pytest', f'echo began >> "$CHECK_LOG"; until [ -f {gate} ]; do sleep 0.05; done; {PASSES}'
    )
    first = checkout.start()
    until(lambda: checkout.log.exists() and 'began' in checkout.log.read_text())
    os.kill(first.pid, signal.SIGKILL)  # the script alone: its tests go on
    first.wait(timeout=30)
    second = checkout.start()
    assert _first_line(second).startswith('Another check runs on this machine')
    time.sleep(0.2)
    assert checkout.log.read_text().count('began') == 1
    gate.touch()
    assert second.communicate(timeout=60) and second.returncode == 0


def test_a_step_gives_up_its_wait_before_its_time_limit(checkout: Checkout) -> None:
    """A step that is broken off counts as failed, and its ticket is sent back for the checks of others."""
    checkout.waits_at_most(1)
    gate, result = checkout.does / 'go', checkout.root / 'result'
    checkout.does_in(
        'pytest', f'echo began >> "$CHECK_LOG"; until [ -f {gate} ]; do sleep 0.05; done; {PASSES}'
    )
    by_hand = checkout.start()
    until(lambda: checkout.log.exists() and 'began' in checkout.log.read_text())
    waits_on = checkout.start()  # nobody set it a limit
    _first_line(waits_on)
    result.write_text('')
    checkout.env['KAIROS_RESULT'] = str(result)
    status, said = checkout.check()
    assert status == 1 and 'make check did not run: it waited 0 min 01 s for other checks.' in said
    assert result.read_text() == 'retry'
    assert waits_on.poll() is None
    gate.touch()
    for one in (by_hand, waits_on):
        assert 'make check passed' in one.communicate(timeout=60)[0]


def test_a_step_that_got_its_turn_is_not_ended_by_its_wait(checkout: Checkout) -> None:
    checkout.waits_at_most(3)
    gate, result = checkout.does / 'go', checkout.root / 'result'
    checkout.env['KAIROS_RESULT'] = str(result)
    # The first waits for the gate; the second, once it has its turn, takes longer than a wait may.
    checkout.does_in(
        'pytest',
        f'echo began >> "$CHECK_LOG"; if [ -f {gate} ]; then sleep 4; fi; '
        f'until [ -f {gate} ]; do sleep 0.05; done; {PASSES}',
    )
    first = checkout.start()
    until(lambda: checkout.log.exists() and 'began' in checkout.log.read_text())
    second = checkout.start()
    _first_line(second)
    gate.touch()
    assert 'make check passed' in first.communicate(timeout=60)[0]
    assert 'make check passed' in second.communicate(timeout=60)[0] and not result.exists()


def test_a_real_run_has_the_workers_that_were_asked_for() -> None:
    """With the options of pyproject.toml and nothing beside them: a fixed number there would leave the
    function below without a use."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PYTEST_', 'COV_'))}
    one = 'tests/test_check.py::test_the_workers_follow_the_machine'
    for workers in ('2', '3'):
        done = subprocess.run(
            [sys.executable, '-m', 'pytest', '-vv', '--no-cov', '-p', 'no:cacheprovider', one],
            cwd=TOP, env={**env, 'KAIROS_TEST_WORKERS': workers}, capture_output=True, text=True, timeout=300,
        )  # fmt: skip
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
        assert f'{workers} workers [' in done.stdout, done.stdout[-2000:]


def test_the_workers_are_what_is_said_from_outside(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('KAIROS_TEST_WORKERS', '3')
    assert conftest.pytest_xdist_auto_num_workers() == 3
    for wrong in ('0', 'many', '-1'):
        monkeypatch.setenv('KAIROS_TEST_WORKERS', wrong)
        with pytest.raises(pytest.UsageError, match='KAIROS_TEST_WORKERS'):
            conftest.pytest_xdist_auto_num_workers()


@pytest.mark.parametrize(('cores', 'workers'), [(1, 1), (4, 4), (18, 16)])
def test_the_workers_follow_the_machine(monkeypatch: pytest.MonkeyPatch, cores: int, workers: int) -> None:
    monkeypatch.delenv('KAIROS_TEST_WORKERS', raising=False)
    monkeypatch.setattr(os, 'sched_getaffinity', lambda _: set(range(cores)), raising=False)
    assert conftest.pytest_xdist_auto_num_workers() == workers


def test_no_slow_second_way_helps_a_test_that_waits() -> None:
    """The waits of the tests are long, for a busy machine. What Kairos does again by itself after a while
    must come later than that, or a test passes whose quick way is broken."""
    for module, name in SECOND_WAYS:
        assert getattr(module, name) > 10 * PATIENT, name
