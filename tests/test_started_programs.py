"""What a program the runner starts really gets.

Each road below starts a program with made-up values in the runner's environment. The program is a
stand-in that writes down its own environment, so the test reads what the program really got, not what a
function was handed. `PLACES` names every place under src/kairos/runner that starts a program: either it gets
what a session is given (`GIVEN`), or it is the runner's own (`OWN`), with the reason. A start that is not
named fails the scan, so a new start without a choice fails by itself.
"""

import ast
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import test_session_environment as session_tests
from conftest import Floor, until
from test_git_folders import made_project

import kairos.runner as runner_package
from kairos.errors import Refused
from kairos.runner import reading, slot_git, workspace
from kairos.runner.agents import Order
from kairos.runner.agents.claude_cloud import ClaudeCloud, Screen, Shown
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.runner.session import Running
from kairos.runner.slots import Stand
from kairos.runner.workspace import Workspaces
from kairos.who import OWNER

# Made up: none of these is a value of a real machine. The runner's environment holds all of them.
MADE_UP = {
    'SSH_AUTH_SOCK': '/tmp/made-up/agent.sock',
    'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/tmp/made-up/bus',
    'XDG_RUNTIME_DIR': '/tmp/made-up/runtime',
    'MADE_UP_SECRET': 'made-up-secret-value',
    'HTTPS_PROXY': 'http://proxy.example:3128',  # a machine's way out is given to a session
}
LEAKS = ('SSH_AUTH_SOCK', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR', 'MADE_UP_SECRET')

GIVEN, OWN = 'gets the list', "the runner's own"


class Stands:
    """Stand-in programs. Each one writes its environment to a file of its own, then does its `body`. The real
    `env` and `git` are resolved before PATH is changed, so a stand-in never runs itself."""

    def __init__(self, root: Path) -> None:
        self.root, self.bin, self.dump = root, root / 'bin', root / 'dump'
        self.bin.mkdir(parents=True)
        self.dump.mkdir()
        self.real_env = shutil.which('env')
        self.real_git = shutil.which('git')
        assert self.real_env and self.real_git

    def add(self, name: str, body: str = '') -> Path:
        path = self.bin / name
        path.write_text(
            f'#!/bin/sh\n{self.real_env} > {self.dump}/{name}.$$.env\n'
            f'echo "$*" > {self.dump}/{name}.$$.args\n{body}'
        )
        path.chmod(0o755)
        return path

    def wrap_git(self) -> None:
        """A git that writes its environment and then is the real git. Call it after any set-up of git."""
        self.add('git', f'exec {self.real_git} "$@"')

    def seen(self, name: str) -> list[dict[str, str]]:
        found = [
            dict(line.split('=', 1) for line in file.read_text().splitlines() if '=' in line)
            for file in sorted(self.dump.glob(f'{name}.*.env'))
        ]
        return [env for env in found if env]  # a file is made before the program writes it

    def with_words(self, name: str, word: str) -> list[dict[str, str]]:
        """What the stand-ins of `name` wrote down when one of their words was `word`."""
        return [
            dict(
                line.split('=', 1)
                for line in file.with_suffix('.env').read_text().splitlines()
                if '=' in line
            )
            for file in sorted(self.dump.glob(f'{name}.*.args'))
            if word in file.read_text().split()
        ]

    def wait(self, name: str, count: int = 1) -> list[dict[str, str]]:
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if len(found := self.seen(name)) >= count:
                return found
            time.sleep(0.05)
        raise AssertionError(f'{name} was not started')


@pytest.fixture
def stands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Stands]:
    for name, value in MADE_UP.items():
        monkeypatch.setenv(name, value)
    made = Stands(tmp_path / 'stands')
    monkeypatch.setenv('PATH', f'{made.bin}:{os.environ["PATH"]}')
    yield made


def config(**more: object) -> Config:
    return Config(address='http://hub.example', key='kairos_machine_made-up', repos=(), **more)  # type: ignore[arg-type]


