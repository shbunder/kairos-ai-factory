"""A test's home folder and runner file are its own: a runner started without a root reaches nothing else.

These start no runner. The second one writes and reads a runner file, but only at tmp_path / 'runner.toml'.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import COMMAND_NAMES, SOCKET_ROOM, root_of_tests, run_folder, shelter, sheltered

from kairos.runner import config
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.settings import Settings


def test_a_runner_started_without_a_root_stays_in_the_tests_folder(tmp_path: Path, address: str) -> None:
    told = Config(address, 'kairos_machine_' + 'k3y' * 4, ('github.com/someone/*',))

    assert told.root.is_relative_to(tmp_path)
    assert Path.home().is_relative_to(tmp_path)
    assert config.config_path().is_relative_to(tmp_path)


def test_a_runner_file_without_a_root_is_read_inside_the_tests_folder(tmp_path: Path, address: str) -> None:
    path = tmp_path / 'runner.toml'
    config.write(path, address, 'kairos_machine_' + 'k3y' * 4, ['github.com/someone/*'], {})

    told = config.read(path)

    assert told.root.is_relative_to(tmp_path)


def test_a_test_starts_with_no_live_folder_and_no_hub_in_the_environment(tmp_path: Path) -> None:
    """Whatever the environment of `make check` holds, the fixture has taken it away before this runs."""
    assert Path(os.environ['HOME']).is_relative_to(tmp_path)
    assert os.environ['KAIROS_RUNNER'].startswith(str(tmp_path))
    assert (
        not {'KAIROS_DATA', 'KAIROS_ADDRESS', 'KAIROS_KEY', 'CLAUDE_PLUGIN_OPTION_ADDRESS'}
        & os.environ.keys()
    )


def test_a_test_sees_none_of_the_names_of_the_command_it_runs_in() -> None:
    """`make check` run as a phase's command has the runner's names; no test sees them (KAI-358)."""
    assert not set(COMMAND_NAMES) & os.environ.keys()


def test_the_tests_run_by_a_command_neither_see_nor_write_its_result(tmp_path: Path) -> None:
    """The tests run as the runner runs `make check`, with each name of the command set: the test above
    passes, and the result file stays empty (KAI-358: a `retry` written there made a passing check
    "could not run")."""
    result = tmp_path / 'result'
    result.write_text('')
    told = {
        **os.environ,
        'KAIROS_RESULT': str(result),
        'KAIROS_BRANCHES': 'story/a',
        'KAIROS_TICKETS': 'KAI-1',
        'KAIROS_COMMIT': 'abc123',
        'KAIROS_TO': 'main',
    }
    test = f'{__file__}::test_a_test_sees_none_of_the_names_of_the_command_it_runs_in'
    done = subprocess.run(
        [sys.executable, '-m', 'pytest', '-o', 'addopts=', '-q', '-p', 'no:cacheprovider', test],
        env=told, cwd=Path(__file__).parent.parent, capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert result.read_text() == ''


def test_the_names_of_a_command_set_during_a_test_are_taken_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in COMMAND_NAMES:
        monkeypatch.setenv(name, 'set by the command')
    shelter(tmp_path / 'own', monkeypatch)
    assert not set(COMMAND_NAMES) & os.environ.keys()


def test_a_live_folder_and_a_live_hub_in_the_environment_are_taken_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = tmp_path / 'live'  # a stand-in for the factory's folder and hub, not the real ones
    monkeypatch.setenv('HOME', str(live / 'home'))
    monkeypatch.setenv('KAIROS_RUNNER', str(live / 'runner.toml'))
    monkeypatch.setenv('KAIROS_DATA', str(live / 'data'))
    monkeypatch.setenv('KAIROS_ADDRESS', 'http://127.0.0.1:9')  # made up: nothing listens there
    monkeypatch.setenv('KAIROS_KEY', 'kairos_owner_' + 'n0t4real' * 3)
    monkeypatch.setenv('KAIROS_HEADERS', '{"X-Door": "made-up"}')
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_ADDRESS', 'http://127.0.0.1:9')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(live / 'claude'))
    monkeypatch.setenv('TMUX', f'{live}/tmux.sock,1,0')  # the live factory's tmux, if it has one
    own = tmp_path / 'own'

    shelter(own, monkeypatch)
    assert 'CLAUDE_CONFIG_DIR' not in os.environ
    assert 'TMUX' not in os.environ

    assert Path(os.environ['HOME']).is_relative_to(own)
    assert Path(os.environ['KAIROS_RUNNER']).is_relative_to(own)
    assert Settings.from_environment().data.is_relative_to(own)
    assert Config(
        'http://127.0.0.1:9', 'kairos_machine_' + 'k3y' * 4, ('github.com/someone/*',)
    ).root.is_relative_to(own)
    assert (
        not {'KAIROS_DATA', 'KAIROS_ADDRESS', 'KAIROS_KEY', 'KAIROS_HEADERS', 'CLAUDE_PLUGIN_OPTION_ADDRESS'}
        & os.environ.keys()
    )
    assert str(live) not in str(Config('http://127.0.0.1:9', 'kairos_machine_k3y', ()).session_environment())


def test_a_test_gets_a_tmux_folder_of_its_own_and_ends_its_server_there(tmp_path: Path) -> None:
    """A server this test starts is on its own socket, and it is ended here, never the default server."""
    if shutil.which('tmux') is None:
        pytest.skip('no tmux here')
    folder = Path(os.environ['TMUX_TMPDIR'])
    socket_path = folder / f'tmux-{os.getuid()}' / 'default'
    assert folder.parent == run_folder() and folder.name.startswith('t')  # short: a socket path has a limit
    assert len(os.path.realpath(socket_path)) <= SOCKET_ROOM  # as tmux sees it: on a Mac /var is /private/var
    try:
        subprocess.run(
            ['tmux', 'new-session', '-d', '-s', 'probe', 'sleep 60'],
            check=True,
            capture_output=True,
            timeout=30,
        )
        assert socket_path.exists()
    finally:
        subprocess.run(['tmux', '-S', str(socket_path), 'kill-server'], capture_output=True, timeout=30)


def _stand_in_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `claude` on PATH that writes down its environment, and lists no sessions."""
    bin = tmp_path / 'stand-in'
    bin.mkdir()
    log = tmp_path / 'stand-in.env'
    program = bin / 'claude'
    program.write_text(f'#!/bin/sh\nenv > "{log}"\necho "[]"\n')
    program.chmod(0o755)
    monkeypatch.setenv('PATH', f'{bin}{os.pathsep}{os.environ["PATH"]}')
    return log


