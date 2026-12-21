"""Try again, pressed on the real page in Chromium: one press starts one session, a second press starts none,
and a refusal is read on the page. The hub is the one of the test, with the same store as its runner."""

import json
import subprocess
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from conftest import Floor, listening, until
from fastapi.testclient import TestClient
from test_asks_stay import CHROME, needs_chromium
from websockets.sync.client import ClientConnection, connect

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER, make_key

pytestmark = needs_chromium


class Page:
    """One page of headless Chromium, read and pressed through the DevTools protocol."""

    def __init__(self, ws: ClientConnection) -> None:
        self.ws = ws
        self.n = 0

    def send(self, method: str, **params: Any) -> dict[str, Any]:
        self.n += 1
        mine = self.n
        self.ws.send(json.dumps({'id': mine, 'method': method, 'params': params}))
        while True:
            reply = json.loads(self.ws.recv(timeout=30))
            if reply.get('id') == mine:
                assert 'error' not in reply, reply
                return reply.get('result', {})

    def js(self, expression: str) -> Any:
        out = self.send('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        return out.get('result', {}).get('value')

    def shows(self, text: str) -> bool:
        return bool(self.js(f'document.body.innerText.includes({json.dumps(text)})'))

    def press(self, text: str) -> None:
        self.js(
            "[...document.querySelectorAll('button')]"
            f'.find((b) => b.textContent.includes({json.dumps(text)})).click()'
        )


@contextmanager
def browser(store: Store, tmp_path: Path, cookie: str) -> Iterator[Callable[[str], Page]]:
    """A Chromium signed in as the owner, on a hub that shares the store of the test."""
    app = make_hub(Settings(data=tmp_path / 'hub', address='http://testserver'), store, ticks=3600)
    with listening(app) as url:
        profile = tmp_path / 'chrome'
        proc = subprocess.Popen(
            [
                CHROME or '', '--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run',
                '--remote-debugging-port=0', f'--user-data-dir={profile}', 'about:blank',
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            ports = profile / 'DevToolsActivePort'
            until(ports.exists, 30)
            port = int(ports.read_text().split()[0])
            target = until(
                lambda: next(
                    (
                        one
                        for one in json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list'))
                        if one['type'] == 'page'
                    ),
                    None,
                ),
                30,
            )
            with connect(target['webSocketDebuggerUrl'], max_size=None) as ws:
                page = Page(ws)
                page.send('Page.enable')
                page.send('Emulation.setDeviceMetricsOverride', width=1440, height=900,
                          deviceScaleFactor=1, mobile=False)  # fmt: skip
                page.send('Network.setCookie', name='kairos', value=cookie, url=url, httpOnly=True,
                          sameSite='Strict')  # fmt: skip

                def open_(path: str) -> Page:
                    page.send('Page.navigate', url=f'{url}{path}')
                    until(lambda: page.js('document.readyState === "complete"'), 30)
                    until(lambda: page.shows('Builder'), 30)
                    return page

                yield open_
        finally:
            proc.terminate()
            proc.wait(timeout=20)


def owner_cookie(store: Store, tmp_path: Path) -> str:
    app = make_hub(Settings(data=tmp_path / 'hub', address='http://testserver'), store, ticks=3600)
    reply = TestClient(app, headers={'X-Kairos': '1'}).post(
        '/api/sign-in', json={'key': make_key(store, 'owner', 'owner')}
    )
    return reply.cookies['kairos']


def on_ticket(store: Store) -> list[str]:
    return [row['id'] for row in store.all("SELECT id FROM sessions WHERE ticket = 'T-1' ORDER BY started")]


def failed_on_machine(it: Floor) -> str:
    """A session on T-1 that failed for a reason that passes: the one Try again is offered for. The ticket
    says 'please take long', so a session started on it from the page stays at work for a minute."""
    tickets.add(it.store, OWNER, 'thing', 'Paint please take long', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
    it.reaches(id, 'working')
    floor.end(it.store, id, 'failed', 'Its machine lost its notes.', 'machine')
    return id


def test_one_press_starts_one_session_and_a_second_starts_none(
    go: Callable[..., Floor], store: Store, tmp_path: Path
) -> None:
    it = go()
    first = failed_on_machine(it)
    with browser(store, tmp_path, owner_cookie(store, tmp_path)) as open_:
        page = open_('/p/thing/board/T-1')
        until(lambda: page.shows('Try again'), 30)
        page.press('Try again')  # the first press
        until(lambda: len(on_ticket(store)) == 2, 30)
        second = on_ticket(store)[1]
        until(lambda: store.one('SELECT state FROM sessions WHERE id = ?', second)['state'] == 'working', 30)
        until(lambda: not page.shows('Try again'), 30)  # the ticket is taken: no button is left to press
        # a second press that reaches the hub anyway, from the same page, starts nothing
        status = page.js(
            f'fetch("/api/sessions/{first}/retry", {{method: "POST", headers: {{"X-Kairos": "1"}}}})'
            '.then((r) => r.status)'
        )
        assert status == 409
        time.sleep(1.5)
        assert len(on_ticket(store)) == 2


def test_a_refusal_is_read_on_the_page(go: Callable[..., Floor], store: Store, tmp_path: Path) -> None:
    it = go()
    first = failed_on_machine(it)
    with browser(store, tmp_path, owner_cookie(store, tmp_path)) as open_:
        page = open_('/p/thing/board/T-1')
        until(lambda: page.shows('Try again'), 30)
        # the owner lowers the ceiling while the page is open: the page does not know it yet
        settings = projects.get(store, 'thing')['settings']
        projects.update(store, OWNER, 'thing', settings={**settings, 'builder_starts_per_ticket': 1})
        with pytest.raises(Refused) as refused:  # what the hub says to a press that it refuses
            floor.retry(store, OWNER, first)
        page.press('Try again')
        until(lambda: page.shows(refused.value.said), 30)  # read on the page, in words
    assert len(on_ticket(store)) == 1  # and nothing started
