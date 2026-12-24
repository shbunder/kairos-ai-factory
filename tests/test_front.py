from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kairos import __version__
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store


def web(store: Store, tmp_path: Path) -> TestClient:
    told = Settings(data=tmp_path / 'data', address='https://factory.example.com')
    return TestClient(make_hub(told, store, ticks=3600))


@pytest.mark.parametrize('name', ['other.example.com', 'example.com', 'factory.example.com.evil.com', ''])
def test_another_name_finds_nothing(store: Store, tmp_path: Path, name: str) -> None:
    for path in ('/', '/api/health', '/mcp/'):
        assert web(store, tmp_path).get(path, headers={'host': name}).status_code == 404


@pytest.mark.parametrize(
    'name', ['factory.example.com', 'Factory.Example.com:443', '127.0.0.1:7450', 'localhost']
)
def test_its_own_names_open_it(store: Store, tmp_path: Path, name: str) -> None:
    told = web(store, tmp_path).get('/api/health', headers={'host': name}).json()
    assert told == {'ok': True, 'version': __version__}  # the version says the commit it runs (deploy)


def test_a_name_that_is_not_its_own_passes_on_no_sign_in(store: Store, tmp_path: Path) -> None:
    """Nothing is passed on to another program, so the sign-in of a front name never reaches one. The
    hub itself reads the sign-in from its own name only."""
    told = {
        'cf-access-jwt-assertion': 'made.up.token',
        'Authorization': 'Bearer kairos_owner_made_up',
        'Cookie': 'CF_Authorization=made.up; kairos=made.up',
    }
    answer = web(store, tmp_path).get('/api/health', headers={'host': 'other.example.com', **told})
    assert answer.status_code == 404
    assert answer.text == 'Not here.'
