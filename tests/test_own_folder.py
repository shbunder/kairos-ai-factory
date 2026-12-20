"""A test's home folder and runner file are its own: a runner started without a root reaches nothing else.

These start no runner. The second one writes and reads a runner file, but only at tmp_path / 'runner.toml'.
"""

import os
from pathlib import Path

import pytest
from conftest import shelter

from kairos.runner import config
from kairos.runner.agents.claude_code import _clean_environment
from kairos.runner.config import Config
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
    own = tmp_path / 'own'

    shelter(own, monkeypatch)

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
