"""An install holds its machine: while the hold stands no new work starts there and the ticket says why, a
hold whose lease ran out holds nothing, and the install waits for the sessions in a turn, never for one that
waits for a person. The install's hold and status are files, not keys: see runner/installing.py."""

import importlib.util
import json
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from conftest import until
from test_hands_out import add, box, on, rounds, why
from test_held_restart import Hub, World, fill, heard, restart, taken, working

import kairos.runner.run as runner_run
from kairos import asks, crew, projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import handout, orchestrator, shared
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.runner import installing
from kairos.store import Store, now
from kairos.who import OWNER, Who

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}


def returns_soon(call: Callable[[], object]) -> None:
    """Runs `call` and raises what it raises. A wait that does not end fails the test rather than hangs it."""
    outcome: list[BaseException] = []

    def run() -> None:
        try:
            call()
        except BaseException as problem:  # what the call raised is shown below, in this thread's place
            outcome.append(problem)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(5)
    assert not thread.is_alive(), 'The install waited on and did not return'
    if outcome:
        raise outcome[0]


def install_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        'install_script', Path(__file__).parent.parent / 'scripts' / 'install.py'
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _text(store: Store, key: str) -> str:
    """What the board says of a ticket that does not start, or '' when it says nothing."""
    reason = why(store, key)
    return reason['text'] if reason else ''


def hold_report(store: Store, lease_in: float = 60) -> None:
    """What the machine reports while an install holds it, and what it reports once the install is over."""
    told = {**BOX, 'installing': {'since': now(), 'lease': now() + lease_in}} if lease_in else BOX
    floor_sessions.report(store, 'box', told)


def session_at(store: Store, id: str, state: str, ours: int = 1, name: str = 'Builder T-1') -> None:
    store.add(
        'sessions', id=id, project='thing', ticket='T-1', role='builder', name=name, machine='box', ours=ours,
        state=state, started=now(), updated=now(),
    )  # fmt: skip


# The hub: the ticket says why, and nothing starts or is taken while the hold stands


def test_a_ready_ticket_does_not_start_on_a_machine_an_install_holds_and_says_why(
    store: Store, project: str
) -> None:
    box(store)
    on(store)
    add(store, 'T-1')
    hold_report(store)
    assert rounds(store, 1) == []
    assert 'is being installed' in _text(store, 'T-1')
    hold_report(store, lease_in=0)  # the install is over: what the runner reports now holds nothing
    assert rounds(store, 1) == ['thing/T-1']


def test_a_hold_whose_lease_ran_out_holds_nothing(store: Store, project: str) -> None:
    box(store)
    on(store)
    add(store, 'T-1')
    hold_report(store, lease_in=-1)  # an install that was killed: its last renewal is long ago
    assert rounds(store, 1) == ['thing/T-1']


def test_a_job_queued_before_the_hold_is_not_taken_while_it_stands(store: Store, project: str) -> None:
    box(store)
    on(store)
    add(store, 'T-1')
    assert rounds(store, 1) == ['thing/T-1']  # the start is queued for the machine
    hold_report(store)
    assert floor_jobs.take(store, 'box') == []  # nothing new is handed to the machine
    hold_report(store, lease_in=0)
    assert 'start' in [job['kind'] for job in floor_jobs.take(store, 'box')]


def test_busy_counts_only_sessions_in_a_turn_on_the_machine(store: Store, project: str) -> None:
    box(store)
    session_at(store, 'a', 'working', name='Builder T-1')
    session_at(store, 'b', 'starting', name='Builder T-2')
    session_at(store, 'c', 'waiting', name='Waits for the owner')  # holds nothing up
    session_at(store, 'd', 'working', ours=0, name='Somebody else')  # not run by this machine
    session_at(store, 'e', 'ended', name='Over')
    assert sorted(floor_sessions.busy(store, 'box')) == ['Builder T-1', 'Builder T-2']


def waits_for_the_owner(store: Store, project: str) -> tuple[str, str]:
    """A session whose turn is over and that asked the owner something, and the question."""
    id = working(store, project)
    ask = asks.add(store, Who('agent', 'builder', project, id), project, 'Which blue?')
    assert floor_sessions.heard(store, 'box', id, {'state': 'turn'}) == 'waiting'
    return id, ask['id']