def order_for(folder: Path, given: dict[str, str]) -> Order:
    notes = folder / 'notes'
    notes.mkdir(parents=True, exist_ok=True)
    return Order(
        's-1', 'Builder', 'builder', 'text', folder, notes, 'http://hub.example', 'kairos_agent_x', {}, given
    )


def real_git(*words: str, cwd: Path) -> None:
    subprocess.run(
        ['git', '-C', str(cwd), '-c', 'user.name=Made Up', '-c', 'user.email=made@up.example', *words],
        check=True,
        capture_output=True,
    )


def no_leaks(seen: list[dict[str, str]]) -> list[str]:
    return [name for name in LEAKS if any(name in env for env in seen)]


def test_a_session_woken_up_starts_with_none_of_the_leaks(
    stands: Stands, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The road that follows a session again: `_look` builds the order and `Running` starts the program."""
    program = stands.add('session-program')

    class Away(ClaudeCode):
        def away(self, order: Order) -> bool:
            return True

        def command(self, order: Order) -> list[str]:
            return [str(program)]

    root = tmp_path / 'kairos'
    begun = root / 'sessions' / 'sess-1' / 'begun'
    begun.parent.mkdir(parents=True)
    begun.write_text(json.dumps({'agent': 'claude-code', 'folder': str(tmp_path), 'first': ''}))
    runner = Runner(config(root=root), {'claude-code': Away()})
    monkeypatch.setattr(runner, 'tell', lambda *_: '')
    runner._look({'session': 'sess-1'})
    try:
        seen = stands.wait('session-program')
    finally:
        runner.running['sess-1'].stop()

    assert not no_leaks(seen)
    assert 'PATH' in seen[0]


def test_the_cloud_helper_and_what_it_starts_have_none_of_the_leaks(stands: Stands, tmp_path: Path) -> None:
    """The helper is started with what a session is given. It then runs git and `claude -p --cloud`: both
    are given what the helper has. The helper writes its own environment down too."""
    root, remote = made_project(tmp_path)
    folder = Workspaces(root).for_branch('thing', remote, 'main', 'story/T-1')  # a worktree the runner keeps
    notes = folder / 'notes'  # as order_for makes it
    notes.mkdir()
    stands.add('claude')
    stands.wrap_git()
    child = (
        'import json, os, sys\n'
        'from pathlib import Path\n'
        'from kairos.runner.agents.claude_cloud import Cloud\n'
        'folder, notes = Path(sys.argv[1]), Path(sys.argv[2])\n'
        "(notes / 'helper.json').write_text(json.dumps(dict(os.environ)))\n"
        'cloud = Cloud(folder, notes, dict(os.environ))\n'
        "cloud.git('status', '--porcelain')\n"
        "cloud.id = 'cloud-1'\n"
        "cloud.unsent = ['words']\n"
        'cloud.send()\n'
    )

    class Helper(ClaudeCloud):
        def command(self, order: Order) -> list[str]:
            return [sys.executable, '-I', '-c', child, str(order.folder), str(order.notes)]

    Running(Helper(), order_for(folder, config().session_environment()), lambda *_: '')
    helper = _wait_json(notes / 'helper.json')
    claude, git = stands.wait('claude'), stands.wait('git')

    assert not [name for name in LEAKS if name in helper]
    assert 'PATH' in helper
    assert not no_leaks(claude) and not no_leaks(git)


def _wait_json(file: Path) -> dict[str, str]:
    """What a program wrote down: read once it is whole, since the program may still be writing it."""
    end = time.monotonic() + 30
    while time.monotonic() < end:
        with contextlib.suppress(OSError, ValueError):
            return json.loads(file.read_text())
        time.sleep(0.05)
    raise AssertionError(f'{file.name} was not written')


def test_the_cloud_window_and_its_tmux_server_have_none_of_the_leaks(stands: Stands, tmp_path: Path) -> None:
    """A window of a cloud session: its program has none of them, and the tmux server it is made by is started
    with what a session is given. A window that a session makes later inherits the server's environment."""
    program = stands.add('window-program')
    notes, folder = tmp_path / 'notes', tmp_path / 'work'
    notes.mkdir()
    folder.mkdir()
    name = 'kai226-window'
    screen = Screen(name, folder, notes, config().session_environment(), [str(program)])
    try:
        screen.open()
        seen = stands.wait('window-program')
        server = subprocess.run(['tmux', 'show-environment', '-g'], capture_output=True, text=True).stdout
    finally:
        Shown(name).close()

    names = [line.split('=', 1)[0] for line in server.splitlines() if '=' in line]
    assert not [name for name in LEAKS if name in names]  # the server that makes the windows
    assert not no_leaks(seen)  # the program in the window


def test_the_challengers_file_server_started_for_its_check_has_none_of_the_leaks(
    stands: Stands, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start check of a challenger's file server: it is started as the check starts it, and it exits at
    once, so the check refuses. What it wrote down is what the server really got."""
    server = stands.add('file-server')
    monkeypatch.setattr(reading, 'command', lambda git_dir, commit: [str(server)])
    with pytest.raises(Refused):
        reading.probe(tmp_path, 'a' * 40, config().session_environment())

    seen = stands.wait('file-server')
    assert not no_leaks(seen)
    assert 'PATH' in seen[0]


def test_the_reading_git_has_none_of_the_leaks(stands: Stands, tmp_path: Path) -> None:
    """The commit a challenger reads is asked from git with a narrow environment: PATH and git's settings."""
    stands.wrap_git()
    with pytest.raises(Refused):
        reading.tip(tmp_path)  # not a repository: refused, but git was started

    seen = stands.wait('git')
    assert not no_leaks(seen)


def test_the_check_of_a_push_has_none_of_the_leaks_and_the_push_works(stands: Stands, tmp_path: Path) -> None:
    """The check the setup page shows: a dry-run push, given what a session is given. It works on a repository
    on this machine with no agent, and the check says nothing is wrong."""
    remote, work = tmp_path / 'remote.git', tmp_path / 'work' / 'thing' / 'main'
    subprocess.run(['git', 'init', '--bare', '--quiet', str(remote)], check=True)
    work.parent.mkdir(parents=True)
    subprocess.run(['git', 'clone', '--quiet', str(remote), str(work)], check=True, capture_output=True)
    (work / 'file.txt').write_text('made up\n')
    real_git('add', 'file.txt', cwd=work)
    real_git('commit', '--quiet', '-m', 'one', cwd=work)
    stands.wrap_git()

    problem = Workspaces(tmp_path / 'work').cannot_push('thing', str(remote), config().session_environment())

    assert problem == ''
    assert not no_leaks(stands.wait('git'))


def test_the_runner_looks_at_claude_with_what_a_session_is_given(stands: Stands, tmp_path: Path) -> None:
    """The two looks at Claude Code, as the runner makes them: its version, sign-in, plan and sessions."""
    stands.add('claude')
    runner = Runner(config(root=tmp_path / 'kairos'), {'claude-code': ClaudeCode()})
    runner._look_at_plan()
    runner._others()

    seen = stands.wait('claude', count=4)
    assert not no_leaks(seen)
    assert all('PATH' in env for env in seen)


def test_the_setup_check_of_a_push_has_none_of_the_leaks(stands: Stands, tmp_path: Path) -> None:
    """The settings page's check, as the runner makes it: `_branches` asks the repository's server, for each
    project, with what a session is given. Its dry-run push is the one that is checked here."""
    remote, work = tmp_path / 'remote.git', tmp_path / 'work' / 'thing' / 'main'
    subprocess.run(['git', 'init', '--bare', '--quiet', str(remote)], check=True)
    work.parent.mkdir(parents=True)
    subprocess.run(['git', 'clone', '--quiet', str(remote), str(work)], check=True, capture_output=True)
    (work / 'file.txt').write_text('made up\n')
    real_git('add', 'file.txt', cwd=work)
    real_git('commit', '--quiet', '-m', 'one', cwd=work)
    stands.wrap_git()
    runner = Runner(config(root=tmp_path / 'work'), {})
    runner._projects = [{'id': 'thing', 'repo': str(remote), 'branch': 'main', 'closed': []}]

    runner._branches()

    assert runner._setup['thing']['push'] == ''
    pushes = stands.with_words('git', 'push')
    assert pushes
    assert not [name for name in LEAKS if any(name in env for env in pushes)]


def test_the_runners_own_git_keeps_the_runners_environment(stands: Stands, tmp_path: Path) -> None:
    """The runner's clone of a project is cloned and fetched with the runner's own environment, as before.
    On a Mac that is where the agent of the owner's login is. This road proves it is the runner's."""
    remote = tmp_path / 'remote.git'
    subprocess.run(['git', 'init', '--bare', '--quiet', str(remote)], check=True)
    stands.wrap_git()

    Workspaces(tmp_path / 'work').refresh('thing', str(remote))

    seen = stands.wait('git')
    assert all('SSH_AUTH_SOCK' in env for env in seen)


def test_the_runners_own_git_in_a_session_folder_keeps_the_runners_environment(
    stands: Stands, tmp_path: Path
) -> None:
    """Reading a session's folder for its address and branch: the runner's own git, with the runner's own
    environment, through the git folder the runner owns for that folder. This road proves the environment."""
    root, remote = made_project(tmp_path)
    folder = Workspaces(root).for_branch('thing', remote, 'main', 'story/T-1')
    stands.wrap_git()

    class Lists(ClaudeCode):
        def others(self, environment: dict[str, str], ask: object = None) -> list:
            return [{'id': 'other-1', 'name': '', 'state': 'working', 'waiting': '', 'folder': str(folder)}]

    runner = Runner(config(root=root), {'claude-code': Lists()})
    rows = runner._others() or []

    assert rows and rows[0]['id'] == 'other-1' and rows[0]['branch'] == 'story/T-1'
    seen = stands.wait('git', count=2)
    assert all('SSH_AUTH_SOCK' in env for env in seen)


def test_the_settings_check_reads_main_with_the_runners_own_git(stands: Stands, tmp_path: Path) -> None:
    """The settings of the main branch are read out of git's own store, to check a branch: the runner's own
    git, with the runner's own environment, as before. Only the bytes of one object are read; no session and
    no code of a branch runs here. This road proves the runner's environment is the one."""
    main = tmp_path / 'main'
    main.mkdir()
    real_git('init', '--quiet', cwd=main)
    (main / 'settings.txt').write_bytes(b'made up\n')
    real_git('add', 'settings.txt', cwd=main)
    real_git('commit', '--quiet', '-m', 'made up', cwd=main)
    sha = subprocess.run(
        ['git', '-C', str(main), 'rev-parse', 'HEAD:settings.txt'], capture_output=True, text=True, check=True
    ).stdout.strip()
    stands.wrap_git()

    assert Workspaces(tmp_path / 'work')._object(main, sha) == b'made up\n'

    seen = stands.wait('git')
    assert all('SSH_AUTH_SOCK' in env for env in seen)


def test_connect_runs_claude_in_the_persons_own_environment(stands: Stands) -> None:
    """`kairos connect` is run by the person at the machine, in their own environment: it installs the
    plugin for that user. This road proves the runner's environment is the one."""
    stands.add('claude')

    ClaudeCode().connect('http://hub.example', 'kairos_machine_made-up')

    seen = stands.wait('claude', count=4)
    assert all('SSH_AUTH_SOCK' in env for env in seen)


# Every place under src/kairos/runner that starts a program, by file and function: how it is chosen, the road
# test that starts it, and the reason for the runner's own. The road tests above are the proof of each.
PLACES: dict[tuple[str, str], tuple[str, str, str]] = {
    ('slots.py', 'Ctl.start'): (
        OWN,
        'test_a_place_is_started_by_systemd_with_the_runners_own_environment_only',
        "The runner's own systemctl for a place's unit. The unit's program gets the environment its unit "
        'file gives, not the one of the runner.',
    ),
    ('slots.py', 'Ctl.stop'): (
        OWN,
        'test_a_place_is_started_by_systemd_with_the_runners_own_environment_only',
        "The runner's own systemctl, to stop a place's unit. It starts no session.",
    ),
    ('slots.py', 'Ctl.status'): (
        OWN,
        'test_a_place_is_started_by_systemd_with_the_runners_own_environment_only',
        "The runner's own systemctl, to read how a place's unit ended. It starts no session.",
    ),
    ('slot.py', 'serve'): (
        GIVEN,
        'test_a_slot_starts_with_none_of_the_leaks',
        'Starts claude with the environment the runner sent in its start, and no other.',
    ),
    ('slot_git.py', 'run_group'): (
        GIVEN,
        'test_the_git_of_the_session_side_takes_no_ext_protocol_and_never_prompts',
        "A verb of the session side's git, run by the place as the session user, with the environment the "
        'place gives it and no other (slot_git.py).',
    ),
    ('slots.py', 'Stand._launch'): (
        OWN,
        'test_a_slot_starts_with_none_of_the_leaks',
        "The runner's own start of systemd-run: it needs the runner's environment to reach the user's "
        'systemd. What it starts, the slot, gets only the way to find programs (env -i).',
    ),
    ('slots.py', 'Ctl.installed'): (
        OWN,
        'test_a_place_is_started_by_systemd_with_the_runners_own_environment_only',
        "The runner's own `systemctl cat` of a unit, to see that systemd knows it. It starts no session.",
    ),
    ('slot.py', '_once'): (
        GIVEN,
        'test_a_slot_starts_with_none_of_the_leaks',
        'Starts claude for one look at it (its version, sign-in, plan) with the environment the runner sent, '
        "and the place's own home and path in place of the runner's.",
    ),
    ('slots.py', 'Stand.there'): (
        OWN,
        'test_a_slot_starts_with_none_of_the_leaks',
        "The runner's own probe of systemd-run, which runs `true` in a scope to see that there is one.",
    ),
    ('slots.py', '_systemctl'): (
        OWN,
        'test_a_slot_starts_with_none_of_the_leaks',
        "The runner's own systemctl of this user, to see or to stop a scope the runner made. "
        'It starts no session.',
    ),
    ('session.py', 'Running.__init__'): (
        GIVEN,
        'test_a_session_woken_up_starts_with_none_of_the_leaks',
        '',
    ),
    ('agents/claude_cloud.py', '_git_in'): (
        GIVEN,
        'test_the_cloud_helper_and_what_it_starts_have_none_of_the_leaks',
        '',
    ),
    ('agents/claude_cloud.py', 'Cloud.send'): (
        GIVEN,
        'test_the_cloud_helper_and_what_it_starts_have_none_of_the_leaks',
        '',
    ),
    ('agents/claude_window.py', 'tmux'): (
        GIVEN,
        'test_the_cloud_window_and_its_tmux_server_have_none_of_the_leaks',
        'Only `new-session` starts a server: it is given the list. The other calls need one already there.',
    ),
    ('reading.py', 'probe.asked'): (
        GIVEN,
        'test_the_challengers_file_server_started_for_its_check_has_none_of_the_leaks',
        '',
    ),
    ('reading.py', '_run'): (
        GIVEN,
        'test_the_reading_git_has_none_of_the_leaks',
        'Narrower than the list: PATH and git settings only.',
    ),
    ('machine.py', 'ask'): (
        OWN,
        'test_the_runners_own_git_in_a_session_folder_keeps_the_runners_environment',
        'Facts of the machine and of its clones. The two looks at Claude pass the list at their call sites, '
        'and test_the_runner_looks_at_claude_with_what_a_session_is_given proves it.',
    ),
    ('agents/claude_code.py', '_plugin'): (
        OWN,
        'test_connect_runs_claude_in_the_persons_own_environment',
        'Run by the person at the machine (`kairos connect`), for the plugin of that user.',
    ),
    ('agents/claude_code.py', '_git'): (
        OWN,
        'test_the_runners_own_git_keeps_the_runners_environment',
        "Reads the memory of main out of the runner's own clone of the project, with git's own store: "
        'no network, no sign-in, and nothing of a session or of a branch runs in it.',
    ),
    ('workspace.py', '_git_run'): (
        OWN,
        'test_the_runners_own_git_keeps_the_runners_environment',
        "The runner's clones of the projects and its worktrees: run with the runner's own sign-in, as "
        'before, each through the git folder the runner owns for it. The check of a push passes the list at '
        'its call site: test_the_setup_check_of_a_push_has_none_of_the_leaks proves it.',
    ),
    ('workspace.py', '_helper_pairs'): (
        OWN,
        'test_the_user_git_settings_hand_git_only_their_credential_helpers',
        "Reads the credential helpers of the user's ~/.gitconfig and nothing else of it, and hands them to "
        'git for each of its calls, so an https address with a sign-in works as it did.',
    ),
    ('workspace.py', 'Workspaces._object'): (
        OWN,
        'test_the_settings_check_reads_main_with_the_runners_own_git',
        "Reads one object of the main branch out of git's own store, for the check of a branch's settings. "
        'Nothing of a session or of a branch runs in it.',
    ),
}

PROGRAM_RUNNERS = {'run', 'Popen', 'call', 'check_call', 'check_output'}


def is_start(node: ast.Call) -> bool:
    """A call that starts a program: subprocess, asyncio's, os.exec or os.spawn, or the MCP client."""
    func = node.func
    if isinstance(func, ast.Attribute):
        name, receiver = func.attr, func.value.id if isinstance(func.value, ast.Name) else ''
    elif isinstance(func, ast.Name):
        name, receiver = func.id, ''
    else:
        return False
    return (
        (receiver == 'subprocess' and name in PROGRAM_RUNNERS)
        or (receiver == 'asyncio' and name.startswith('create_subprocess'))
        or (receiver == 'os' and name.startswith(('exec', 'spawn')))
        or name == 'StdioTransport'
    )


def test_the_user_git_settings_hand_git_only_their_credential_helpers(tmp_path: Path) -> None:
    """The user's ~/.gitconfig is read for its credential helpers only. A helper for one address, an empty one
    that clears the ones before it, and a helper that is not the first: all are handed to git in order. A
    `core.fsmonitor` there is not handed to git, and an included file is not followed."""
    home = Path(os.environ['HOME'])  # this test's own folder, by conftest
    marks = tmp_path / 'marks'
    (home / 'included').write_text(f'[credential]\n\thelper = touch {marks}/included\n')
    (home / '.gitconfig').write_text(
        '[core]\n'
        f'\tfsmonitor = touch {marks}/fsmonitor\n'
        '[include]\n'
        f'\tpath = {home / "included"}\n'
        '[credential]\n'
        '\thelper = first-helper\n'
        '\thelper =\n'
        '[credential "https://made-up.example"]\n'
        '\thelper = /usr/bin/made-up-helper\n'
    )

    pairs = workspace._helper_pairs()

    assert pairs == [
        ('credential.helper', 'first-helper'),
        ('credential.helper', ''),
        ('credential.https://made-up.example.helper', '/usr/bin/made-up-helper'),
    ]
    given = workspace.git_env()
    assert given['GIT_CONFIG_COUNT'] == str(len(pairs) + 1)  # and core.hooksPath first
    assert [given[f'GIT_CONFIG_KEY_{n}'] for n in range(1, len(pairs) + 1)] == [key for key, _ in pairs]
    assert not marks.exists()  # nothing was run to read it


def starts_in(source: str) -> set[str]:
    found: set[str] = set()
    scope: list[str] = []

    class Finder(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.AST) -> None:
            scope.append(node.name)  # type: ignore[attr-defined]
            self.generic_visit(node)
            scope.pop()

        visit_AsyncFunctionDef = visit_FunctionDef
        visit_ClassDef = visit_FunctionDef

        def visit_Call(self, node: ast.Call) -> None:
            if is_start(node):
                found.add('.'.join(scope) or '<module>')
            self.generic_visit(node)

    Finder().visit(ast.parse(source))
    return found


def test_every_place_that_starts_a_program_is_named_with_its_road() -> None:
    root = Path(runner_package.__file__).parent
    found = {
        (str(path.relative_to(root)), where)
        for path in root.rglob('*.py')
        for where in starts_in(path.read_text())
    }

    assert not found - set(PLACES), f'a start that is not named in PLACES: {sorted(found - set(PLACES))}'
    assert not set(PLACES) - found, (
        f'a place in PLACES that no longer starts a program: {sorted(set(PLACES) - found)}'
    )
    for (file, where), (choice, road, reason) in PLACES.items():
        assert choice in (GIVEN, OWN), (file, where)
        assert choice == GIVEN or reason, f"{file} {where}: the runner's own needs its reason"
        assert hasattr(session_tests, road) or road in globals(), f'{file} {where}: no test {road}'


def test_a_slot_starts_with_none_of_the_leaks(
    go: Callable[..., Floor], stand: Stand, fake: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session started in a slot: the runner's environment has the leaks, and neither what claude is given
    nor the slot that runs it (in its scope) has any of them. The slot starts with `env -i`."""
    from kairos import floor, tickets

    for name in LEAKS:  # systemd-run needs the real user bus to reach the user's systemd: those keep theirs
        monkeypatch.setenv(name, os.environ.get(name) or MADE_UP[name])
    dump = fake.parent / 'env.txt'
    (fake.parent / 'bin' / 'claude').write_text(
        f'#!/bin/sh\ncase "$*" in *--input-format*) env > "{dump}";; esac\n'
        f'exec "{sys.executable}" "{Path(__file__).parent / "fake_claude.py"}" "$@"\n'
    )
    it = go(seats=stand)
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1', words='please take long')['id']
    it.reaches(id, 'working')
    given = dict(
        line.split('=', 1)
        for line in until(lambda: dump.exists() and dump.read_text()).splitlines()
        if '=' in line
    )
    assert not set(LEAKS) & set(given)  # what claude is given
    assert 'KAIROS_KEY' in given  # what a session is given does arrive
    # The slot itself, the main process of its scope, has none of them either.
    unit = (it.root / 'sessions' / id / 'program').read_text().removeprefix('unit ')
    group = subprocess.run(
        ['systemctl', '--user', 'show', '--property=ControlGroup', '--value', unit],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    members = Path('/sys/fs/cgroup', group.lstrip('/'), 'cgroup.procs').read_text().split()
    slots = [pid for pid in members if b'kairos.runner.slot' in Path(f'/proc/{pid}/cmdline').read_bytes()]
    assert len(slots) == 1
    slot_env = Path(f'/proc/{slots[0]}/environ').read_bytes().decode().split('\0')
    assert not {line.split('=', 1)[0] for line in slot_env if '=' in line} & set(LEAKS)
    floor.stop(it.store, OWNER, id)
    it.reaches(id, 'ended')


def test_a_place_is_started_by_systemd_with_the_runners_own_environment_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The runner's systemctl for a place's unit gets the runner's own environment, as any systemctl does. The
    unit's program is started by systemd with the environment its unit file gives: none of the runner's."""
    from kairos.runner import slots as places

    asked: list[tuple[list[str], dict[str, object]]] = []

    def record(words: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        asked.append((words, kw))
        return subprocess.CompletedProcess(words, 0, '', '')

    monkeypatch.setattr(places.subprocess, 'run', record)
    ctl = places.Ctl()
    ctl.start('kairos-session-1.service')
    ctl.status('kairos-session-1.service')
    assert [words for words, _ in asked] == [
        ['systemctl', 'start', 'kairos-session-1.service'],
        ['systemctl', 'show', '--property=ExecMainStatus', '--value', 'kairos-session-1.service'],
    ]
    assert all('env' not in kw for _, kw in asked)  # no environment is given to systemd's own calls


def test_the_git_of_the_session_side_takes_no_ext_protocol_and_never_prompts(tmp_path: Path) -> None:
    """`ext` runs a program named by an address: git is given the protocols the runner gives its own."""
    new = tmp_path / 'new'
    _, env = slot_git._check(
        {'verb': 'clone', 'clone': str(new), 'folder': str(new), 'args': {'url': 'file:///x'}},
        {str(new)},
        {'KEPT': '1'},
    )
    assert env['GIT_ALLOW_PROTOCOL'] == 'https:ssh:file'
    assert env['GIT_TERMINAL_PROMPT'] == '0'
    assert env['KEPT'] == '1'
