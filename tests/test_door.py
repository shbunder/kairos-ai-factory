from typing import Any

import pytest
from conftest import AGENT, Hub
from fastapi.testclient import TestClient

from kairos import asks
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, make_key, revoke, who_has


def stranger(hub: Hub) -> TestClient:
    return TestClient(hub.web.app, headers={'X-Kairos': '1'})


@pytest.mark.parametrize(
    'path', ['overview', 'keys', 'projects/thing/tickets', 'news', 'search?words=a', 'files/x']
)
def test_a_stranger_sees_nothing(hub: Hub, project: str, path: str) -> None:
    assert stranger(hub).get(f'/api/{path}').status_code == 401


def test_every_address_but_the_front_door_asks_who_you_are(hub: Hub) -> None:
    open_to_all = {'/api/health', '/api/sign-in', '/api/sign-out'}
    web = stranger(hub)
    asked = 0
    for route in hub.web.app.routes:  # type: ignore[attr-defined]
        path, methods = getattr(route, 'path', ''), getattr(route, 'methods', None) or ()
        if path.startswith('/api') and path not in open_to_all:
            for method in methods:
                asked += 1
                answer = web.request(method, path, json={})
                assert answer.status_code in (401, 422), f'{method} {path} let a stranger in'
    assert asked > 35


def test_a_wrong_cookie_is_no_cookie(hub: Hub) -> None:
    web = stranger(hub)
    web.cookies.set('kairos', '9999999999.abc')
    assert web.get('/api/overview').status_code == 401


def test_another_site_cannot_make_the_browser_change_things(hub: Hub, project: str) -> None:
    del hub.web.headers['X-Kairos']
    assert hub.web.get('/api/overview').status_code == 200
    assert hub.web.post(f'/api/projects/{project}/tickets', json={'title': 'x'}).status_code == 403


def test_guessing_keys_stops(hub: Hub) -> None:
    web = stranger(hub)
    codes = [web.post('/api/sign-in', json={'key': 'kairos_owner_x'}).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_only_the_owners_key_opens_the_web_page(hub: Hub) -> None:
    key = make_key(hub.store, 'agent', 'laptop')
    assert stranger(hub).post('/api/sign-in', json={'key': key}).status_code == 401
    assert hub.web.get('/api/overview', headers=hub.key('agent')).status_code == 403


def test_the_key_itself_is_not_kept(store: Store) -> None:
    key = make_key(store, 'agent', 'laptop')
    assert key not in str(store.all('SELECT * FROM keys'))
    assert who_has(store, key) is not None


def test_an_ended_key_is_dead(store: Store) -> None:
    key = make_key(store, 'agent', 'laptop')
    revoke(store, key_id=store.all('SELECT id FROM keys')[0]['id'])
    assert who_has(store, key) is None


def test_a_machine_reads_no_tickets_and_an_agent_takes_no_jobs(hub: Hub, project: str) -> None:
    assert hub.web.post('/api/runner/take', headers=hub.key('agent')).status_code == 403
    assert hub.web.get(f'/api/projects/{project}/tickets', headers=hub.key('machine')).status_code == 403


def test_only_the_owner_answers(store: Store, project: str) -> None:
    ask = asks.add(store, AGENT, project, 'Blue or green?', 'Blue', ['Blue', 'Green'])
    with pytest.raises(Refused, match='Only the owner'):
        asks.answer(store, AGENT, ask['id'], 'Green')
    assert asks.answer(store, OWNER, ask['id'], 'Blue')['answer'] == 'Blue'
    with pytest.raises(Refused, match='already answered'):
        asks.answer(store, OWNER, ask['id'], 'Green')
    assert asks.waiting(store, OWNER) == []


def test_a_token_without_an_end_is_no_sign_in(access: tuple[TestClient, Any, list[int]]) -> None:
    web, sign, _ = access
    assert web.get('/api/overview', headers=_says(sign)).status_code == 200  # the control
    assert web.get('/api/overview', headers=_says(sign, exp=None)).status_code == 401


@pytest.mark.parametrize('end', ['soon', [], {}, True, '1900000000'])
def test_an_end_that_is_no_number_is_no_sign_in(
    access: tuple[TestClient, Any, list[int]], end: object
) -> None:
    web, sign, _ = access
    assert web.get('/api/overview', headers=_says(sign, exp=end)).status_code == 401


def _says(sign: Any, **other: object) -> dict[str, str]:
    return {'Cf-Access-Jwt-Assertion': sign(**other)}