def test_an_answer_an_install_keeps_back_does_not_hold_it_up(store: Store, project: str) -> None:
    id, ask = waits_for_the_owner(store, project)
    hold_report(store)
    orchestrator.answer_card(store, OWNER, ask, 'Navy')
    assert floor_jobs.take(store, 'box') == []  # the install keeps it back
    assert floor_sessions.busy(store, 'box') == []  # so the install does not wait for it
    floor_sessions.hello(store, 'box', BOX)  # the switch: the runner begins anew, and nothing holds it
    (job,) = taken(store)
    assert (job['session'], 'Navy' in job['text']) == (id, True)
    assert taken(store) == []


def test_a_session_in_a_turn_holds_the_install_up_until_that_turn_is_over(store: Store, project: str) -> None:
    id = working(store, project)
    name = shared.session(store, id)['name']
    hold_report(store)
    orchestrator.say(store, OWNER, id, 'Blue, please')
    assert floor_jobs.take(store, 'box') == []
    assert floor_sessions.busy(store, 'box') == [name]
    floor_sessions.heard(store, 'box', id, {'state': 'turn'})  # what is left are words the install keeps back
    assert floor_sessions.busy(store, 'box') == []


def test_a_permission_answered_in_a_turn_still_holds_the_install_up(store: Store, project: str) -> None:
    id = working(store, project)
    ask = asks.add(store, Who('agent', 'builder', project, id), project, 'May it?', 'ls', kind='permission')
    store.set('sessions', {'id': id}, state='waiting')
    hold_report(store)
    orchestrator.say(store, OWNER, id, 'Blue, please')
    asks.answer(store, OWNER, ask['id'], 'Deny')
    assert floor_jobs.take(store, 'box') == []  # the words wait, and its program goes on with the answer
    assert floor_sessions.busy(store, 'box') == [shared.session(store, id)['name']]


def test_words_the_runner_took_hold_the_install_up_before_the_session_says_anything(
    store: Store, project: str
) -> None:
    id, ask = waits_for_the_owner(store, project)
    name = shared.session(store, id)['name']
    orchestrator.answer_card(store, OWNER, ask, 'Navy')
    assert [job['session'] for job in floor_jobs.take(store, 'box')] == [id]
    hold_report(store)
    assert floor_sessions.busy(store, 'box') == [name]
    orchestrator.say(store, OWNER, id, 'And quickly')  # more words, which wait, change nothing in that
    assert floor_sessions.busy(store, 'box') == [name]


def test_words_left_after_the_turn_ended_do_not_hold_the_install_up(store: Store, project: str) -> None:
    id = working(store, project)
    name = shared.session(store, id)['name']
    orchestrator.say(store, OWNER, id, 'Blue, please')
    (job,) = floor_jobs.take(store, 'box')
    hold_report(store)
    floor_sessions.heard(store, 'box', id, {'state': 'turn'})  # its turn ends while the runner has the words
    assert floor_sessions.busy(store, 'box') == [name]
    floor_jobs.finished(store, 'box', job['id'], left=job['taken'])  # and the runner gives them back
    assert floor_sessions.busy(store, 'box') == []


def test_words_in_hand_are_offered_again_under_a_hold_so_a_lost_report_does_not_hold_it_up(
    store: Store, project: str
) -> None:
    _, ask = waits_for_the_owner(store, project)
    orchestrator.answer_card(store, OWNER, ask, 'Navy')
    (first,) = floor_jobs.take(store, 'box')  # the runner leaves it, and that report gets lost
    hold_report(store)
    assert floor_jobs.take(store, 'box') == []
    store.run('UPDATE jobs SET taken = ?', first['taken'] - floor_jobs.AGAIN - 30)
    (again,) = floor_jobs.take(store, 'box')
    assert again['id'] == first['id']
    floor_jobs.finished(store, 'box', again['id'], left=again['taken'])
    assert floor_sessions.busy(store, 'box') == [] and floor_jobs.take(store, 'box') == []


def test_a_start_holds_the_install_up_only_once_the_runner_took_it(store: Store, project: str) -> None:
    box(store)
    tickets_add(store, 'T-1')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    assert floor_sessions.busy(store, 'box') == []
    assert [job['kind'] for job in floor_jobs.take(store, 'box')] == ['start']
    assert floor_sessions.busy(store, 'box') == [shared.session(store, id)['name']]


# The runner: the hold file is read only while its lease is in time, and what is at work is said back


