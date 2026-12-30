"""What the tests share: a hub in a temporary folder, one that really listens, and a runner for it."""

import atexit
import fcntl
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jwt
import pytest
import uvicorn
from chrome import PATIENT, Chromium
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_claude import end_recorded
from fastapi.testclient import TestClient

from kairos import crew, hub_api, hub_runner, projects
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions
from kairos.floor import shared as floor_shared
from kairos.hub import Server, make_hub
from kairos.runner import run as runner_run
from kairos.runner import session as runner_session
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.settings import Settings
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key, signed_in

REPO = 'https://github.com/someone/thing.git'
AGENT = Who('agent', 'a laptop')


# What the environment may hold that points at a live factory: its data, its hub, its keys, its doors.
REACHES = (
    'KAIROS_DATA', 'KAIROS_ADDRESS', 'KAIROS_KEY', 'KAIROS_HEADERS', 'KAIROS_ACCESS_TEAM',
    'KAIROS_ACCESS_AUDIENCE', 'KAIROS_OWNER_EMAIL', 'CLAUDE_PLUGIN_OPTION_ADDRESS',
    'CLAUDE_PLUGIN_OPTION_KEY',
)  # fmt: skip
# What the runner hands a command (src/kairos/runner/command.py). `make check` as a phase's command has them,
# and a test must not speak for it: a `retry` that a test's program wrote to KAIROS_RESULT made every passing
# check "could not run" (KAI-358).
COMMAND_NAMES = ('KAIROS_RESULT', 'KAIROS_BRANCHES', 'KAIROS_TICKETS', 'KAIROS_COMMIT', 'KAIROS_TO')
for _name in COMMAND_NAMES:  # gone before any test, fixture or program of the tests runs
    os.environ.pop(_name, None)


# The tests that take longest, by a part of their id: they start first, so that no worker is left with them at
# the end while the others have nothing to do (KAI-361). It changes no test, only when each one starts.
SLOWEST = ('::test_real_uv_',)
WORKERS_ENV = 'KAIROS_TEST_WORKERS'


def pytest_xdist_auto_num_workers() -> int:
    """On how many workers the tests run (`-n auto`): what KAIROS_TEST_WORKERS says, else two fewer than the
    cores this process may use, which leaves room for the hub, the runner and the sessions of the machine."""
    told = os.environ.get(WORKERS_ENV, '')
    if told:
        if not told.isdigit() or not int(told):
            raise pytest.UsageError(f'{WORKERS_ENV} is a number of workers, 1 or more, and not {told!r}.')
        return int(told)
    cores = len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count() or 1
    return cores - 2 if cores > 4 else cores


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    items.sort(key=lambda item: not any(part in item.nodeid for part in SLOWEST))


