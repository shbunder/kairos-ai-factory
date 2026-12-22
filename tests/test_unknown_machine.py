"""A machine whose key the factory does not know: `kairos runner` says so in one line and does not succeed."""

import signal
from pathlib import Path

import httpx
import pytest

from kairos import __version__, tickets_write
from kairos.cli import main
from kairos.errors import Refused
from kairos.floor import jobs
from kairos.floor import sessions as floor_sessions
from kairos.runner import config
from kairos.runner.run import Runner
from kairos.store import Store
from kairos.who import OWNER, make_key


def test_a_key_the_factory_does_not_know_is_one_line_and_a_failed_exit(
    address: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / 'runner.toml'
    key = 'kairos_machine_' + 'n0tKn0wn' * 4
    config.write(path, address, key, ['github.com/me/*'], {}, root=tmp_path / 'kairos')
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
    floor_sessions.hello(store, 'box', {'agents': ['claude-code'], 'runner': __version__})
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    id = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    assert jobs.take(store, 'box')  # the machine has the start, and has not asked for its key yet
    floor_sessions.stop(store, OWNER, id)  # the owner stops it at once
    key = make_key(store, 'machine', 'box')
    told = config.Config(address, key, ('github.com/someone/*',), root=tmp_path / 'kairos')
    runner = Runner(told, {})

    with pytest.raises(Refused) as no:
        runner._key(id)

    assert 'being stopped' in no.value.said
    assert 'HTTP' not in no.value.said and 'http' not in no.value.said


@pytest.mark.parametrize(
    'said',
    [
        'That session is not on this machine.',
        'Somebody behind this session was let go, so it does not start.',
    ],
)
def test_the_hub_refusing_a_session_key_says_its_own_words(address: str, tmp_path: Path, said: str) -> None:
    told = config.Config(
        address, 'kairos_machine_' + 'k3y' * 4, ('github.com/someone/*',), root=tmp_path / 'k'
    )
    runner = Runner(told, {})
    runner.hub = httpx.Client(
        base_url=address, transport=httpx.MockTransport(lambda _: httpx.Response(403, json={'said': said}))
    )

    with pytest.raises(Refused) as no:
        runner._key('a-session')

    assert no.value.said == said
    assert 'does not know' not in no.value.said


@pytest.mark.parametrize(
    'path, status',
    [('hello', 403), ('take', 401), ('sessions/a-session/key', 401)],
)
def test_a_refused_machine_key_is_the_unknown_sentence(
    address: str, tmp_path: Path, path: str, status: int
) -> None:
    told = config.Config(
        address, 'kairos_machine_' + 'k3y' * 4, ('github.com/someone/*',), root=tmp_path / 'k'
    )
    runner = Runner(told, {})
    runner.hub = httpx.Client(
        base_url=address,
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json={'said': 'kairos_machine_k3y'})),
    )

    with pytest.raises(Refused) as no:
        runner.post(path, {})

    assert no.value.said.startswith("The factory does not know this machine's key:")
    assert 'k3y' not in no.value.said