def test_the_hold_file_is_read_only_while_its_lease_is_in_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(tmp_path))
    folder = installing.folder()
    folder.mkdir(parents=True)

    def write(told: Any) -> None:
        (folder / installing.HOLD).write_text(json.dumps(told))

    assert installing.request() is None  # no install
    write({'since': 1.0, 'lease': time.time() + 60})
    assert installing.request() is not None and installing.request()['since'] == 1.0
    write({'since': 1.0, 'lease': time.time() - 1})
    assert installing.request() is None  # a killed install: the lease ran out by itself
    write({'since': 'soon', 'lease': time.time() + 60})
    assert installing.request() is None  # not a hold: not read at all
    (folder / installing.HOLD).write_text('{ not json')
    assert installing.request() is None


def test_the_runner_says_what_is_at_work_for_the_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(tmp_path))
    installing.say_status(['Builder T-1'], True)
    told = json.loads((installing.folder() / installing.STATUS).read_text())
    assert told['answered'] is True and told['busy'] == ['Builder T-1'] and told['at'] <= time.time()


# The runner, with a hub: a start that comes while the hold stands is left for the factory to offer on


@pytest.fixture
def hub(tmp_path: Path) -> Generator[Hub]:
    one = Hub(tmp_path / 'data')
    one.start()
    yield one
    one.stop()
    one.store.close()


@pytest.fixture
def world(
    hub: Hub, tmp_path: Path, repo: Path, fake: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[World]:
    # the install's folder of this machine, in the test's own folder: HOME stays as the sessions need it
    monkeypatch.setattr(installing, 'folder', lambda: tmp_path / 'install')
    monkeypatch.setattr(runner_run, 'REPORT', 0.2)  # a report, and so the hold, is heard quickly
    one = World(hub, repo, tmp_path / 'kairos', with_hub=False)
    yield one
    if one.runner is not None:
        one.runner.over.set()
        one.thread.join(30)


def hold_file(lease_in: float = 60) -> None:
    folder = installing.folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / installing.HOLD).write_text(json.dumps({'since': time.time(), 'lease': time.time() + lease_in}))


def test_a_ready_ticket_waits_while_a_long_command_runs_under_an_install(world: World) -> None:
    it = world.begin()
    on(it.store)  # the factory starts the ready tickets itself, as the owner switched it on
    (busy,) = fill(it, 'T-1')  # a session in a long command, in a turn
    hold_file()
    tickets_add(it.store, 'T-2')
    until(lambda: 'is being installed' in _text(it.store, 'T-2'))  # the factory heard the hold, and says why
    until(lambda: _status().get('busy') == [it.session(busy)['name']] and _status()['answered'] is True)
    assert it.session(busy)['state'] == 'working'  # the command is not broken off
    assert not [s for s in it.started() if s['ticket'] == 'T-2']  # and nothing new started
    (installing.folder() / installing.HOLD).unlink()  # the install switches, and is over

    def started_t2() -> bool:
        handout.hand_out(it.store)  # the round the hub runs on its own tick, run here by hand
        id = tickets.get(it.store, 'thing', 'T-2')['session']
        return bool(id) and it.session(id)['state'] in ('starting', 'working')

    until(started_t2)  # work goes on


def test_an_answer_during_an_install_goes_to_its_session_once_after_the_switch(world: World) -> None:
    it = world.begin()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    ask = asks.add(it.store, OWNER, 'thing', 'Which blue?', session=id, ticket='T-1')
    it.reaches(id, 'waiting')
    hold_file()
    until(lambda: floor_machines.is_installing(it.store, 'box'))  # the hub knows: it hands out no words
    orchestrator.answer_card(it.store, OWNER, ask['id'], 'Navy')
    after = time.time()
    until(lambda: _status().get('at', 0) > after + 0.5 and _status()['answered'])  # counted after the answer
    assert _status()['busy'] == [] and heard(it, id, 'Navy') == 0
    (installing.folder() / installing.HOLD).unlink()
    again = restart(world)
    assert again.reaches(id, 'ended')
    assert heard(again, id, 'Navy') == 1


