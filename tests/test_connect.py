"""A machine that joined: its Claude Code is connected in one step, and an old runner is seen."""

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Hub, listening
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from kairos import __version__, floor
from kairos.cli import main
from kairos.store import Row, Store
from kairos.version import older
from kairos.who import make_key


@pytest.fixture
def runner_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / 'joined' / 'runner.toml'
    monkeypatch.setenv('KAIROS_RUNNER', str(path))
    return path


def join(store: Store, address: str, *more: str) -> None:
    main(['join', address, '--key', make_key(store, 'machine', 'mac'), '--repo', 'github.com/me/*', *more])


def asked(fake: Path) -> list[Row]:
    return [json.loads(line) for line in fake.read_text().splitlines()] if fake.exists() else []


def test_joining_prints_the_one_command_and_changes_nothing_in_claude_code(
    store: Store, address: str, fake: Path, runner_toml: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    join(store, address)
    assert '`kairos connect`' in capsys.readouterr().out
    assert asked(fake) == []


@pytest.mark.parametrize('how', ['option', 'input', 'join'])
def test_one_command_connects_claude_code(
    how: str, store: Store, address: str, fake: Path, runner_toml: Path,
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    key = make_key(store, 'agent', 'mac')
    if how == 'join':
        join(store, address, '--connect', key)
    else:
        join(store, address)
        monkeypatch.setattr(sys, 'stdin', io.StringIO(f'{key}\n'))
        main(['connect', *(['--key', key] if how == 'option' else [])])
    install, configure = asked(fake)
    assert install['args'][:3] == ['plugin', 'install', 'kairos']
    assert configure['args'][:2] == ['plugin', 'configure']
    assert json.loads(configure['given']) == {'address': address, 'key': key}
    # The key is in no command line, where every program on the machine could read it, and not printed.
    assert key not in json.dumps([install, configure['args']])
    said = capsys.readouterr()
    assert key not in said.out + said.err
    assert key not in runner_toml.read_text()


@pytest.mark.parametrize(
    ('kind', 'why'), [('machine', 'key for Claude Code'), ('owner', 'key for Claude Code'), ('', 'not known')]
)
def test_a_key_that_is_not_for_claude_code_is_not_put_there(
    kind: str, why: str, store: Store, address: str, fake: Path, runner_toml: Path
) -> None:
    join(store, address)
    with pytest.raises(SystemExit, match=why):
        main(['connect', '--key', make_key(store, kind, 'x') if kind else 'wrong'])
    assert asked(fake) == []


def test_connecting_needs_a_machine_that_joined(fake: Path, runner_toml: Path) -> None:
    with pytest.raises(SystemExit, match='has not joined'):
        main(['connect', '--key', 'x'])


def test_a_sign_in_in_front_of_the_factory_is_named(
    store: Store, address: str, fake: Path, runner_toml: Path
) -> None:
    door = FastAPI()
    door.get('/{path:path}')(lambda path: RedirectResponse('https://door.example.com'))
    with listening(door) as front:
        join(store, front)
        with pytest.raises(SystemExit, match='a sign-in stands in front of it'):
            main(['connect', '--key', 'x'])
    assert asked(fake) == []


def test_a_failure_in_claude_code_is_told_without_the_key(
    store: Store, address: str, fake: Path, runner_toml: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    join(store, address)
    key = make_key(store, 'agent', 'mac')
    monkeypatch.setenv('FAKE_PLUGIN_FAILS', 'configure')
    with pytest.raises(SystemExit, match='no such thing') as no:
        main(['connect', '--key', key])
    assert key not in str(no.value)


def test_a_session_of_the_factory_has_no_key_to_hand_on(hub: Hub, store: Store) -> None:
    row = make_key(store, 'agent', 'builder', 'thing', session='s1')
    answer = hub.web.get('/api/agent/key', headers={'Authorization': f'Bearer {row}'})
    assert answer.status_code == 403


@pytest.mark.parametrize(
    ('one', 'than', 'is_older'),
    [
        ('0.1.0', '0.2.66', True),
        ('0.2.9', '0.2.10', True),
        ('0.2.66', '0.2.66', False),
        ('0.2.67', '0.2.66', False),
        ('', '0.2.66', False),  # it said nothing yet
        ('what', '0.2.66', True),
    ],
)
def test_which_version_is_older(one: str, than: str, is_older: bool) -> None:
    assert older(one, than) is is_older


def test_the_page_hears_which_runner_is_old(hub: Hub, store: Store) -> None:
    floor.hello(store, 'mac', {'runner': '0.1.0'})
    floor.hello(store, 'server', {'runner': __version__})
    told: dict[str, Any] = hub.web.get('/api/overview').json()
    assert told['version'] == __version__
    assert {m['id']: (m['report']['runner'], m['old']) for m in told['machines']} == {
        'mac': ('0.1.0', True),
        'server': (__version__, False),
    }


def test_the_version_counts_the_commits(tmp_path: Path) -> None:
    at = Path(__file__).parent.parent
    count = subprocess.run(
        ['git', '-C', str(at), 'rev-list', '--count', 'HEAD'], capture_output=True, text=True, check=True
    ).stdout.strip()
    ask = 'from build_version import version; print(version())'
    said = subprocess.run([sys.executable, '-c', ask], cwd=at, capture_output=True, text=True, check=True)
    assert said.stdout.strip() == f'0.2.{count}'
    (tmp_path / 'build_version.py').write_text((at / 'build_version.py').read_text())
    said = subprocess.run(
        [sys.executable, '-c', ask], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert said.stdout.strip() == '0.2.0'
