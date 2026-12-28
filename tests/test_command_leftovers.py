"""What a command leaves (KAI-315): the programs it left in the background and its checkout go, whether the
runner that started it or a later one waited for it. A program that only has its number is never touched."""

import json
import os
import signal
import subprocess
import time
from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
from conftest import until
from test_command_runner import ENVIRONMENT
from test_odd_answers import runner_with

from kairos.runner import command
from kairos.runner.run import Runner

SPEC = {'job': 'j', 'commit': '', 'minutes': 1}


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def number(file: Path) -> int:
    return int(until(lambda: file.exists() and file.read_text().strip()))


@pytest.fixture
def other() -> Generator[subprocess.Popen[bytes]]:
    """A program that has nothing to do with Kairos, in a group of its own."""
    one = subprocess.Popen(['sleep', '60'], start_new_session=True)
    yield one
    if one.poll() is None:
        one.kill()
    one.wait()


@pytest.fixture
def runner(tmp_path: Path) -> Runner:
    return runner_with('http://hub', tmp_path, lambda _: httpx.Response(200, json={}))


@pytest.mark.parametrize('until_when', [-5, 0.7])
def test_a_program_that_has_the_number_of_a_command_by_now_is_left_alone(
    tmp_path: Path, other: subprocess.Popen[bytes], until_when: float
) -> None:
    folder = command.folder_of(tmp_path, 'j')
    command.begin(folder)
    meta = {**SPEC, 'pid': other.pid, 'until': time.time() + until_when}
    (folder / 'meta.json').write_text(json.dumps(meta))
    result = command.resume(folder)
    assert result and result['outcome'] == 'could not run'
    assert other.poll() is None


def test_a_resumed_command_past_its_limit_is_stopped_with_what_it_started(tmp_path: Path) -> None:
    folder = command.folder_of(tmp_path, 'j')
    script = f'sleep 60 & echo $! > {tmp_path}/kid; sleep 60'
    proc = command.start(folder, tmp_path, {**SPEC, 'command': script}, ENVIRONMENT)
    kid = number(tmp_path / 'kid')
    meta = json.loads((folder / 'meta.json').read_text())
    (folder / 'meta.json').write_text(json.dumps({**meta, 'until': time.time() - 1}))
    result = command.resume(folder)
    assert result and 'time limit' in result['sentence']
    assert proc.wait(5) == -signal.SIGKILL
    until(lambda: not alive(kid), 30)


@pytest.mark.parametrize('resumed', [False, True])
def test_what_a_command_left_in_the_background_ends_with_it(tmp_path: Path, resumed: bool) -> None:
    folder = command.folder_of(tmp_path, 'j')
    script = f'sleep 60 & echo $! > {tmp_path}/kid; echo done; exit 3'
    proc = command.start(folder, tmp_path, {**SPEC, 'command': script}, ENVIRONMENT)
    kid = number(tmp_path / 'kid')
    try:
        result = command.resume(folder) if resumed else command.wait(folder, proc)
        assert result and result['sentence'] == 'The command exited with code 3.'
        assert result['output'] == 'done\n'
        until(lambda: not alive(kid), 30)
    finally:
        if alive(kid):
            os.kill(kid, signal.SIGKILL)
        proc.wait(5)


def test_what_a_command_that_was_killed_left_ends_too(tmp_path: Path) -> None:
    folder = command.folder_of(tmp_path, 'j')
    script = f'sleep 60 & echo $! > {tmp_path}/kid; sleep 60'
    proc = command.start(folder, tmp_path, {**SPEC, 'command': script}, ENVIRONMENT)
    kid = number(tmp_path / 'kid')
    os.kill(proc.pid, signal.SIGKILL)  # the shell alone: no exit code is written
    try:
        assert command.wait(folder, proc)['outcome'] == 'could not run'
        until(lambda: not alive(kid), 30)
    finally:
        if alive(kid):
            os.kill(kid, signal.SIGKILL)


def test_the_checkout_of_a_resumed_command_is_removed(runner: Runner, repo: Path) -> None:
    root = runner.config.root
    checkout = runner.spaces.for_once('thing', str(repo), 'main', command.PREFIX + 'j')
    git_folder = root / 'thing' / 'once-git' / (command.PREFIX + 'j')
    folder = command.folder_of(root, 'j')
    command.begin(folder)
    proc = command.start(folder, checkout, {**SPEC, 'command': 'sleep 0.5; ls'}, ENVIRONMENT)
    assert git_folder.exists()
    runner._sweep()
    assert checkout.exists()  # at work: it is found again
    runner._hand_in(folder)
    proc.wait(5)
    assert json.loads((folder / 'outcome.json').read_text())['output'] == 'README.md\n'
    assert not checkout.exists() and not git_folder.exists()


def test_the_checkout_of_a_command_that_was_handed_in_goes_at_the_next_start(
    runner: Runner, repo: Path
) -> None:
    checkout = runner.spaces.for_once('thing', str(repo), 'main', command.PREFIX + 'j')
    folder = command.folder_of(runner.config.root, 'j')
    command.begin(folder)
    command.reported(folder)
    runner._sweep()
    assert not checkout.exists()