def test_an_answer_the_hub_hands_out_before_it_knows_of_the_hold_does_not_hold_the_install_up(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hold begins just after a report, so the hub hands the answer out and the runner leaves it. The hub
    offers it again before the call that left it is back at the runner: the two takes cross."""
    it = world.begin()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    ask = asks.add(it.store, OWNER, 'thing', 'Which blue?', session=id, ticket='T-1')
    it.reaches(id, 'waiting')
    runner, told, crossed = world.runner, threading.Event(), threading.Event()
    post, report, lefts = runner.post, runner.report, []

    def slow(path: str, body: Any, **more: Any) -> Any:
        first = 'left' in body and not lefts
        if 'left' in body:
            lefts.append(body['left'])
        answer = post(path, body, **more)
        if first:
            crossed.wait(10)
        elif path == 'take' and answer and lefts and not told.is_set():  # the job that was left, once more
            told.set()  # the hub hears of the hold only now, so it offers the words no more
            until(lambda: floor_machines.is_installing(it.store, 'box'))
            threading.Timer(0.3, crossed.set).start()  # once this take is dealt with
        return answer

    monkeypatch.setattr(runner, 'post', slow)
    monkeypatch.setattr(runner, 'report', lambda: report() if told.is_set() else None)
    with runner._reports:  # no report is under way that could tell of the hold
        hold_file()
    orchestrator.answer_card(it.store, OWNER, ask['id'], 'Navy')
    until(crossed.is_set)
    until(lambda: floor_sessions.busy(it.store, 'box') == [])
    assert len(set(lefts)) == len(lefts) == 2  # each take is left once, by its own stamp
    assert heard(it, id, 'Navy') == 0
    (installing.folder() / installing.HOLD).unlink()
    again = restart(world)
    assert again.reaches(id, 'ended')
    assert heard(again, id, 'Navy') == 1


def test_a_start_handed_out_while_the_hold_stands_is_left_for_the_factory(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.begin()
    started: list[str] = []
    monkeypatch.setitem(world.runner._kinds, 'start', lambda job: started.append(job['id']))
    job = {'id': 'job-1', 'kind': 'start', 'session': 'x'}
    hold_file()
    world.runner.do(job)
    assert started == []  # not started, and nothing was said to its session
    (installing.folder() / installing.HOLD).unlink()
    world.runner.do(job)
    assert started == ['job-1']


def _status() -> dict[str, Any]:
    path = installing.folder() / installing.STATUS
    return json.loads(path.read_text()) if path.exists() else {}


def tickets_add(store: Store, key: str) -> None:
    tickets_write.add(store, OWNER, 'thing', f'Work {key}', key=key, state='ready')


# The installer: it waits for the runner, never for a session that waits for a person, and stops when told


def test_the_install_waits_until_the_runner_says_nothing_is_at_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = install_script()
    monkeypatch.setattr(script, 'STATUS', tmp_path / 'status.json')
    monkeypatch.setattr(script, 'RUNNER_CONFIG', tmp_path / 'runner.toml')
    (tmp_path / 'runner.toml').write_text('')
    monkeypatch.setattr(script, 'POLL', 0.01)
    since = time.time()

    def say(busy: list[str], answered: bool = True, at: float | None = None) -> None:
        told = {'at': time.time() if at is None else at, 'answered': answered, 'busy': busy}
        (tmp_path / 'status.json').write_text(json.dumps(told))

    say(['Builder T-1'], at=since - 5)  # said before the hold: not an answer to it
    say(['Builder T-1'])
    with pytest.raises(script.Stop, match='Builder T-1'):
        returns_soon(lambda: script._wait_for_quiet(since, 0.05, go_on=False))
    say([])
    returns_soon(lambda: script._wait_for_quiet(since, 0.05, go_on=False))  # quiet: it returns, and switches


def test_the_install_stops_after_its_time_and_says_what_is_still_at_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = install_script()
    monkeypatch.setattr(script, 'STATUS', tmp_path / 'status.json')
    monkeypatch.setattr(script, 'RUNNER_CONFIG', tmp_path / 'runner.toml')
    (tmp_path / 'runner.toml').write_text('')
    monkeypatch.setattr(script, 'POLL', 0.01)
    (tmp_path / 'status.json').write_text(
        json.dumps({'at': time.time(), 'answered': True, 'busy': ['Builder KAI-19']})
    )
    with pytest.raises(script.Stop) as stopped:
        returns_soon(lambda: script._wait_for_quiet(time.time() - 1, 0.05, go_on=False))
    assert 'Builder KAI-19' in str(stopped.value) and 'Nothing was switched' in str(stopped.value)
    returns_soon(lambda: script._wait_for_quiet(time.time() - 1, 0.05, go_on=True))  # told to go on


def test_a_runner_that_never_answers_stops_the_install_unless_told_to_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = install_script()
    monkeypatch.setattr(script, 'STATUS', tmp_path / 'status.json')
    monkeypatch.setattr(script, 'RUNNER_CONFIG', tmp_path / 'runner.toml')
    (tmp_path / 'runner.toml').write_text('')
    monkeypatch.setattr(script, 'POLL', 0.01)
    monkeypatch.setattr(script, 'ANSWER', 0.05)
    with pytest.raises(script.Stop, match='did not say what is at work'):
        script._wait_for_quiet(time.time(), 60, go_on=False)
    script._wait_for_quiet(time.time(), 60, go_on=True)


def test_a_machine_with_no_runner_has_nothing_to_wait_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = install_script()
    monkeypatch.setattr(script, 'STATUS', tmp_path / 'status.json')
    monkeypatch.setattr(script, 'RUNNER_CONFIG', tmp_path / 'no-runner.toml')
    script._wait_for_quiet(time.time(), 0, go_on=False)  # at once: no status is coming


def test_the_hold_is_removed_when_the_install_ends_however_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = install_script()
    monkeypatch.setattr(script, 'HOLD', tmp_path / 'hold.json')
    with pytest.raises(RuntimeError), script._Hold() as hold:
        assert (tmp_path / 'hold.json').exists() and hold.since > 0
        assert json.loads((tmp_path / 'hold.json').read_text())['lease'] > time.time()
        raise RuntimeError('the install failed')
    assert not (tmp_path / 'hold.json').exists()


def test_a_killed_install_leaves_a_lease_that_runs_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = install_script()
    monkeypatch.setenv('HOME', str(tmp_path))  # the file the runner reads is this home's
    monkeypatch.setattr(script, 'HOLD', installing.folder() / installing.HOLD)
    monkeypatch.setattr(script, 'LEASE', 0.05)
    installing.folder().mkdir(parents=True)
    since = time.time()
    script._write_json(script.HOLD, {'since': since, 'lease': since + script.LEASE})
    # the install is killed here: nothing renews the lease, and nothing removes the file
    assert installing.request() is not None
    time.sleep(0.1)
    assert installing.request() is None  # the runner holds nothing once the lease ran out


def test_the_install_arguments_say_how_long_it_waits_and_whether_it_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = install_script()
    assert script._install_args([]) == (script.WAIT * 60, False)
    assert script._install_args(['--wait', '5', '--go-on']) == (300.0, True)
    for bad in (['--wait'], ['--wait', 'soon'], ['--wait', '-1'], ['--later']):
        with pytest.raises(script.Stop):
            script._install_args(bad)


def test_no_orchestrator_starts_on_a_machine_an_install_holds(store: Store, project: str) -> None:
    """The orchestrator is woken on the machine the factory picks for it: an install that holds the only
    machine leaves none, and says why."""
    box(store)
    hold_report(store)
    settings = projects.get(store, 'thing')['settings']
    with pytest.raises(Refused, match='is being installed'):
        floor_place._pick_machine(store, settings, '', crew.ORCHESTRATOR)
    hold_report(store, lease_in=0)
    assert floor_place._pick_machine(store, settings, '', crew.ORCHESTRATOR) == 'box'


# install() itself, run in the test's folder: the build, the version making, the switch and the restart are
# stand-ins that record what the hold was at that moment. These tests fail when a rule of install() moves.


class _Seen:
    """What the stand-ins of an install saw: whether the hold stood when make check ran, and when the link
    moved and whether the hold stood then."""

    def __init__(self) -> None:
        self.checked: list[bool] = []
        self.switched: list[tuple[float, bool]] = []
        self.restarts = 0
        self.released = 0.0
        self.timers: list[threading.Timer] = []
        self.on_check: Callable[[], None] = lambda: None  # what the runner says, when make check runs


def _say(path: Path, busy: list[str]) -> None:
    path.write_text(json.dumps({'at': time.time(), 'answered': True, 'busy': busy}))


def _stand_in_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check_fails: bool = False
) -> tuple[ModuleType, _Seen]:
    script = install_script()
    seen = _Seen()
    told = tmp_path / 'status.json'
    state = tmp_path / 'state'
    monkeypatch.setattr(script, 'STATE', state)
    monkeypatch.setattr(script, 'LOCK', state / 'lock')
    monkeypatch.setattr(script, 'HOLD', state / 'hold.json')
    monkeypatch.setattr(script, 'BEFORE', state / 'before')
    monkeypatch.setattr(script, 'VERSIONS', state / 'versions')
    monkeypatch.setattr(script, 'STATUS', told)
    monkeypatch.setattr(script, 'RUNNER_CONFIG', tmp_path / 'runner.toml')
    (tmp_path / 'runner.toml').write_text('')
    monkeypatch.setattr(script, 'POLL', 0.01)
    monkeypatch.setattr(script, 'signal', SimpleNamespace(SIGTERM=15, signal=lambda *args: None))
    monkeypatch.setattr(script, '_must_be_main', lambda head: None)

    def git(*args: str, cwd: Path | None = None) -> str:
        if args[:1] == ('rev-parse',):
            return 'f' * 40
        return '5' if args[:1] == ('rev-list',) else ''

    def run_check(tree: Path) -> None:
        seen.checked.append(script.HOLD.exists())
        seen.on_check()
        if check_fails:
            raise script.Stop('`make check` failed, so nothing was installed.')

    def switch(target: Path) -> None:
        seen.switched.append((time.time(), script.HOLD.exists()))

    def restart() -> bool:
        seen.restarts += 1
        return True

    seen.on_check = lambda: _say(told, [])
    monkeypatch.setattr(script, '_git', git)
    monkeypatch.setattr(script, '_run_check', run_check)
    monkeypatch.setattr(script, '_tidy', lambda: [])
    monkeypatch.setattr(script, '_uv', lambda *args, **kwargs: None)
    monkeypatch.setattr(script, '_build', lambda work, version, tree: work / 'kairos.whl')
    monkeypatch.setattr(script, '_data', lambda: tmp_path / 'data')
    made = state / 'versions' / 'v' / 'tools' / 'kairos' / 'bin' / 'kairos'
    monkeypatch.setattr(script, '_make_version', lambda wheel, constraints, version: made)
    monkeypatch.setattr(script, '_in_use', lambda: None)
    monkeypatch.setattr(script, '_switch', switch)
    monkeypatch.setattr(script, '_prune', lambda current, before: None)
    monkeypatch.setattr(script, '_restart', restart)
    return script, seen


def test_the_link_does_not_move_while_a_session_is_in_a_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, seen = _stand_in_install(tmp_path, monkeypatch)
    told = tmp_path / 'status.json'

    def busy_then_quiet() -> None:
        _say(told, ['Builder T-1'])  # a session in a long command, as the runner says it

        def release() -> None:
            seen.released = time.time()
            _say(told, [])

        timer = threading.Timer(0.3, release)
        seen.timers.append(timer)
        timer.start()

    seen.on_check = busy_then_quiet
    returns_soon(lambda: script.install(10, False))
    for timer in seen.timers:
        timer.join()
    ((when, _),) = seen.switched
    assert seen.released > 0 and when >= seen.released, (
        'the link moved while the runner said work was at work'
    )
    assert seen.restarts == 1


def test_a_session_still_at_work_after_the_wait_stops_the_install_and_nothing_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, seen = _stand_in_install(tmp_path, monkeypatch)
    told = tmp_path / 'status.json'
    seen.on_check = lambda: _say(told, ['Builder KAI-19'])
    with pytest.raises(script.Stop, match='Builder KAI-19'):
        returns_soon(lambda: script.install(0.05, False))
    assert seen.switched == [] and seen.restarts == 0
    assert not script.HOLD.exists()


def test_with_go_on_the_install_switches_after_the_wait_though_work_is_at_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, seen = _stand_in_install(tmp_path, monkeypatch)
    told = tmp_path / 'status.json'
    seen.on_check = lambda: _say(told, ['Builder KAI-19'])
    returns_soon(lambda: script.install(0.05, True))
    assert len(seen.switched) == 1 and seen.restarts == 1


def test_the_hold_stands_while_make_check_runs_and_is_gone_when_the_install_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, seen = _stand_in_install(tmp_path, monkeypatch)
    returns_soon(lambda: script.install(0, False))
    assert seen.checked == [True], 'the hold must stand before make check runs'
    assert len(seen.switched) == 1
    assert not script.HOLD.exists()


def test_a_failed_check_leaves_no_hold_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, seen = _stand_in_install(tmp_path, monkeypatch, check_fails=True)
    with pytest.raises(script.Stop, match='nothing was installed'):
        returns_soon(lambda: script.install(0, False))
    assert seen.checked == [True]
    assert seen.switched == [] and seen.restarts == 0
    assert not script.HOLD.exists()