def _recorded(log: Path) -> dict[str, str]:
    return dict(line.split('=', 1) for line in log.read_text().splitlines() if '=' in line)


def test_the_claude_agent_lists_others_with_no_live_folder_or_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report of other sessions runs `claude agents` without what a session or a key left behind."""
    log = _stand_in_claude(tmp_path, monkeypatch)
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'left behind')  # the test's own, which the call must not pass on
    monkeypatch.setenv('CLAUDECODE', '1')
    monkeypatch.setenv('KAIROS_ADDRESS', 'http://127.0.0.1:9')
    own = tmp_path / 'own'
    shelter(own, monkeypatch)

    given = Config('http://127.0.0.1:9', 'kairos_machine_k3y', ()).session_environment()
    assert ClaudeCode().others(given) == []

    seen = _recorded(log)
    assert seen['HOME'] == str(own / 'home')
    assert not [name for name in seen if name.startswith(('ANTHROPIC_', 'CLAUDE'))]
    assert 'KAIROS_ADDRESS' not in seen


def test_the_runners_report_of_others_runs_the_same_clean_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = _stand_in_claude(tmp_path, monkeypatch)
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'left behind')
    own = tmp_path / 'own'
    home = shelter(own, monkeypatch)
    runner = SimpleNamespace(
        agents={'claude-code': ClaudeCode()},
        running={},
        config=Config('http://127.0.0.1:9', 'kairos_machine_k3y', ()),
    )

    assert Runner._others(runner) == []  # type: ignore[arg-type]

    seen = _recorded(log)
    assert seen['HOME'] == str(home)
    assert 'ANTHROPIC_API_KEY' not in seen


needs_tmux = pytest.mark.skipif(shutil.which('tmux') is None, reason='no tmux here')


def _tmux(folder: Path, *words: str) -> subprocess.CompletedProcess[str]:
    """tmux on this folder's own socket, as a session of the tests would reach it."""
    return subprocess.run(
        ['tmux', *words],
        env={**os.environ, 'TMUX_TMPDIR': str(folder)},
        capture_output=True,
        text=True,
        timeout=30,
    )


