"""What a session started ends with the session (KAI-354): what it left running is found once it is over,
asked to end and then ended, and named in its log. What is not surely its own goes on.

Only programs these tests start themselves are ended: the machine may have live sessions of its own."""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from conftest import Floor, until

from kairos import asks, tickets_write
from kairos.errors import Refused
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.runner import command, config, programs
from kairos.runner import run as run_module
from kairos.runner.programs import Follow, Kin
from kairos.runner.run import Runner
from kairos.store import Store
from kairos.who import OWNER, make_key

LEFT_BEHIND = Path(__file__).with_name('left_behind.py')


def alive(pid: int) -> bool:
    """Asked of the system itself. The programs these tests leave have lost their parent, so none of them
    stays a zombie for long."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return pid in programs.table()


@pytest.fixture
def left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    """Where each program left running writes its number. Whatever of them is still alive after the test is
    ended by that number, and only while it is still that program."""
    folder = tmp_path / 'left'
    folder.mkdir()
    monkeypatch.setenv('FAKE_LEFT', str(folder))
    monkeypatch.setattr(programs, 'LOOK', 0.2)
    monkeypatch.setattr(programs, 'PATIENCE', 1.0)
    yield folder
    for note in folder.iterdir():
        if '.' not in note.name:
            with contextlib.suppress(ValueError, OSError):
                pid = int(note.read_text())
                if str(LEFT_BEHIND) in programs.command_of(pid):
                    os.kill(pid, signal.SIGKILL)


def leave(note: Path, folder: Path, linger: float = 0) -> int:
    """A program of nobody's session, started here: in a group of its own and soon without a parent."""
    command = [sys.executable, str(LEFT_BEHIND), str(note), str(linger)]
    environment = {k: v for k, v in os.environ.items() if k != programs.MARK}
    quiet = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
    subprocess.run(
        command, cwd=folder, env=environment, start_new_session=True, check=True, timeout=60, **quiet
    )
    return int(until(lambda: note.exists() and note.read_text()))


def note_of(left: Path, session: str) -> int:
    note = left / session
    return int(until(lambda: note.exists() and note.read_text()))


def build(it: Floor, title: str, key: str = 'T-1') -> str:
    tickets_write.add(it.store, OWNER, 'thing', title, key=key)
    return floor_sessions.start(it.store, OWNER, 'thing', key)['id']


def test_what_a_session_left_running_ends_with_it(go: Callable[..., Floor], left: Path) -> None:
    it = go()
    id = build(it, 'please leave a program')
    pid = note_of(left, id)
    it.reaches(id, 'ended')
    until(lambda: not alive(pid))
    assert (left / f'{id}.asked').read_text() == 'TERM'  # asked first, and ended only after that
    line = until(
        lambda: next((one for one in it.lines(id) if 'asked what it left running to end' in one), None)
    )
    assert str(pid) in line and 'left_behind.py' in line and 'it did not end when asked' in line