def commit_led_by_zero(work: Path) -> str:
    """Makes a commit on the branch checked out in `work`, whose short hash is digits alone and starts with 0
    (KAI-256: uv reads such a version's commit as a number). It is the first of the messages `KAI-256 0`,
    `KAI-256 1`, ... whose commit has such a hash, with fixed dates: the same commit on every run, found by a
    search and not by luck. Returns the short hash."""
    dates = {'GIT_AUTHOR_DATE': '2026-01-01T00:00:00Z', 'GIT_COMMITTER_DATE': '2026-01-01T00:00:00Z'}
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com', **dates)
    env.update(GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')

    def git(*args: str) -> str:
        done = subprocess.run(
            ['git', '-C', str(work), *args], capture_output=True, text=True, check=True, env=env
        )
        return done.stdout.strip()

    tree, parent = git('rev-parse', 'HEAD^{tree}'), git('rev-parse', 'HEAD')
    for number in range(100_000):
        made = git('commit-tree', tree, '-p', parent, '-m', f'KAI-256 {number}')
        if re.fullmatch(r'0[0-9]{6}', made[:7]):
            git(
                'update-ref', 'HEAD', made
            )  # the tree is the same, so the files and the index stay as they are
            return made[:7]
    raise AssertionError('no commit of digits alone, starting with 0, was found')


def shelter(folder: Path, env: pytest.MonkeyPatch) -> Path:
    """The home folder, the runner's file and the data are in `folder`; what points at a hub is taken away.
    `env` is the patch that holds the change: the fixture's own, or a test's (a test that calls it again with
    live values set, and whose undo then brings those back)."""
    home = folder / 'home'
    home.mkdir(parents=True, exist_ok=True)
    env.setenv('HOME', str(home))
    env.setenv('KAIROS_RUNNER', str(folder / 'runner.toml'))
    for name in (
        *REACHES,
        *COMMAND_NAMES,
        'CLAUDE_CONFIG_DIR',
        'TMUX',
    ):  # the data folder is then the home folder's; no agent may see a KAIROS name
        env.delenv(name, raising=False)
    # Git's settings come from the test's own home folder only. A machine may give git its settings in the
    # environment (a cloud does, with rewrites of addresses and helpers): the tests must not depend on them.
    for name in [name for name in os.environ if name.startswith('GIT_CONFIG')]:
        env.delenv(name, raising=False)
    env.setenv('GIT_CONFIG_NOSYSTEM', '1')  # no /etc/gitconfig either: the same on every machine
    return home


ROOT_NAME = f'kairos-tests-{os.getuid()}'  # the one folder of this user's tests make, in the temporary folder
RUN_ENV = 'KAIROS_TESTS_RUN'  # this run's folder, handed on to the workers of a parallel run
# A tmux socket's whole path, as tmux sees it with links followed, fits in this: a Mac allows 104, Linux 108.
SOCKET_ROOM = 100
# A run's folder, a test's in it, then tmux's own folder and its socket.
_SOCKET_TAIL = len(f'/r12345678/t12345678/tmux-{os.getuid()}/default')
_run: Path | None = None
_run_lock: int | None = None  # held open by the process that made the run: the lock says the run is going on


def _end_tmux(folder: Path) -> None:
    """Ends the tmux server on this folder's own socket, if one is there, and removes this folder only."""
    socket_path = folder / f'tmux-{os.getuid()}' / 'default'
    if socket_path.exists() and shutil.which('tmux'):
        subprocess.run(['tmux', '-S', str(socket_path), 'kill-server'], capture_output=True, timeout=30)
    shutil.rmtree(folder, ignore_errors=True)


def _ends_cut_off_runs(root: Path) -> None:
    """Removes what a run left when it was cut off: a run whose process is gone holds no lock. A folder can go
    away at any step here: its own run ended, or another run that starts removed it first."""
    for entry in os.scandir(root):
        if not (entry.is_dir(follow_symlinks=False) and entry.name.startswith('r')):
            continue
        try:
            fd = os.open(Path(entry.path) / 'lock', os.O_RDONLY)
        except (
            FileNotFoundError
        ):  # made, and not yet locked, by a run starting now: only an old one is cut off
            with suppress(FileNotFoundError):
                if time.time() - entry.stat(follow_symlinks=False).st_mtime > 600:
                    shutil.rmtree(entry.path, ignore_errors=True)
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            continue  # a run is going on in it: not ours to touch
        try:
            with suppress(FileNotFoundError):
                for child in os.scandir(entry.path):
                    if child.is_dir(follow_symlinks=False):
                        _end_tmux(Path(child.path))  # a tmux server the cut-off test left is ended first
            shutil.rmtree(entry.path, ignore_errors=True)
        finally:
            os.close(fd)


def _end_run(run: Path) -> None:
    """When the run ends, any server still on its socket is ended, and then the run's folder is gone."""
    for child in run.iterdir():
        if child.is_dir() and not child.is_symlink():
            _end_tmux(child)
    shutil.rmtree(run, ignore_errors=True)


def root_of_tests(temporary: str, name: str = ROOT_NAME) -> Path:
    """The one folder of this user's tests: in the temporary folder, unless a tmux socket inside it would be
    too long, as on a Mac, where it is /private/var/folders/...; then in /tmp. It is this user's alone: one
    that somebody else made, or could reach, is refused, not used."""
    base = os.path.realpath(temporary)
    if len(base) + len(name) + 1 + _SOCKET_TAIL > SOCKET_ROOM:
        base = os.path.realpath('/tmp')
    root = Path(base) / name
    root.mkdir(mode=0o700, exist_ok=True)
    state = os.lstat(root)
    if not stat.S_ISDIR(state.st_mode) or state.st_uid != os.getuid() or state.st_mode & 0o077:
        raise RuntimeError(f'{root} is not a folder of this user alone: others could reach it. Remove it.')
    return root


def run_folder() -> Path:
    """This run's folder: one for the whole run, in the temporary folder, and gone when the run ends.
    Every temporary folder of the tests is made inside it. A parallel run's workers find it in the
    environment and do not make a folder of their own."""
    global _run, _run_lock
    if _run is not None:
        return _run
    shared = os.environ.get(RUN_ENV)
    if shared and Path(shared).is_dir():
        _run = Path(shared)
    else:
        root = root_of_tests(tempfile.gettempdir())
        _ends_cut_off_runs(root)
        _run = Path(tempfile.mkdtemp(prefix='r', dir=root))  # short: a tmux socket's path has a limit
        # Locked first, and only then named `lock`: a `lock` that nobody holds is always of a run that was cut
        # off, and never of one that is starting (KAI-437).
        _run_lock = os.open(_run / 'lock.new', os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(_run_lock, fcntl.LOCK_EX)
        os.rename(_run / 'lock.new', _run / 'lock')
        os.environ[RUN_ENV] = str(_run)
        atexit.register(_end_run, _run)
    tempfile.tempdir = str(_run)  # what tempfile makes with no folder given goes in this run's folder
    os.environ['TMPDIR'] = str(_run)
    return _run


run_folder()  # before any test: the temporary folder is this run's, whatever the environment says


@contextmanager
def sheltered(folder: Path) -> Generator[Path]:
    """A shelter of its own: its changes are in a patch that a test's own `monkeypatch.undo()` does not reach.
    tmux gets a folder of its own in this run's folder, short enough for its socket path, so no test
    reaches the default server. When the shelter ends, only that folder's server is ended, and only that
    folder is removed."""
    tmux = Path(tempfile.mkdtemp(prefix='t', dir=run_folder()))  # short: a tmux socket's path has a limit
    try:
        with pytest.MonkeyPatch.context() as env:
            env.setenv('TMUX_TMPDIR', str(tmux))
            yield shelter(folder, env)
    finally:
        _end_tmux(tmux)


@pytest.fixture(autouse=True)
def own_folder(tmp_path: Path) -> Generator[Path]:
    """No test reaches the live folder or the live hub, whatever it forgets, and whatever the environment
    holds. The home folder and the runner's file are in this test's folder, so a runner without a root, a `~`
    in a path, or a program a test starts all land here."""
    with sheltered(tmp_path) as home:
        yield home


# What Kairos does again by itself after a while, when the quick way did not work, each after 15 to 45
# seconds. A module, and the name in it of that while.
SECOND_WAYS = (
    (runner_run, 'REPORT'),
    (runner_session, 'NOTHING_FOLLOWS'),
    (floor_jobs, 'AGAIN'),
    (floor_orchestrator, 'QUIET'),
    (hub_api, 'NEWS_WAIT'),
    (hub_runner, 'ANSWER_WAIT'),
)


@pytest.fixture(autouse=True)
def no_second_way(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test waits long, for a busy machine. Without this, one whose quick way is broken would wait for the
    slow one, and pass. A test of a slow way sets its time itself (KAI-361)."""
    for module, name in SECOND_WAYS:
        monkeypatch.setattr(module, name, 3600.0)


@pytest.fixture(scope='session', autouse=True)
def chromium(tmp_path_factory: pytest.TempPathFactory) -> Generator[Chromium]:
    """The one Chromium of this test process. The first page test that needs it starts it; the tests end it.
    A test that never needs one never starts one (KAI-258)."""
    one = Chromium(tmp_path_factory.mktemp('chromium'))
    yield one
    one.close()


@pytest.fixture(scope='session')
def empty_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The database that Kairos itself makes in a new folder, made once for each test process: making it takes
    longer than most tests, and it is the same each time (KAI-361)."""
    folder = tmp_path_factory.mktemp('empty')
    Store(folder).close()  # closed: all of it is in this one file
    return folder / 'kairos.sqlite'


@pytest.fixture
def store(tmp_path: Path, empty_database: Path) -> Generator[Store]:
    """The database of a hub that is new, opened as the hub opens it. How a new one is made is held by the
    tests that open a `Store` on an empty folder themselves, as those of test_database_version.py."""
    data = tmp_path / 'data'
    data.mkdir(mode=0o700)
    shutil.copy(empty_database, data)
    one = Store(data)
    yield one
    one.close()


@pytest.fixture
def asked_before(store: Store) -> None:
    """Each session counts as asked for its result already (KAI-423), so one without a result ends at the end
    of its turn: for a test of what comes with that end, or after it. In the database, so that no session of a
    runner is quicker."""
    store.run(
        'CREATE TRIGGER asked_before AFTER INSERT ON sessions BEGIN'
        ' UPDATE sessions SET asked_result = 1 WHERE id = NEW.id; END'
    )


@pytest.fixture
def project(store: Store) -> str:
    # No phases: most tests are of the rules around them. Those a new project gets: test_flow_repairs.py.
    projects.create(store, OWNER, 'thing', 'Thing', 'Does things.', REPO, {'prefix': 'T', 'phases': {}})
    return 'thing'


@dataclass
class Hub:
    """A browser signed in as the owner, and whatever else calls."""

    store: Store
    web: TestClient

    def key(self, kind: str, name: str = 'laptop', project: str | None = None) -> dict[str, str]:
        return {'Authorization': f'Bearer {make_key(self.store, kind, name, project)}'}


@pytest.fixture
def hub(store: Store, tmp_path: Path) -> Generator[Hub]:
    app = make_hub(Settings(data=tmp_path / 'data', address='http://testserver'), store, ticks=3600)
    with TestClient(app, headers={'X-Kairos': '1'}) as web:
        web.post('/api/sign-in', json={'key': make_key(store, 'owner', 'owner')}).raise_for_status()
        yield Hub(store, web)


type Sign = Callable[..., str]


@pytest.fixture
def access(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, Sign, list[int]]:
    """A hub behind Cloudflare Access, with a stand-in for Cloudflare's keys."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    known = {
        **json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key())),
        'kid': 'one',
        'alg': 'RS256',
    }
    fetched: list[int] = []

    def fetch(_: object) -> Row:
        fetched.append(1)
        return {'keys': [known]}

    monkeypatch.setattr(jwt.PyJWKClient, 'fetch_data', fetch)
    told = Settings(
        data=tmp_path / 'data', address='http://testserver', access_team='team', access_audience='aud',
        owner_email='ada@example.com',
    )  # fmt: skip

    def sign(kid: str = 'one', **other: object) -> str:
        """Good for an hour, far longer than any test: it ends by the clock, and with a minute it ended in the
        middle of a test on a busy machine (KAI-431). `exp=None` leaves the end out altogether."""
        says = {
            'email': 'Ada@example.com', 'aud': 'aud', 'iss': 'https://team.cloudflareaccess.com',
            'exp': time.time() + 3600, **other,
        }  # fmt: skip
        kept = {name: value for name, value in says.items() if value is not None}
        return jwt.encode(kept, private, algorithm='RS256', headers={'kid': kid})

    return TestClient(make_hub(told, store, ticks=3600)), sign, fetched


@dataclass
class People:
    """A hub behind Access, where each browser is signed in with its own address."""

    store: Store
    app: Any
    sign: Sign
    ids: dict[str, str] = field(default_factory=dict)

    def web(self, name: str) -> TestClient:
        told = {'X-Kairos': '1', 'Cf-Access-Jwt-Assertion': self.sign(email=f'{name}@example.com')}
        return TestClient(self.app, headers=told)

    def invite(self, name: str, **roles: str) -> TestClient:
        """`roles`: member or guest, by project."""
        self.ids[name] = crew.invite(self.store, OWNER, f'{name}@example.com', name.title())['id']
        for project, role in roles.items():
            crew.let_into(self.store, OWNER, self.ids[name], project, role)
        return self.web(name)

    def who(self, name: str) -> Who:
        return signed_in(self.store, f'{name}@example.com') or pytest.fail(f'{name} was not invited')


@pytest.fixture
def people(store: Store, access: tuple[TestClient, Sign, list[int]]) -> People:
    """The owner is ada."""
    return People(store, access[0].app, access[1])


@contextmanager
def listening(app: Any) -> Generator[str]:
    """The hub, or a stand-in for what is in front of it, on a real port."""
    told = uvicorn.Config(app, log_level='warning', timeout_graceful_shutdown=1)
    store = getattr(app.state, 'store', None)
    server = Server(told, store) if store else uvicorn.Server(told)
    with socket.socket() as ours:  # stays open, so that no other program gets the port before the hub does
        ours.bind(('127.0.0.1', 0))
        thread = threading.Thread(target=server.run, args=([ours],))
        thread.start()
        try:
            until(lambda: server.started)
            yield f'http://127.0.0.1:{ours.getsockname()[1]}'
        finally:
            server.should_exit = True
            thread.join()


@pytest.fixture
def address(store: Store, tmp_path: Path) -> Generator[str]:
    with listening(make_hub(Settings(data=tmp_path / 'data'), store, ticks=3600)) as one:
        yield one


def patient_plugin(folder: Path) -> Path:
    """The plugin's programs, copied into this new folder, with one difference: the 3 seconds that git, and
    the hub at a session's start, have to answer are PATIENT here. In the plugin they stay: they keep a
    person's session from being held up. On a busy machine git can take longer, and then the start of a
    session says nothing (KAI-361)."""
    shutil.copytree(Path(__file__).parents[1] / 'plugin' / 'bin', folder)
    for name, limit, times in (('origin.py', 'wait: float = ', 2), ('start.py', 'timeout=', 1)):
        text = (folder / name).read_text()
        found = text.count(f'{limit}3)')
        assert found == times, f'{name} has another limit than the one that is lengthened here'
        (folder / name).write_text(text.replace(f'{limit}3)', f'{limit}{PATIENT})'))
    return folder


def until(true: Callable[[], Any], wait: float = PATIENT) -> Any:
    """What `true` gives, as soon as it gives something. See PATIENT for how long."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if found := true():
            return found
        time.sleep(0.03)
    raise AssertionError('It did not happen in time.')


def git(folder: Path, *words: str) -> str:
    who = {'GIT_AUTHOR_NAME': 'T', 'GIT_AUTHOR_EMAIL': 't@example.com', 'GIT_COMMITTER_NAME': 'T'}
    env = {**os.environ, **who, 'GIT_COMMITTER_EMAIL': 't@example.com', 'GIT_CONFIG_GLOBAL': '/dev/null'}
    done = subprocess.run(
        ['git', '-C', str(folder), *words], capture_output=True, text=True, check=True, env=env
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository's server, with one commit on main."""
    bare, work = tmp_path / 'server.git', tmp_path / 'first'
    work.mkdir()
    git(work, 'init', '-q', '-b', 'main')
    (work / 'README.md').write_text('# Thing\n')
    git(work, 'add', 'README.md')
    git(work, 'commit', '-q', '-m', 'First')
    git(tmp_path, 'clone', '-q', '--bare', str(work), str(bare))
    return bare


@dataclass
class Floor:
    store: Store
    runner: Runner
    log: Path
    root: Path
    thread: threading.Thread | None = None  # the runner's loop, which ends with `runner.over`

    def session(self, id: str) -> Row:
        return floor_shared.session(self.store, id)

    def reaches(self, id: str, state: str) -> Row:
        return until(lambda: (one := self.session(id))['state'] == state and one)

    def started(self) -> list[Row]:
        """What each made-up agent wrote as it began. A line without its end is not whole yet."""
        lines = self.log.read_text().splitlines(keepends=True) if self.log.exists() else []
        return [json.loads(line) for line in lines if line.endswith('\n')]

    def lines(self, id: str) -> list[str]:
        return [line['text'] for line in sessions.log(self.store, OWNER, id)]


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    bin = tmp_path / 'bin'
    bin.mkdir()
    program = bin / 'claude'
    program.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).parent / "fake_claude.py"}" "$@"\n'
    )
    program.chmod(0o755)
    hooks = tmp_path / 'hooks'  # the groups of the hooks the made-up agent starts, by number
    monkeypatch.setenv('PATH', f'{bin}:{os.environ["PATH"]}')
    monkeypatch.setenv('FAKE_LOG', str(tmp_path / 'claude.log'))
    monkeypatch.setenv('FAKE_HOOKS', str(hooks))
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'left behind')
    monkeypatch.setenv('CLAUDECODE', '1')
    yield tmp_path / 'claude.log'
    # After the runner and its agents (they end first, as they use this one): a made-up agent ended hard did
    # not end its hooks, so the test does, by their numbers, and checks that none of them is alive.
    end_recorded(hooks)


