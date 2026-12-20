"""A test's home folder and runner file are its own: a runner started without a root reaches nothing else.

These start no runner. The second one writes and reads a runner file, but only at tmp_path / 'runner.toml'.
"""

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import shelter

from kairos.runner import config
from kairos.runner.agents.claude_code import ClaudeCode, _clean_environment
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
    assert str(live) not in str(_clean_environment().values())


def test_a_test_gets_a_tmux_folder_of_its_own_and_ends_its_server_there(tmp_path: Path) -> None:
    """A server this test starts is on its own socket, and it is ended here, never the default server."""
    if shutil.which('tmux') is None:
        pytest.skip('no tmux here')
    folder = Path(os.environ['TMUX_TMPDIR'])
    socket_path = folder / f'tmux-{os.getuid()}' / 'default'
    assert folder.parent == Path('/tmp') and folder.name.startswith('kt-')  # short: a socket path has a limit
    assert len(str(socket_path)) < 100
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

    assert ClaudeCode().others() == []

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
    runner = SimpleNamespace(agents={'claude-code': ClaudeCode()}, running={})

    assert Runner._others(runner) == []  # type: ignore[arg-type]

    seen = _recorded(log)
    assert seen['HOME'] == str(home)
    assert 'ANTHROPIC_API_KEY' not in seen