def _a_server_in(folder: Path) -> None:
    done = _tmux(folder, 'new-session', '-d', '-s', 'probe', 'sleep 60')
    assert done.returncode == 0, done.stderr


def _has_a_server(folder: Path) -> bool:
    return _tmux(folder, 'has-session', '-t', 'probe').returncode == 0


def _stop(folder: Path) -> None:
    _tmux(folder, 'kill-server')
    shutil.rmtree(folder, ignore_errors=True)


@needs_tmux
def test_undoing_a_tests_own_changes_ends_and_removes_only_the_shelters_folder(tmp_path: Path) -> None:
    """A stand-in for a live folder, with a server on it, is not touched when a test undoes its changes."""
    other = Path(tempfile.mkdtemp(prefix='x', dir=run_folder()))  # a stand-in for a live folder
    _a_server_in(other)
    change = pytest.MonkeyPatch()
    try:
        with sheltered(tmp_path / 'own') as home:
            ours = Path(os.environ['TMUX_TMPDIR'])
            _a_server_in(ours)
            change.setenv('TMUX_TMPDIR', str(other))
            change.setenv('HOME', str(tmp_path / 'live'))
            change.setenv('KAIROS_RUNNER', str(tmp_path / 'live' / 'runner.toml'))
            change.undo()  # the test's own undo: the shelter's values come back, not the live ones
            assert os.environ['TMUX_TMPDIR'] == str(ours)
            assert os.environ['HOME'] == str(home)
            assert os.environ['KAIROS_RUNNER'] == str(home.parent / 'runner.toml')
            change.setenv('TMUX_TMPDIR', str(other))  # then set to the stand-in again, and not undone
        assert not ours.exists()
        assert _has_a_server(other)
    finally:
        change.undo()
        _stop(other)


@needs_tmux
def test_ending_the_shelter_leaves_a_folder_a_test_set_and_its_server_alone(tmp_path: Path) -> None:
    other = Path(tempfile.mkdtemp(prefix='x', dir=run_folder()))  # a stand-in for a live folder
    _a_server_in(other)
    change = pytest.MonkeyPatch()
    try:
        with sheltered(tmp_path / 'own'):
            ours = Path(os.environ['TMUX_TMPDIR'])
            _a_server_in(ours)
            change.setenv('TMUX_TMPDIR', str(other))  # set to the stand-in, and not undone
        assert not ours.exists()
        assert _has_a_server(other)
    finally:
        change.undo()
        _stop(other)


def test_the_tests_folder_is_short_enough_for_a_tmux_socket_and_closed_to_others(tmp_path: Path) -> None:
    """A temporary folder as long as a Mac's still leaves a tmux socket within its limit: the tests' folder is
    then made in /tmp instead. Either way it is this user's alone."""
    long = tmp_path / ('x' * 80)
    long.mkdir()
    root = root_of_tests(str(long))
    assert len(os.path.realpath(root)) + len('/r12345678/t12345678/tmux-501/default') <= SOCKET_ROOM
    assert root_of_tests(str(run_folder().parent.parent)) == run_folder().parent  # a short one is kept
    for made in (root, run_folder().parent):
        state = os.lstat(made)
        assert state.st_uid == os.getuid() and state.st_mode & 0o077 == 0 and not made.is_symlink()


def test_a_tests_folder_somebody_else_could_reach_is_refused() -> None:
    short = Path(tempfile.mkdtemp(prefix='s', dir=run_folder()))
    open_one = short / 'k'
    open_one.mkdir(mode=0o777)
    open_one.chmod(0o777)
    with pytest.raises(RuntimeError, match='others'):
        root_of_tests(str(short), 'k')
