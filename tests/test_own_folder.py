"""A test's home folder and runner file are its own: a runner started without a root reaches nothing else.

These start no runner. The second one writes and reads a runner file, but only at tmp_path / 'runner.toml'.
"""

from pathlib import Path

from kairos.runner import config
from kairos.runner.config import Config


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
