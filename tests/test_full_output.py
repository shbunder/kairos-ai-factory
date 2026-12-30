"""A runner whose output takes no more text goes on with its work, and ends when it is asked to. The runner is
the real program, and its output a pipe or a terminal that is full and that nobody reads."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from conftest import until
from test_odd_answers import runner_with

from kairos import projects, tickets_write
from kairos.floor import machines, sessions, shared
from kairos.runner import command
from kairos.runner.output import KEPT, Output
from kairos.runner.run import Runner
from kairos.store import Row, Store
from kairos.who import OWNER, make_key

ENDS = 30.0  # seconds a runner gets to end here: a busy machine is slow, and one that stands still never does


@contextmanager
def full(kind: str) -> Generator[tuple[int, int]]:
    """The two ends of a pipe or terminal that takes no more: the one to read, and the one to write to."""
    read, write = os.openpty() if kind == 'terminal' else os.pipe()
    try:
        fill(write)
        yield read, write
    finally:
        os.close(read)
        os.close(write)


def fill(write: int) -> None:
    os.set_blocking(write, False)
    for size in (1024, 1):  # to the last byte
        while True:
            try:
                os.write(write, b'x' * size)
            except BlockingIOError:
                break
    os.set_blocking(write, True)


@pytest.fixture
def begin(
    store: Store, address: str, repo: Path, tmp_path: Path, fake: Path
) -> Generator[Callable[[int], subprocess.Popen[bytes]]]:
    projects.create(store, OWNER, 'thing', 'Thing', '', str(repo), {'prefix': 'T'})
    begun: list[subprocess.Popen[bytes]] = []

    def start(output: int) -> subprocess.Popen[bytes]:
        told = {
            'address': address,
            'key': make_key(store, 'machine', 'box'),
            'repos': [str(repo).lower().removesuffix('.git')],
            'root': str(tmp_path / 'kairos'),
            'pass_env': [name for name in os.environ if name.startswith('FAKE_')],
        }
        path = tmp_path / 'runner.toml'
        path.write_text(''.join(f'{name} = {json.dumps(value)}\n' for name, value in told.items()))
        one = subprocess.Popen(
            [sys.executable, '-m', 'kairos.cli', 'runner'],
            stdin=subprocess.DEVNULL, stdout=output, stderr=output, start_new_session=True,
            env={**os.environ, 'KAIROS_RUNNER': str(path)},
        )  # fmt: skip
        begun.append(one)
        return one

    yield start
    for one in begun:
        if one.poll() is None:
            one.kill()
        one.wait()


@pytest.mark.usefixtures('asked_before')
@pytest.mark.parametrize('kind', ['pipe', 'terminal'])
def test_a_runner_whose_output_is_full_reports_and_does_its_work(
    kind: str, store: Store, begin: Callable[[int], subprocess.Popen[bytes]]
) -> None:
    with full(kind) as (_, write):
        runner = begin(write)
        until(lambda: any(m['on'] and m['report'].get('setup') for m in machines.machines(store)))
        tickets_write.add(store, OWNER, 'thing', 'Make it blue', key='T-1', done_when='It is blue.')
        id = sessions.start(store, OWNER, 'thing', 'T-1')['id']
        one: Row = until(lambda: (it := shared.session(store, id))['state'] == 'ended' and it)
        assert 'Make it blue' in one['said']
        runner.send_signal(signal.SIGTERM)
        assert runner.wait(ENDS) == 0


@pytest.mark.parametrize('kind', ['pipe', 'terminal'])
@pytest.mark.parametrize('how', [signal.SIGINT, signal.SIGTERM])
def test_a_runner_whose_output_is_full_ends_when_it_is_asked_to(
    kind: str, how: signal.Signals, store: Store, begin: Callable[[int], subprocess.Popen[bytes]]
) -> None:
    with full(kind) as (_, write):
        runner = begin(write)
        until(lambda: any(m['on'] for m in machines.machines(store)))  # it said hello, and has words
        runner.send_signal(how)
        assert runner.wait(ENDS) == 0


def test_a_refusal_is_said_and_is_the_exit(tmp_path: Path) -> None:
    """The last words of a runner that does not start go out before the program ends."""
    done = subprocess.run(
        [sys.executable, '-m', 'kairos.cli', 'runner'], capture_output=True, text=True, timeout=60,
        env={**os.environ, 'KAIROS_RUNNER': str(tmp_path / 'none.toml')},
    )  # fmt: skip
    assert done.returncode == 1
    assert done.stderr.startswith('This machine has not joined a factory') and done.stderr.endswith('.\n')


def test_lines_that_found_no_room_are_counted_once_text_goes_out_again() -> None:
    with full('pipe') as (read, write):
        out = Output(write)
        print('first', file=out, flush=True)
        until(lambda: out._writing)  # the writer has it, and stands still
        for number in range(KEPT + 7):
            print(f'line {number}', file=out, flush=True)
        got: list[bytes] = []

        def reads() -> None:
            while not got or b'after' not in got[-1]:
                got.append(os.read(read, 1 << 16))

        reader = threading.Thread(target=reads, daemon=True)
        reader.start()
        until(lambda: not out._waiting and not out._lost and not out._writing)
        print('after', file=out, flush=True)
        reader.join(15)
        lines = b''.join(got).decode().lstrip('x').splitlines()
        assert lines == [
            'first', *(f'line {number}' for number in range(KEPT)),
            'kairos: lines lost here, as the output took no more text: 7', 'after',
        ]  # fmt: skip
        out.finish(time.monotonic() + 5)
        print('too late', file=out, flush=True)
        assert not out._waiting


def test_an_output_nobody_holds_any_more_does_not_end_the_work() -> None:
    read, write = os.pipe()
    os.close(read)
    out = Output(write)
    print('one\ntwo', file=out, flush=True)
    until(lambda: out._lost == 2)
    out.finish(time.monotonic() + 5)
    os.close(write)


def see_runner(tmp_path: Path, told: list[Row]) -> Runner:
    def hub(request: httpx.Request) -> httpx.Response:
        if '/jobs/' in request.url.path:
            told.append(json.loads(request.content))
        return httpx.Response(200, json={'repos': []})

    return runner_with('http://hub', tmp_path, hub)


def test_a_look_taken_before_the_first_list_of_projects_waits_for_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    told: list[Row] = []
    runner = see_runner(tmp_path, told)
    refreshed: list[str] = []
    monkeypatch.setattr(runner.spaces, 'refresh', lambda id, _: refreshed.append(id))
    its = {'id': 'thing', 'repo': 'https://github.com/someone/thing.git', 'branch': 'main', 'closed': []}
    monkeypatch.setattr(runner, '_post_report', lambda _: {'repos': [its]})
    monkeypatch.setattr(runner, '_branches', dict)
    looks = threading.Thread(target=runner.do, args=({'id': 'j', 'kind': 'see', 'project': 'thing'},))
    looks.start()
    looks.join(0.3)
    assert looks.is_alive() and not told  # it waits, and nothing is said to have failed
    runner.report()  # the first list
    looks.join(15)
    assert refreshed == ['thing']
    assert [one['error'] for one in told] == ['']
    assert 'failed' not in capsys.readouterr().out


def test_a_look_that_waits_is_left_when_the_runner_ends(tmp_path: Path) -> None:
    told: list[Row] = []
    runner = see_runner(tmp_path, told)
    runner.over.set()
    runner.do({'id': 'j', 'kind': 'see', 'project': 'thing', 'taken': 5.0})
    assert told == [{'left': 5.0}]


def test_a_command_taken_before_the_first_list_of_projects_waits_for_it_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[Row] = []
    runner = see_runner(tmp_path, told)
    its = {'id': 'thing', 'repo': 'https://github.com/someone/thing.git', 'branch': 'main', 'closed': []}
    monkeypatch.setattr(runner, '_post_report', lambda _: {'repos': [its]})
    monkeypatch.setattr(runner, '_branches', dict)
    ran: list[str] = []

    def for_once(project: str, *_: object) -> Path:
        ran.append(project)
        raise RuntimeError('checked out')  # far enough: the project was known

    monkeypatch.setattr(runner.spaces, 'for_once', for_once)
    job = {'id': 'j', 'kind': 'command', 'project': 'thing', 'base': 'main', 'command': 'exit 0'}
    runs = threading.Thread(target=runner.do, args=(job,))
    runs.start()
    runs.join(0.3)
    assert runs.is_alive() and not told  # it waits, and no outcome is handed in
    runner.report()  # the first list
    runs.join(15)
    assert ran == ['thing']
    assert 'does not work on' not in told[-1]['result']['sentence']


def test_a_command_that_waits_is_left_for_the_next_runner_when_the_runner_ends(tmp_path: Path) -> None:
    told: list[Row] = []
    runner = see_runner(tmp_path, told)
    runner.over.set()
    job = {
        'id': 'j',
        'kind': 'command',
        'project': 'thing',
        'base': 'main',
        'command': 'exit 0',
        'taken': 5.0,
    }
    runner.do(job)
    assert told == [{'left': 5.0}]
    assert command.unreported(runner.config.root) == []  # no folder of a command that never ran
