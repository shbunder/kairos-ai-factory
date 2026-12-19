"""A machine whose key the factory does not know: `kairos runner` says so in one line and does not succeed."""

import signal
from pathlib import Path

import pytest

from kairos import floor, tickets
from kairos.cli import main
from kairos.errors import Refused
from kairos.runner import config
from kairos.runner.run import Runner
from kairos.store import Store
from kairos.who import OWNER, make_key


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


def test_a_session_stopped_before_it_had_its_key_says_one_plain_sentence(
    store: Store, address: str, project: str, tmp_path: Path
) -> None:
    floor.hello(store, 'box', {'agents': ['claude-code']})
    tickets.add(store, OWNER, project, 'One', key='T-1')
    id = floor.start(store, OWNER, project, 'T-1')['id']
    assert floor.take(store, 'box')  # the machine has the start, and has not asked for its key yet
    floor.stop(store, OWNER, id)  # the owner stops it at once
    key = make_key(store, 'machine', 'box')
    told = config.Config(address, key, ('github.com/someone/*',), root=tmp_path / 'kairos')
    runner = Runner(told, {})

    with pytest.raises(Refused) as no:
        runner._key(id)

    assert 'being stopped' in no.value.said
    assert 'HTTP' not in no.value.said and 'http' not in no.value.said
