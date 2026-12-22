"""A runner that is told to end starts nothing after that; two programs never run for one session (KAI-270).

Each rule below has a test that fails without it. The runner tests start the stand-in Claude only: the PATH of
the runner's sessions is the stand-in's (see `go` in conftest), so the real one is never started here.
"""

import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from conftest import Floor, orchestrator, until

import kairos
from kairos import tickets_write
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.runner import approve
from kairos.runner.run import Runner
from kairos.runner.session import unmark
from kairos.store import Store
from kairos.who import OWNER, make_key


def starts(it: Floor, id: str) -> list[dict[str, object]]:
    """The programs started for this session: the sessions' own, not the runner's asks."""
    return [one for one in it.started() if '--input-format' in one['args'] and id in str(one['args'])]


def test_a_job_held_while_it_opens_starts_no_program_once_the_runner_ends(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    arrived, release = threading.Event(), threading.Event()
    real = Runner._key

    def held(self: Runner, session: str) -> object:  # the job is in the middle of opening, here
        arrived.set()
        release.wait(30)
        return real(self, session)

    monkeypatch.setattr(Runner, '_key', held)
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    assert arrived.wait(30)

    it.runner.over.set()  # the runner is told to end while the job is still opening
    it.thread.join(30)
    release.set()  # the job goes on: it must not start a program now
    with it.runner._turns[id]:  # the job is over once its lock is free
        pass
    assert starts(it, id) == []

    # The next runner does that job, and once: the hub offers it to it.
    again = go(key=it.runner.config.key)
    again.reaches(id, 'ended')
    assert len(starts(again, id)) == 1


def test_a_job_that_comes_once_the_runner_is_told_to_end_starts_nothing(go: Callable[..., Floor]) -> None:
    it = go()
    it.runner.over.set()  # the runner is told to end; its work loop may still be waiting for work
    it.thread.join(30)
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    time.sleep(0.5)
    assert starts(it, id) == []

    again = go(key=it.runner.config.key)
    again.reaches(id, 'ended')
    assert len(starts(again, id)) == 1


def test_a_message_while_a_session_closes_never_runs_two_programs(go: Callable[..., Floor]) -> None:
    it = go()
    lingers = it.log.with_name(
        'lingers'
    )  # the stand-in stays after its input is closed, as a program still ending
    lingers.touch()
    try:
        floor_orchestrator.talk(it.store, OWNER, 'thing', 'Hello')
        id = until(lambda: floor_orchestrator.orchestrator(it.store, 'thing'))['id']
        it.reaches(id, 'idle')
        old = it.runner.running[id]
        old_process = old._process
        old.close()  # the runner closes a quiet session's input, as it does after a while
        floor_orchestrator.say(
            it.store, OWNER, id, 'One more coat'
        )  # the message comes while that session closes

        until(lambda: len(starts(it, id)) == 2)
        assert old_process.poll() is not None  # the program that was closing ended before the new one started
        new = it.runner.running[id]._process
        assert (it.root / 'sessions' / id / 'program').read_text() == str(new.pid)
        until(lambda: any('One more coat' in line for line in it.lines(id)))  # the words are heard
    finally:
        lingers.unlink(missing_ok=True)


def test_stop_ends_a_program_whose_input_is_closed_and_that_still_runs(go: Callable[..., Floor]) -> None:
    """KAI-134: a closed program is not forgotten while it runs; Stop ends it."""
    it = go()
    lingers = it.log.with_name('lingers')
    lingers.touch()
    try:
        floor_orchestrator.talk(it.store, OWNER, 'thing', 'Hello')
        id = until(lambda: floor_orchestrator.orchestrator(it.store, 'thing'))['id']
        it.reaches(id, 'idle')
        process = it.runner.running[id]._process
        it.runner.running[id].close()  # its input is closed; the program is still there
        time.sleep(0.5)
        assert process.poll() is None
        floor_sessions.stop(it.store, OWNER, id)
        it.reaches(id, 'ended')
        assert process.poll() is not None
    finally:
        lingers.unlink(missing_ok=True)


def test_a_marker_is_taken_away_only_by_the_program_that_wrote_it(tmp_path: Path) -> None:
    marker = tmp_path / 'program'
    marker.write_text('222')  # the marker of a program that replaced one which ends late
    unmark(marker, '111')
    assert marker.read_text() == '222'
    unmark(marker, '222')
    assert not marker.exists()


def test_a_newer_take_of_a_machine_gets_the_work_and_an_older_one_gives_up(
    store: Store, address: str, project: str
) -> None:
    key = make_key(store, 'machine', 'box')
    headers = {'Authorization': f'Bearer {key}'}
    hello = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'runner': kairos.__version__}
    httpx.post(f'{address}/api/runner/hello', json=hello, headers=headers, timeout=30).raise_for_status()

    def take() -> list[object]:
        return httpx.post(f'{address}/api/runner/take', json={}, headers=headers, timeout=30).json()

    with ThreadPoolExecutor(2) as pool:
        older = pool.submit(take)  # a runner, which was then stopped and started again at once
        time.sleep(0.5)
        newer = pool.submit(take)  # its new runner asks for work: the older call gives up at once
        assert older.result(10) == []  # its answer would go nowhere, so it takes nothing, though no work came
        orchestrator(store, project)  # work comes for this machine: a message to the project's orchestrator
        assert len(newer.result(30)) == 1


def test_a_permission_wait_ends_when_the_agent_that_asked_is_gone() -> None:
    calls = 0

    def no_answer_yet(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls > 50:  # without the rule the wait goes on: the test fails here, not hangs
            raise AssertionError('The question is still waited for after its agent is gone.')
        return httpx.Response(200, json={'answer': None, 'settled': False})

    hub = httpx.Client(base_url='http://hub.invalid', transport=httpx.MockTransport(no_answer_yet))
    with pytest.raises(approve.Gone):
        approve._heard(hub, '1', agent=os.getppid() + 1)  # its agent is not the parent here: it is gone
    assert calls == 0


def test_a_permission_wait_gets_the_answer_while_the_agent_is_there() -> None:
    def answered(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={'answer': 'Allow', 'settled': False})

    hub = httpx.Client(base_url='http://hub.invalid', transport=httpx.MockTransport(answered))
    assert approve._heard(hub, '1', agent=os.getppid()) == {'answer': 'Allow', 'settled': False}