def test_a_session_that_waits_keeps_its_programs(
    go: Callable[..., Floor], left: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(programs, 'AGENT_GONE', 0.2)  # its agent's program lives: that alone keeps nothing
    it = go()
    id = build(it, 'please leave a program please ask')
    pid = note_of(left, id)
    ask = until(lambda: asks.waiting(it.store, OWNER))[0]
    assert it.runner.tell(id, {'lines': []}) == 'waiting'  # the runner hears it, as when it starts again
    time.sleep(10 * programs.LOOK)  # many looks of the runner: it keeps them
    assert alive(pid)
    asks.answer(it.store, OWNER, ask['id'], 'Deny')
    it.reaches(id, 'ended')
    until(lambda: not alive(pid))


def test_only_what_the_session_started_ends(go: Callable[..., Floor], left: Path, tmp_path: Path) -> None:
    it = go()
    owner = leave(left / 'owner', tmp_path)  # the same program, of the owner
    other = build(it, 'please leave a program please ask', key='T-2')  # another session, which waits
    theirs = note_of(left, other)
    until(lambda: asks.waiting(it.store, OWNER))
    id = build(it, 'please leave a program')
    mine = note_of(left, id)
    it.reaches(id, 'ended')
    until(lambda: not alive(mine))
    assert alive(owner) and alive(theirs)
    line = until(
        lambda: next((one for one in it.lines(id) if 'asked what it left running to end' in one), None)
    )
    assert str(owner) not in line and str(theirs) not in line


def test_a_program_not_surely_its_own_goes_on_and_is_named(go: Callable[..., Floor], left: Path) -> None:
    it = go()
    id = build(it, 'please ask')
    ask = until(lambda: asks.waiting(it.store, OWNER))[0]
    folder = Path(it.session(id)['folder'])
    stranger = leave(left / 'stranger', folder)  # in its folder, while it is open, with no sign of whose
    asks.answer(it.store, OWNER, ask['id'], 'Deny')
    it.reaches(id, 'ended')
    line = until(lambda: next((one for one in it.lines(id) if 'they go on' in one), None))
    assert str(stranger) in line
    assert alive(stranger)


def test_what_an_earlier_runner_left_ends_when_the_next_starts(
    go: Callable[..., Floor], left: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = go()
    monkeypatch.setattr(first.runner.follow, '_ready', lambda _: [])  # it is cut off before it ends them
    id = build(first, 'please leave a program')
    pid = note_of(left, id)
    first.reaches(id, 'ended')
    time.sleep(5 * programs.LOOK)
    assert alive(pid)
    first.runner.over.set()
    assert first.thread is not None
    first.thread.join(30)

    later = go()
    until(lambda: not alive(pid))
    until(lambda: any(str(pid) in one for one in later.lines(id)))


def test_a_project_command_goes_on_after_the_session(go: Callable[..., Floor], left: Path) -> None:
    """A command of a project outlives its runner by design: it is the runner's, not a session's, also when
    it works in the session's folder."""
    it = go()
    id = build(it, 'please ask')
    ask = until(lambda: asks.waiting(it.store, OWNER))[0]
    folder = Path(it.session(id)['folder'])
    note = left / 'command'
    started = f'"{sys.executable}" "{LEFT_BEHIND}" "{note}" 0; sleep 300'
    spec = {'command': started, 'job': 'job-1', 'commit': '', 'minutes': 5}
    proc = command.start(command.folder_of(it.root, 'job-1'), folder, spec, dict(os.environ))
    try:
        pid = int(until(lambda: note.exists() and note.read_text()))
        asks.answer(it.store, OWNER, ask['id'], 'Deny')
        it.reaches(id, 'ended')
        time.sleep(10 * programs.LOOK)
        assert alive(pid) and proc.poll() is None
    finally:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def test_a_session_in_the_cloud_is_not_followed(store: Store, address: str, tmp_path: Path) -> None:
    """Nothing of it is ended here: its work goes on there. The runner does not begin to follow its program,
    and the word that it is over finds nothing to end."""
    told = config.Config(
        address, make_key(store, 'machine', 'box'), (), name='Box', kind='server', root=tmp_path
    )  # type: ignore[arg-type]
    runner = Runner(told, {})
    notes = tmp_path / 'sessions' / 'cloud-1'
    notes.mkdir(parents=True)
    order = SimpleNamespace(notes=notes, folder=tmp_path)
    far = SimpleNamespace(agent=SimpleNamespace(far=True), pid=os.getpid(), gone=False, order=order)
    runner._program('cloud-1', lambda: far)  # type: ignore[arg-type, return-value]
    runner.follow.over('cloud-1', notes)
    runner.follow.look()
    assert not (notes / programs.RECORD).exists() and not (notes / programs.OVER).exists()


def test_the_runner_and_what_it_runs_in_are_never_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even when a record names it, the runner's own program is not ended. Here a program of the test stands
    for the runner."""
    monkeypatch.setattr(programs, 'PATIENCE', 1.0)
    runner = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
    try:
        start = until(lambda: programs.table().get(runner.pid)).start
        notes = tmp_path / 'sessions' / 's-1'
        notes.mkdir(parents=True)
        Kin(notes, tmp_path, time.time() - 60, {runner.pid: start}).write()
        (notes / programs.OVER).write_text('')
        follow = Follow(tmp_path, lambda session, text: None)
        follow.me = runner.pid
        follow.left_over()
        follow.look()
        assert runner.poll() is None
    finally:
        runner.kill()
        runner.wait()


def test_a_group_an_earlier_runner_kept_whose_number_is_another_s_now_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runner kept a group of the session; by the time the next one starts, that number may lead another
    program's group. Nothing of that group is taken for the session's, nor ended."""
    monkeypatch.setattr(programs, 'PATIENCE', 1.0)
    stranger = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
    try:
        start = until(lambda: programs.table().get(stranger.pid)).start
        notes = tmp_path / 'sessions' / 's-1'
        notes.mkdir(parents=True)
        Kin(notes, tmp_path, start - 600, groups={stranger.pid: start - 300}).write()
        (notes / programs.OVER).write_text('')
        follow = Follow(tmp_path, lambda session, text: None)
        follow.left_over()
        follow.look()
        assert stranger.poll() is None
    finally:
        stranger.kill()
        stranger.wait()


def followed(tmp_path: Path) -> tuple[Follow, Path, list[str]]:
    """What follows the programs of one session, `s-1`, its notes, and what its log is told."""
    notes = tmp_path / 'sessions' / 's-1'
    notes.mkdir(parents=True)
    said: list[str] = []
    return Follow(tmp_path, lambda session, text: said.append(text)), notes, said


def test_a_program_whose_group_lost_its_leader_is_still_of_the_session(left: Path, tmp_path: Path) -> None:
    """Seen for the first time when the program that led its session (setsid) is gone: that number still says
    whose it is. It carries no mark, as on a Mac."""
    follow, notes, said = followed(tmp_path)
    pid = leave(left / 'one', tmp_path)
    leader = os.getsid(pid)
    assert leader != pid and leader not in programs.table()
    follow._kin['s-1'] = Kin(notes, tmp_path, time.time() - 60, groups={leader: time.time() - 30})
    follow.look()
    follow.over('s-1', notes)
    follow.look()
    assert not alive(pid) and any(str(pid) in one for one in said)


def test_a_session_woken_while_its_programs_are_ended_is_followed_on(left: Path, tmp_path: Path) -> None:
    """What it left running does not end when asked, and the session is woken in that time. The new round is
    kept, also for a next runner, and what it leaves running ends when the session is over again."""
    follow, notes, said = followed(tmp_path)
    old, new = leave(left / 'old', tmp_path), leave(left / 'new', tmp_path)
    Kin(notes, tmp_path, time.time() - 60, {old: programs.table()[old].start}).write()
    follow.over('s-1', notes)
    ending = threading.Thread(target=follow.look)
    ending.start()
    until(lambda: (left / 'old.asked').exists())
    follow.woken('s-1')
    follow.begin('s-1', new, lambda: False, notes, tmp_path)
    ending.join(30)
    assert not alive(old) and alive(new)
    kept = Kin.read(notes)
    assert kept is not None and not (notes / programs.OVER).exists()

    follow.look()
    assert alive(new)  # it is open: nothing of the new round is ended
    follow._agents['s-1'].gone = lambda: True
    follow._kin['s-1'].known[new] = programs.table()[new].start  # as what its agent started
    follow.over('s-1', notes)
    follow.look()
    assert not alive(new) and (left / 'new.asked').exists()
    assert any(str(new) in one for one in said)


def test_a_session_woken_before_its_turn_to_be_ended_is_left_alone(left: Path, tmp_path: Path) -> None:
    """Sessions that are over are ended one after another. One that is woken while another is waited for is
    open again when its turn comes."""
    follow, notes, said = followed(tmp_path)
    pid = leave(left / 'one', tmp_path)
    kin = Kin(notes, tmp_path, time.time() - 60, {pid: programs.table()[pid].start})
    kin.write()
    follow.over('s-1', notes)
    follow.woken('s-1')
    follow._end('s-1', kin, programs.table(), {})
    assert alive(pid) and not (left / 'one.asked').exists() and said == []
    assert Kin.read(notes) is not None


def test_a_program_that_starts_for_a_woken_session_is_not_taken_for_a_leftover(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """From before its program starts, the session is open again: a look between that start and the moment the
    runner follows it would else find the session's mark on the new program, and end it."""
    it = go()
    id = build(it, 'please ask')
    until(lambda: asks.waiting(it.store, OWNER))
    running = it.runner.running[id]
    with it.runner.follow._lock:
        it.runner.follow._due[id] = time.monotonic()
    seen: list[bool] = []

    def start() -> object:
        seen.append(id in it.runner.follow._due)
        return SimpleNamespace(order=running.order, pid=running.pid, gone=False, stop=lambda: None)

    monkeypatch.setattr(it.runner, '_ended_before', lambda _: None)
    monkeypatch.setattr(it.runner.follow, '_ready', lambda _: [])
    it.runner._program(id, start)  # type: ignore[arg-type]
    it.runner.running[id] = running
    assert seen == [False]


def asleep_with_a_program(it: Floor, left: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, int]:
    """A lead that waits for its next words, whose own program is closed, and whose folder is refused from
    now on. A program it started runs on."""
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'please leave a program')
    one = until(lambda: floor_orchestrator.orchestrator(it.store, 'thing'))
    pid = note_of(left, one['id'])
    it.reaches(one['id'], 'idle')
    running = it.runner.running[one['id']]
    running.close()
    until(lambda: running.gone)
    time.sleep(5 * programs.LOOK)
    assert alive(pid)  # a session that only waits for its next words keeps its programs

    def refuse(*_: object) -> None:
        raise Refused('This folder has Claude settings that differ from main.')

    monkeypatch.setattr(it.runner.spaces, 'same_settings', refuse)
    return one['id'], pid


def test_what_a_session_left_ends_when_its_wake_up_fails(
    go: Callable[..., Floor], left: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    id, pid = asleep_with_a_program(it, left, monkeypatch)
    floor_orchestrator.talk(it.store, OWNER, 'thing', 'go on')
    it.reaches(id, 'failed')
    until(lambda: not alive(pid))
    until(lambda: any(str(pid) in one for one in it.lines(id)))


def test_a_runner_that_starts_asks_whether_what_it_follows_is_over(
    go: Callable[..., Floor], left: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one before it was cut off before it heard that the session is over, so no note says so."""
    first = go()
    id, pid = asleep_with_a_program(first, left, monkeypatch)
    monkeypatch.setattr(first.runner.follow, 'over', lambda *_: None)
    floor_orchestrator.talk(first.store, OWNER, 'thing', 'go on')
    first.reaches(id, 'failed')
    first.runner.over.set()
    assert first.thread is not None
    first.thread.join(30)
    assert alive(pid) and not (first.root / 'sessions' / id / programs.OVER).exists()

    go()
    until(lambda: not alive(pid))


def test_an_end_the_hub_hears_late_ends_what_was_left(
    go: Callable[..., Floor], left: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hub was away when the session ended, and hears it with a later report: its answer counts too."""
    it = go()
    id = build(it, 'please leave a program please ask')
    pid = note_of(left, id)
    until(lambda: asks.waiting(it.store, OWNER))
    real, away = it.runner.post, [True]

    def post(path: str, body: Any, **more: Any) -> Any:
        if away[0] and path.startswith('sessions/'):
            raise httpx.ConnectError('the factory is away')
        return real(path, body, **more)

    monkeypatch.setattr(it.runner, 'post', post)
    monkeypatch.setattr(run_module, 'TELLS', (0, 0))
    it.runner.running[id].stop()
    it.runner.tell(id, {'state': 'ended', 'away': False})
    assert alive(pid)
    away[0] = False
    it.runner.report()
    assert it.session(id)['state'] == 'ended'
    until(lambda: not alive(pid))