@pytest.fixture
def go(store: Store, address: str, repo: Path, tmp_path: Path, fake: Path) -> Generator[Callable[..., Floor]]:
    projects.create(store, OWNER, 'thing', 'Thing', '', str(repo), {'prefix': 'T'})
    threads: list[tuple[Runner, threading.Thread]] = []

    def begin(key: str = '', **more: object) -> Floor:
        key = key or make_key(store, 'machine', 'box')  # a runner begun again may keep its key
        told = {
            'repos': (str(repo).lower().removesuffix('.git'),),
            'root': tmp_path / 'kairos',
            # The stand-in Claude reads what the tests set for it: a machine names that for its sessions. Its
            # PATH too: a program started after a test is over must find the stand-in, not the real Claude.
            'environment': {
                **{k: v for k, v in os.environ.items() if k.startswith('FAKE_')},
                'PATH': os.environ['PATH'],
            },
            **more,
        }
        runner = Runner(Config(address, key, name='Big Box', kind='server', **told))
        thread = threading.Thread(target=runner.run)
        thread.start()
        threads.append((runner, thread))
        until(lambda: any(m['on'] and m['report'].get('plan') for m in _reported(store, runner)))
        return Floor(store, runner, fake, tmp_path / 'kairos', thread)

    yield begin
    for runner, thread in threads:
        runner.over.set()
        thread.join(30)
        assert not thread.is_alive(), 'The runner did not end in 30 s: a test left it at work.'


