"""The tests' temporary folders: one folder for each run, in the temporary folder, gone when the run ends.

A run that is cut off (its process killed) leaves its folder behind, and the next run removes it. A run whose
process is still going is never touched. The runs that these tests start have a temporary folder of their own.
"""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path

import conftest
import pytest
from conftest import ROOT_NAME, run_folder, sheltered

TESTS = Path(__file__).parent
PRINT_RUN = 'import conftest; print(conftest.run_folder(), flush=True)'
# A run that stands still at the moment it takes its lock, until it is told to go on.
SLOW_START = """
import fcntl, tempfile
real = fcntl.flock
def slow(*args):
    print('starting', flush=True)
    input()
    real(*args)
fcntl.flock = slow
import conftest
tempfile.mkdtemp()  # what the first test does: it fails when the run's folder is gone
print(conftest.run_folder(), flush=True)
"""


@pytest.fixture
def temp() -> Generator[Path]:
    """A temporary folder for the runs a test starts, of its own and closed to others. In /tmp: one in this
    test's own folder is too long on a Mac, and the run started there would go to the shared one in /tmp."""
    folder = Path(os.path.realpath(tempfile.mkdtemp(prefix='kt', dir='/tmp')))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _start(code: str, temp: Path) -> subprocess.Popen[str]:
    """A Python process that imports the tests' own conftest, with `temp` as its temporary folder.
    The run of this test is not handed on to it: it makes a run of its own."""
    env = {key: value for key, value in os.environ.items() if key not in ('KAIROS_TESTS_RUN', 'TMPDIR')}
    env.update(TMPDIR=str(temp), PYTHONPATH=str(TESTS))
    return subprocess.Popen(
        [sys.executable, '-c', code], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )


def _run_of(process: subprocess.Popen[str]) -> Path:
    out, _ = process.communicate(timeout=300)
    assert process.returncode in (0, -signal.SIGKILL), out
    return Path(out.strip().splitlines()[-1])


def test_the_temporary_folder_of_the_tests_is_the_runs_folder(tmp_path: Path) -> None:
    run = run_folder()

    assert Path(tempfile.gettempdir()) == run
    assert os.environ['TMPDIR'] == str(run)
    assert run.parent.name == ROOT_NAME
    made = Path(tempfile.mkdtemp())  # with no folder given: in the run's folder, and not in the temporary one
    try:
        assert made.parent == run
    finally:
        shutil.rmtree(made, ignore_errors=True)


def test_a_shelter_leaves_nothing_behind_in_the_run_when_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / 'run'  # of its own: the tests beside this one make folders in the shared one
    run.mkdir()
    monkeypatch.setattr(conftest, 'run_folder', lambda: run)
    before = sorted(os.listdir(run))

    with sheltered(tmp_path / 'home'):
        assert len(os.listdir(run)) == len(before) + 1  # its own folder for tmux, while it lasts
    assert sorted(os.listdir(run)) == before

    with pytest.raises(RuntimeError), sheltered(tmp_path / 'home-two'):
        raise RuntimeError('cut off')
    assert sorted(os.listdir(run)) == before


def test_a_run_is_gone_when_its_process_ends(temp: Path) -> None:

    run = _run_of(_start(PRINT_RUN, temp))

    assert run.parent == temp / ROOT_NAME
    assert not run.exists()
    assert list((temp / ROOT_NAME).iterdir()) == []


def test_a_run_cut_off_is_removed_by_the_next_run(temp: Path) -> None:
    killed = 'import conftest, os, signal; print(conftest.run_folder(), flush=True)'
    cut_off = _run_of(_start(killed + '; os.kill(os.getpid(), signal.SIGKILL)', temp))
    assert cut_off.is_dir()  # left behind by a process that was killed

    _run_of(_start(PRINT_RUN, temp))

    assert not cut_off.exists()


def test_a_run_still_going_is_kept_by_another_run(temp: Path) -> None:
    going = _start('import conftest, time; print(conftest.run_folder(), flush=True); time.sleep(600)', temp)
    run = Path(going.stdout.readline().strip())  # it has made its run, and it is still going
    try:
        _run_of(_start(PRINT_RUN, temp))

        assert run.is_dir()
    finally:
        going.kill()
        going.wait(timeout=30)
    _run_of(_start(PRINT_RUN, temp))  # once its process is gone, the next run takes its folder away
    assert not run.exists()


def test_a_run_that_is_starting_keeps_its_folder_while_another_run_starts(temp: Path) -> None:
    starting = _start(SLOW_START, temp)
    try:
        assert starting.stdout.readline().strip() == 'starting'  # its folder is made, and not yet locked
        (folder,) = (temp / ROOT_NAME).iterdir()

        _run_of(_start(PRINT_RUN, temp))

        assert folder.is_dir()
        out, _ = starting.communicate('go on\n', timeout=300)
        assert starting.returncode == 0
        assert Path(out.strip()) == folder
    finally:
        starting.kill()
        starting.wait(timeout=30)


@pytest.mark.parametrize('step', [(os, 'open'), (fcntl, 'flock')], ids=['before-open', 'before-lock'])
def test_a_folder_that_goes_away_while_a_run_looks_at_it_does_not_stop_that_run(
    step: tuple[object, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its own run ended, or another run that starts removed it first."""
    gone = tmp_path / 'rgone'
    gone.mkdir()
    (gone / 'lock').touch()
    module, name = step
    real = getattr(module, name)

    def goes_away_first(*args: object) -> object:
        monkeypatch.setattr(module, name, real)
        shutil.rmtree(gone)
        return real(*args)

    monkeypatch.setattr(module, name, goes_away_first)
    conftest._ends_cut_off_runs(tmp_path)

    assert not gone.exists()
