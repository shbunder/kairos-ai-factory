"""A script of the page that does not arrive: the page loads itself again once, then says so (KAI-399).

A server of the test serves the page as the hub does, and leaves out one script, once or always, by closing
the connection without an answer: as the network does when it changes under a load.
"""

import base64
import http.server
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from chrome import Chromium, CutOff, PageServer, answer, devtools, needs_chromium, wait_true
from websockets.sync.client import ClientConnection

from kairos import page
from kairos.hub import WEB

pytestmark = needs_chromium

LOST = 'js/asks.js'  # deep in what app.js imports, so the page cannot draw without it
DRAWN = 'document.querySelector("#app .door")'
SAYS = 'document.querySelector(".lost")'


class Served:
    """What the server does: how often the page itself was asked for, and how many times more it leaves out
    the script `LOST` (a large number for always)."""

    def __init__(self) -> None:
        self.pages = 0
        self.drop = 0


def _server(served: Served) -> PageServer:
    first = page.first(WEB, 'v1').encode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split('?')[0]
            if path.startswith('/api/'):  # nobody is signed in: the page draws its door
                self._send(b'{"said": "Sign in first."}', 'application/json', 401)
                return
            if not path.startswith('/web/'):
                served.pages += 1
                self._send(first, 'text/html')
                return
            name = path.removeprefix('/web/at/v1/').removeprefix('/web/')
            if name == LOST and served.drop > 0:
                served.drop -= 1
                self.close_connection = True
                self.connection.shutdown(2)  # nothing comes: the browser sees the connection lost
                return
            file = WEB / name
            if not file.is_file() or not file.resolve().is_relative_to(WEB.resolve()):
                self.send_error(404)
                return
            kinds = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml'}
            self._send(file.read_bytes(), kinds.get(file.suffix, 'application/octet-stream'))

        def _send(self, body: bytes, kind: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    return PageServer(('127.0.0.1', 0), Handler)


class Tab:
    """One page in a browser context of its own, at one size and in one look."""

    def __init__(self, chromium: Chromium, address: str, width: int, height: int, theme: str) -> None:
        target, self.release = chromium.new_page()
        self.ws: ClientConnection = devtools(target)
        self.n = 0
        self.address = address
        self.send('Page.enable')
        self.send(
            'Emulation.setDeviceMetricsOverride',
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )
        look = json.dumps(json.dumps({'theme': theme}))
        self.send(
            'Page.addScriptToEvaluateOnNewDocument', source=f"localStorage.setItem('kairos.look', {look})"
        )

    def send(self, method: str, **params: Any) -> dict[str, Any]:
        self.n += 1
        mine = self.n
        self.ws.send(json.dumps({'id': mine, 'method': method, 'params': params}))
        return answer(self.ws, mine, method)

    def js(self, expression: str) -> Any:
        reply = self.send('Runtime.evaluate', expression=expression, awaitPromise=True, returnByValue=True)
        return None if 'exceptionDetails' in reply else reply['result'].get('value')

    def wait(self, expression: str) -> None:
        wait_true(self.js, expression)

    def open(self) -> None:
        self.send('Page.navigate', url=self.address + '/p/thing/board')

    def tap(self, selector: str) -> None:
        x, y = self.js(
            f'(() => {{ const b = document.querySelector({json.dumps(selector)}).getBoundingClientRect(); '
            'return [b.left + b.width / 2, b.top + b.height / 2]; })()'
        )
        for kind in ('mousePressed', 'mouseReleased'):
            self.send('Input.dispatchMouseEvent', type=kind, x=x, y=y, button='left', clickCount=1)

    def picture(self, path: Path) -> None:
        path.write_bytes(base64.b64decode(self.send('Page.captureScreenshot', format='png')['data']))

    def close(self) -> None:
        self.ws.close()
        self.release()


@pytest.fixture
def served() -> Iterator[tuple[Served, str]]:
    state = Served()
    server = _server(state)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield state, f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()
    server.server_close()


@pytest.fixture
def tab(chromium: Chromium, served: tuple[Served, str]) -> Iterator[Tab]:
    one = Tab(chromium, served[1], 1440, 900, 'light')
    yield one
    one.close()


def test_a_page_that_loads_well_shows_nothing_of_it(served: tuple[Served, str], tab: Tab) -> None:
    tab.open()
    tab.wait(DRAWN)
    time.sleep(1)
    assert (served[0].pages, tab.js(f'!!{SAYS}')) == (1, False)


def test_a_script_lost_once_and_the_page_draws_by_itself(served: tuple[Served, str], tab: Tab) -> None:
    served[0].drop = 1
    tab.open()
    tab.wait(DRAWN)
    time.sleep(1)
    assert (served[0].pages, served[0].drop, tab.js(f'!!{SAYS}')) == (2, 0, False)


def test_a_script_always_lost_says_so_after_one_try_and_the_button_brings_it(
    served: tuple[Served, str], tab: Tab
) -> None:
    served[0].drop = 1_000
    tab.open()
    tab.wait(SAYS)
    time.sleep(2)  # it would have loaded again by now
    assert served[0].pages == 2
    assert tab.js(f'{SAYS}.textContent').startswith('A part of this page did not arrive')
    assert not tab.js(DRAWN)
    served[0].drop = 0
    tab.tap('.lost button')
    tab.wait(DRAWN)
    assert (served[0].pages, tab.js(f'!!{SAYS}')) == (3, False)


def test_a_question_cut_off_by_the_page_loading_again_is_asked_again(
    tab: Tab, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab.open()
    tab.wait(DRAWN)
    ask = tab.js
    ends: list[str] = []

    def cut_off_once(expression: str) -> Any:
        try:
            # The first question is still open when the page goes: Chromium itself cuts it off.
            got = ask(expression if ends else 'new Promise(() => location.reload())')
        except CutOff:
            ends.append('cut off')
            raise
        ends.append('answered')
        return got

    monkeypatch.setattr(tab, 'js', cut_off_once)
    tab.wait(DRAWN)
    assert (ends[0], ends[-1]) == ('cut off', 'answered')


def test_a_question_cut_off_each_time_fails_when_the_wait_is_over() -> None:
    def cut_off(expression: str) -> Any:
        raise CutOff(expression)

    with pytest.raises(AssertionError, match='never true: thing'):
        wait_true(cut_off, 'thing', seconds=0.2)


def test_another_error_of_the_browser_fails_the_wait_at_once(
    tab: Tab, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def of_no_page(expression: str) -> Any:
        asked.append(expression)
        return tab.send('Runtime.evaluate', expression=expression, contextId=99_999)

    monkeypatch.setattr(tab, 'js', of_no_page)
    with pytest.raises(AssertionError, match=r'-32000.*Cannot find context'):  # the same number, other words
        tab.wait(DRAWN)
    assert len(asked) == 1


@pytest.mark.parametrize(('width', 'height'), [(390, 844), (1440, 900)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_the_sentence_on_a_phone_and_a_wide_screen(
    chromium: Chromium, served: tuple[Served, str], tmp_path: Path, width: int, height: int, theme: str
) -> None:
    served[0].drop = 1_000
    one = Tab(chromium, served[1], width, height, theme)
    try:
        one.open()
        one.wait(SAYS)
        assert one.js('document.documentElement.dataset.theme') == theme
        box = one.js(
            f'(() => {{ const b = {SAYS}.querySelector("button").getBoundingClientRect(); '
            'return [b.left, b.right, b.height]; })()'
        )
        assert box[0] >= 0 and box[1] <= width and box[2] >= 44, box
        one.picture(tmp_path / f'lost-{width}-{theme}.png')
    finally:
        one.close()