def _reported(store: Store, runner: Runner) -> list[Row]:
    if runner._state and not any(m['report'].get('plan') for m in floor_machines.machines(store)):
        runner.report()
    return floor_machines.machines(store)


BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}  # what a machine that is on says of itself


def orchestrator(store: Store, project: str = 'thing') -> Who:
    """The session of the project's orchestrator. The owner says hello to it, on
    a machine that is on: one named box says it is there when no machine did yet."""
    if not store.one('SELECT 1 FROM machines'):
        sessions.hello(store, 'box', BOX)
    if floor_orchestrator.orchestrator(store, project) is None:
        floor_orchestrator.talk(store, OWNER, project, 'Hello')
    one = floor_orchestrator.orchestrator(store, project) or pytest.fail('the orchestrator is not there')
    return Who('agent', 'orchestrator', project, one['id'])


def orchestrator_key(store: Store, project: str = 'thing') -> dict[str, str]:
    """What the orchestrator's session signs in with at a tool: the key its machine gets for it."""
    one = floor_shared.session(store, orchestrator(store, project).session or '')
    return {'Authorization': f'Bearer {sessions.new_key(store, one["machine"], one["id"])}'}


def opts(*labels: str) -> list[dict[str, str]]:
    """Answers as `ask_owner` takes them: a label, and a sentence that says what happens."""
    return [
        {'label': label, 'description': f'Then it is {label.strip().lower() or "so"}.'} for label in labels
    ]


def clone_of_main(folder: Path, files: dict[str, str] | None = None) -> Path:
    """The runner's own clone of a project, as a git repository with one commit: main, at HEAD. A session's
    memory is read from it, so a start needs one (see `claude_code._memory`)."""
    folder.mkdir(parents=True, exist_ok=True)
    for rel, text in (files or {'README.md': 'A project.\n'}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    git = ['git', '-C', str(folder), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
    subprocess.run([*git, 'init', '-q'], check=True)
    subprocess.run([*git, 'add', '-A'], check=True)
    subprocess.run([*git, '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'main'], check=True)
    return folder
