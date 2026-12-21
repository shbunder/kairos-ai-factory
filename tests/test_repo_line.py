"""The settings page tells a machine what to put in `repos` for a project: the short form a runner compares
with. The line comes from the hub; a machine given it may work on that repository, and on no other."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from kairos import projects
from kairos.runner import config
from kairos.store import Store
from kairos.who import OWNER


def _page_line(web: TestClient, id: str) -> str:
    """The line the settings page gets from the hub for a project: what it shows after `add ... to repos`."""
    (project,) = [p for p in web.get('/api/overview').json()['projects'] if p['id'] == id]
    return project['repo_line']


def _allows(line: str, repo: str) -> bool:
    """What a runner with this line in `repos` may work on: the same rule as its runner.toml."""
    return config.Config(address='http://127.0.0.1:1', key='k', repos=(line,)).allows(repo)


@pytest.mark.parametrize(
    'address',
    [
        'https://github.com/someone/thing.git',
        'http://github.com/Someone/Thing',
        'git@github.com:Someone/Thing.git',
        'ssh://git@github.com/someone/thing.git',
        'ssh://git@github.com:2222/someone/thing.git',
    ],
)
def test_the_line_the_page_gets_lets_the_machine_work_there(hub: Any, store: Store, address: str) -> None:
    projects.create(store, OWNER, 'thing', 'Thing', 'Does things.', address, {'prefix': 'T'})
    line = _page_line(hub.web, 'thing')
    assert line.lower() == line and '/' in line and '://' not in line and '@' not in line, line
    assert _allows(line, address)
    assert not _allows(line, 'https://github.com/someone/other.git')


def test_each_repository_of_a_machine_has_its_line_and_no_other_is_allowed(hub: Any, store: Store) -> None:
    projects.create(
        store,
        OWNER,
        'thing',
        'Thing',
        'Does things.',
        'https://github.com/someone/thing.git',
        {'prefix': 'T'},
    )
    projects.create(
        store,
        OWNER,
        'other',
        'Other',
        'Does other things.',
        'git@github.com:someone/other.git',
        {'prefix': 'O'},
    )
    repos = (_page_line(hub.web, 'thing'), _page_line(hub.web, 'other'))
    told = config.Config(address='http://127.0.0.1:1', key='k', repos=repos)
    assert told.allows('https://github.com/someone/thing.git')
    assert told.allows('git@github.com:someone/other.git')
    assert not told.allows('https://github.com/someone/else.git')


def test_an_address_no_line_can_allow_gets_no_line(hub: Any, store: Store) -> None:
    # A `*` in the address would be read by a runner as a pattern, so no line for it lets in only it.
    projects.create(
        store, OWNER, 'thing', 'Thing', 'Does things.', 'https://github.com/someone/x*y', {'prefix': 'T'}
    )
    assert _page_line(hub.web, 'thing') == ''
