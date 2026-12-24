"""One fault in a loop of the runner is said and logged, and the loop goes on: a machine that reports is a
machine that takes work."""

import threading
from pathlib import Path

import httpx
import pytest
from conftest import until
from test_odd_answers import Quick, runner_with

from kairos.runner import command, run

TOO_MANY = OSError(24, 'Too many open files')


def test_the_loop_that_takes_work_goes_on_after_a_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def take(_: httpx.Request) -> httpx.Response:
        runner.over.set()
        return httpx.Response(200, json=[])

    runner = runner_with('http://hub', tmp_path, take)
    calls: list[int] = []

    def held() -> list[str]:
        calls.append(1)
        if len(calls) < 3:
            raise TOO_MANY
        return []

    monkeypatch.setattr(runner, '_commands_held', held)
    runner.work()
    told = capsys.readouterr()
    assert len(calls) == 3
    assert told.out.count('could not take work') == 1 and told.err.count('Too many open files') == 1


def test_a_job_whose_thread_could_not_start_is_done_when_it_is_offered_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = {'id': 'j', 'kind': 'see'}
    runner = runner_with('http://hub', tmp_path, lambda _: httpx.Response(200, json=[job]))
    done: list[str] = []

    def do(job: dict[str, str]) -> None:
        done.append(job['id'])
        runner.over.set()

    monkeypatch.setattr(runner, 'do', do)
    starts: list[int] = []
    real = threading.Thread.start

    def start(thread: threading.Thread) -> None:
        starts.append(1)
        if len(starts) == 1:
            raise RuntimeError("can't start new thread")
        real(thread)

    monkeypatch.setattr(threading.Thread, 'start', start)
    runner.over = Bounded()
    runner.work()
    assert done == ['j']


class Bounded(Quick):
    """Over by itself after a number of looks, so that a loop that never gets there ends too."""

    looks = 0

    def is_set(self) -> bool:
        self.looks += 1
        return super().is_set() or self.looks > 200


def test_a_fault_while_an_outcome_is_sent_again_does_not_end_the_sending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = runner_with('http://hub', tmp_path, lambda _: httpx.Response(200, json={}))
    folder = command.folder_of(runner.config.root, 'j')
    command.begin(folder)
    runner._jobs['j'] = {'error': '', 'result': {'outcome': 'success'}}
    calls: list[int] = []
    real = command.reported

    def reported(folder: Path) -> None:
        calls.append(1)
        if len(calls) < 3:
            raise TOO_MANY
        real(folder)

    monkeypatch.setattr(run, 'REPORT_PAUSE', 0.01)
    monkeypatch.setattr(command, 'reported', reported)
    runner._finished('j')
    until(lambda: not command.unreported(runner.config.root), 5)


def test_a_command_of_an_earlier_runner_is_handed_in_after_a_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = runner_with('http://hub', tmp_path, lambda _: httpx.Response(200, json={}))
    folder = command.folder_of(runner.config.root, 'j')
    command.begin(folder)
    calls: list[int] = []
    real = command.resume

    def resume(folder: Path) -> dict[str, str] | None:
        calls.append(1)
        if len(calls) == 1:
            raise TOO_MANY
        return real(folder)

    monkeypatch.setattr(command, 'resume', resume)
    runner._hand_in(folder)
    assert command.unreported(runner.config.root) == []
