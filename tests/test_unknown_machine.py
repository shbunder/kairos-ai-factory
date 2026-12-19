"""A machine whose key the factory does not know: `kairos runner` says so in one line and does not succeed."""

import signal
from pathlib import Path

import pytest

from kairos.cli import main
from kairos.runner import config


def test_a_key_the_factory_does_not_know_is_one_line_and_a_failed_exit(
    address: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / 'runner.toml'
    key = 'kairos_machine_' + 'n0tKn0wn' * 4
    config.write(path, address, key, ['github.com/me/*'], {})
    monkeypatch.setenv('KAIROS_RUNNER', str(path))
    monkeypatch.setattr(signal, 'signal', lambda *_: None)  # as in a test: not the signals of the program

    with pytest.raises(SystemExit) as no:
        main(['runner'])

    said = str(no.value.code)
    assert no.value.code not in (0, None)
    assert said.count('\n') == 0 and said.endswith('.')
    assert 'does not know' in said
    assert 'join again' in said.lower() or 'kairos join --again' in said
    assert key not in said and 'n0tKn0wn' not in said
