"""The owner ends a lost key to sign in on the Keys page (KAI-349). The only one left stays, and the page says
which key this browser is signed in with."""

import contextlib
import threading
from collections.abc import Callable, Iterator

import httpx
import pytest
from chrome import Chromium
from conftest import Hub, People
from fastapi.testclient import TestClient
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos.errors import Refused
from kairos.store import Store, now
from kairos.who import OWNER, end_key, make_key

ROW = "[...document.querySelectorAll('.set.key')].find((r) => r.innerText.includes('%s'))"


def _owner_keys(store: Store) -> list[str]:
    rows = store.all("SELECT id FROM keys WHERE kind = 'owner' AND revoked = 0 ORDER BY created")
    return [row['id'] for row in rows]


@pytest.fixture
def page(store: Store, address: str, chromium: Chromium) -> Iterator[Callable[[str], HubPage]]:
    made: list[HubPage] = []

    def signed_in_with(name: str) -> HubPage:
        """A browser of its own, signed in with an owner key of its own that has this name."""
        before = _owner_keys(store)
        made.append(HubPage(chromium, address, store))
        (id,) = set(_owner_keys(store)) - set(before)
        store.set('keys', {'id': id}, name=name)
        return made[-1]

    yield signed_in_with
    for one in made:
        one.close()


@needs_chromium
def test_the_owner_ends_the_lost_key_on_the_page(
    page: Callable[[str], HubPage], store: Store, address: str
) -> None:
    lost, new = page('lost-one'), page('new-one')
    leaked = make_key(store, 'owner', 'leaked-one')
    lost.open('/settings/claude-code')
    new.open('/settings/claude-code')
    new.wait(ROW % 'leaked-one')
    assert new.js(f"({ROW % 'new-one'}).innerText.includes('This browser')")
    assert not new.js(f"({ROW % 'lost-one'}).innerText.includes('This browser')")

    end = "[...row.querySelectorAll('button')].find((b) => b.textContent === 'End this key')"
    press = f"const row = {ROW}; row.querySelector('.set-line').click(); await pause(); {end}.click();"
    new.do('window.confirm = (text) => { window.asked = text; return false; };' + press % 'lost-one')
    new.do(f"({ROW % 'lost-one'}).querySelector('.set-line').click()")  # closed again
    assert 'lost-one' in new.js('window.asked')
    assert len(_owner_keys(store)) == 3  # not confirmed: nothing ends

    for name in ('lost-one', 'leaked-one'):
        new.do('window.confirm = () => true;' + press % name)
        new.wait(f'!({ROW % name})')
    assert len(_owner_keys(store)) == 1
    lost.wait("!document.querySelector('.frame') && document.querySelector('input')")  # out by itself
    told = httpx.post(f'{address}/api/sign-in', json={'key': leaked}, headers={'X-Kairos': '1'})
    assert told.status_code == 401

    # The one that is left has no button, and the page says why.
    new.do(f"({ROW % 'new-one'}).querySelector('.set-line').click()")
    left = new.js(f'({ROW % "new-one"}).innerText')
    assert 'your only key to sign in, so it cannot be ended' in left and 'End this key' not in left


def test_the_hub_refuses_to_end_the_only_owner_key(hub: Hub) -> None:
    (only,) = _owner_keys(hub.store)
    make_key(hub.store, 'machine', 'box')
    make_key(hub.store, 'owner', 'over', expires=now() - 1)  # signs nobody in, so it does not count
    told = hub.web.delete(f'/api/keys/{only}')
    assert told.status_code == 409
    assert 'your only key to sign in' in told.json()['said']
    assert hub.web.get('/api/overview').status_code == 200

    make_key(hub.store, 'owner', 'second')
    assert hub.web.delete(f'/api/keys/{only}').json() == {'ended': 1}
    assert hub.web.get('/api/overview').status_code == 401


def test_two_owner_keys_ended_at_once_leave_one(store: Store) -> None:
    for turn in range(20):
        while len(_owner_keys(store)) < 2:
            make_key(store, 'owner', f'key {turn}')
        start = threading.Barrier(2)

        def end(id: str, start: threading.Barrier = start) -> None:
            start.wait()
            with contextlib.suppress(Refused):
                end_key(store, OWNER, id)

        both = [threading.Thread(target=end, args=(id,)) for id in _owner_keys(store)]
        for one in both:
            one.start()
        for one in both:
            one.join()
        assert len(_owner_keys(store)) == 1


def test_the_hub_says_which_key_this_browser_is_signed_in_with(hub: Hub) -> None:
    other = TestClient(hub.web.app, headers={'X-Kairos': '1'})
    other.post('/api/sign-in', json={'key': make_key(hub.store, 'owner', 'second')}).raise_for_status()
    make_key(hub.store, 'machine', 'box')
    for web, name in ((hub.web, 'owner'), (other, 'second')):
        assert [k['name'] for k in web.get('/api/keys').json() if k['here']] == [name]


def test_nobody_else_sees_or_ends_an_owner_key(people: People, project: str) -> None:
    make_key(people.store, 'owner', 'first')
    make_key(people.store, 'owner', 'second')
    ids = _owner_keys(people.store)
    agent = {'Authorization': f'Bearer {make_key(people.store, "agent", "laptop")}'}
    member = people.invite('bob', **{project: 'member'})
    guest = people.invite('gus', **{project: 'guest'})
    assert member.get('/api/keys').json() == guest.get('/api/keys').json() == []
    assert TestClient(people.app).get('/api/keys', headers=agent).status_code == 403
    for id in ids:
        assert member.delete(f'/api/keys/{id}').status_code == 403
        assert guest.delete(f'/api/keys/{id}').status_code == 403
        told = TestClient(people.app, headers={'X-Kairos': '1'}).delete(f'/api/keys/{id}', headers=agent)
        assert told.status_code == 403
    assert _owner_keys(people.store) == ids
    seen = people.web('ada').get('/api/keys').json()
    assert {k['id'] for k in seen if k['kind'] == 'owner'} == set(ids)
    assert not any(k['here'] for k in seen)  # signed in through Cloudflare, with no key
