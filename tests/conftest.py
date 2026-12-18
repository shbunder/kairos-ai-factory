"""What the tests share: a hub in a temporary folder, and one that really listens."""

import os
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

from kairos import projects
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER, Who, make_key

REPO = 'https://github.com/someone/thing.git'
AGENT = Who('agent', 'a laptop')


@pytest.fixture
def store(tmp_path: Path) -> Generator[Store]:
    one = Store(tmp_path / 'data')
    yield one
    one.close()


@pytest.fixture
def project(store: Store) -> str:
    projects.create(store, OWNER, 'thing', 'Thing', 'Does things.', REPO, {'prefix': 'T'})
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


@pytest.fixture
def address(store: Store, tmp_path: Path) -> Generator[str]:
    """The hub on a real port."""
    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        port = free.getsockname()[1]
    app = make_hub(Settings(data=tmp_path / 'data'), store, ticks=3600)
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level='warning', timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run)
    thread.start()
    until(lambda: server.started)
    yield f'http://127.0.0.1:{port}'
    server.should_exit = True
    thread.join()


def until(true: Callable[[], Any], wait: float = 15) -> Any:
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
