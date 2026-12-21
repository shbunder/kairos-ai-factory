"""The questions on the page keep their order. An answered card stays where it was, folded to its line,
so that nothing moves under a finger that is about to tap the next card (KAI-219). The browser tests run
the real page in headless Chromium, with made-up questions; they are skipped where no Chromium starts."""

import base64
import functools
import glob
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from websockets.sync.client import ClientConnection, connect

from kairos.hub import WEB

STAYS = WEB / 'js' / 'stays.js'
HARNESS = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="web/app.css"></head>
<body><div id="app"></div><div id="probe"></div>
<script type="module">
import { render, html } from './web/js/lib.js';
import { Home } from './web/js/home.js';
let state = null;
const show = () => render(html`<${Home} overview=${state} />`, document.getElementById('app'));
window.load = (o) => { state = o; show(); };
// The hub answers, and the page hears of it a moment later: the question moves to the answers on their way.
window.moveToWay = (id, text) => {
  const ask = state.asks.find((a) => a.id === id);
  state.asks = state.asks.filter((a) => a.id !== id);
  const waits = 'it waits for its session to take it';
  const { yours, ...rest } = ask; // the hub's answer on its way has no `yours`: as in asks.on_its_way
  state.on_its_way = [...state.on_its_way, { ...rest, answer: text, on_its_way: true, waits }];
  show();
};
window.addAsk = (a) => { state.asks = [...state.asks, a]; show(); };
window.moveOut = (id) => { state.on_its_way = state.on_its_way.filter((a) => a.id !== id); show(); };
window.refuse = false;
const sent = window.fetch;
window.fetch = async (url, opts = {}) => {
  const m = /^\\/api\\/asks\\/(.+)$/.exec(url);
  if (m && opts.method === 'POST' && window.refuse) {
    const body = JSON.stringify({ detail: 'Not sent: the session is gone' });
    return new Response(body, { status: 409, headers: { 'Content-Type': 'application/json' } });
  }
  if (m && opts.method === 'POST') {
    const text = JSON.parse(opts.body).answer;
    setTimeout(() => window.moveToWay(m[1], text), 150);
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
  }
  return sent(url, opts);
};
</script></body></html>
"""


def _ask(n: int, **more: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        'id': f'ask-{n}',
        'project': 'thing',
        'by': f'Builder KAI-{n}',
        'at': time.time() - 100 * n,
        'question': f'Which way for question {n}?',
        'advice': 'Use the first one, it is the smaller change.',
        'kind': 'question',
        'options': ['Use one', 'Use two'],
        'advised': 'Use one',
        'explains': [],
        'ticket': f'T-{n}',
        'yours': True,
        'owners': False,
        'refused': None,
    }
    return base | more


def _overview(asks: list[dict[str, Any]], on_its_way: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        'me': {'owner': True},
        'projects': [
            {
                'id': 'thing',
                'name': 'Thing',
                'about': 'Does things.',
                'counts': {'backlog': 0, 'active': 0, 'closed': 0},
                'week': {'sent': 0, 'alone': 0},
                'asks': len(asks),
                'busy': 0,
                'role': 'owner',
            }
        ],
        'machines': [],
        'sessions': [],
        'asks': asks,
        'on_its_way': on_its_way or [],
    }


def _stays(
    seen: list[dict[str, Any]], open_: list[dict[str, Any]], answered: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    # Node reads a .js file here as CommonJS, so the module is loaded from a data address.
    source = base64.b64encode(STAYS.read_bytes()).decode()
    script = (
        f"const {{ stays }} = await import('data:text/javascript;base64,{source}');\n"
        'console.log(JSON.stringify(stays('
        f'{json.dumps(seen)}, {json.dumps(open_)}, {json.dumps(answered)})));'
    )
    out = subprocess.run(
        ['node', '--input-type=module', '-e', script], capture_output=True, text=True, check=True, timeout=60
    ).stdout
    return json.loads(out)


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [one['id'] for one in rows]


def test_an_answered_card_keeps_its_place_folded() -> None:
    one, two, three = _ask(1), _ask(2), _ask(3)
    folded = {**one, 'answer': 'Use two', 'on_its_way': True}
    rows = _stays([one, two, three], [two, three], [folded])
    assert _ids(rows) == ['ask-1', 'ask-2', 'ask-3']
    assert rows[0]['on_its_way'] is True and rows[0]['answer'] == 'Use two'


def test_an_answer_keeps_what_the_open_card_had() -> None:
    one, two = _ask(1), _ask(2)
    on_its_way = {k: v for k, v in one.items() if k != 'yours'} | {'answer': 'Use two', 'on_its_way': True}
    rows = _stays([one, two], [two], [on_its_way])
    assert _ids(rows) == ['ask-1', 'ask-2']
    assert rows[0]['yours'] is True and rows[0]['options'] == ['Use one', 'Use two']


def test_a_new_question_goes_to_the_end() -> None:
    one, two, three = _ask(1), _ask(2), _ask(3)
    assert _ids(_stays([one, two], [one, two, three], [])) == ['ask-1', 'ask-2', 'ask-3']


def test_a_question_answered_elsewhere_keeps_its_place() -> None:
    one, two, three = _ask(1), _ask(2), _ask(3)
    folded = {**two, 'answer': 'Use one', 'on_its_way': True}
    assert _ids(_stays([one, two, three], [one, three], [folded])) == ['ask-1', 'ask-2', 'ask-3']


def test_an_answer_that_is_heard_stays_folded_and_says_so() -> None:
    one, two = _ask(1), _ask(2)
    folded = {**one, 'answer': 'Use two', 'on_its_way': True}
    rows = _stays([folded, two], [two], [])
    assert _ids(rows) == ['ask-1', 'ask-2']
    assert rows[0].get('heard') is True


def test_after_a_reload_an_answered_card_goes_to_the_end() -> None:
    one, two = _ask(1), _ask(2)
    folded = {**one, 'answer': 'Use two', 'on_its_way': True}
    assert _ids(_stays([], [two], [folded])) == ['ask-2', 'ask-1']


def test_an_open_question_that_is_gone_is_dropped() -> None:
    one, two = _ask(1), _ask(2)
    assert _ids(_stays([one, two], [two], [])) == ['ask-2']


# --- the page itself, in headless Chromium ---


def _runs(path: str) -> bool:
    try:
        return subprocess.run([path, '--version'], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _chromium() -> str | None:
    found = [os.environ.get('KAIROS_CHROME'), shutil.which('chromium'), shutil.which('google-chrome')]
    cached = Path.home() / '.cache' / 'ms-playwright'
    found += sorted(glob.glob(str(cached / 'chromium-*' / 'chrome-linux*' / 'chrome')))
    return next((one for one in found if one and Path(one).is_file() and _runs(one)), None)


CHROME = _chromium()
# make check sets KAIROS_CHROME_REQUIRED=1: there a page test that cannot start Chromium fails, never skips.
# (KAI-247: skipped, so the landing's check passed with a page that threw on every project.)
REQUIRED = os.environ.get('KAIROS_CHROME_REQUIRED') == '1'
needs_chromium = pytest.mark.skipif(
    CHROME is None and not REQUIRED, reason='no Chromium that starts here (set KAIROS_CHROME)'
)


class Browser:
    """One page of headless Chromium, driven through the DevTools protocol."""

    def __init__(self, folder: Path, width: int, height: int, theme: str) -> None:
        if CHROME is None:
            pytest.fail(
                'no Chromium that starts here: set KAIROS_CHROME, or LD_LIBRARY_PATH for its libraries'
            )
        folder.mkdir(parents=True)
        (folder / 'web').symlink_to(WEB)
        (folder / 'harness.html').write_text(HARNESS)
        handler = functools.partial(_Quiet, directory=str(folder))
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        profile = folder / 'profile'
        self.proc = subprocess.Popen(
            [
                CHROME or '',
                '--headless=new',
                '--no-sandbox',
                '--disable-gpu',
                '--no-first-run',
                '--remote-debugging-port=0',
                f'--user-data-dir={profile}',
                'about:blank',
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ports = profile / 'DevToolsActivePort'
        deadline = time.time() + 30
        while not ports.exists() and time.time() < deadline:
            time.sleep(0.1)
        port = int(ports.read_text().split()[0])
        target = None
        while target is None:
            pages = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list'))
            target = next((one for one in pages if one['type'] == 'page'), None)
            assert time.time() < deadline, 'no page in Chromium'
            time.sleep(0.1)
        self.ws: ClientConnection = connect(target['webSocketDebuggerUrl'], max_size=None)
        self.n = 0
        self.send('Page.enable')
        self.send(
            'Emulation.setDeviceMetricsOverride',
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )
        self.send('Page.navigate', url=f'http://127.0.0.1:{self.server.server_address[1]}/harness.html')
        self.wait('document.readyState === "complete" && !!window.load')
        self.js(f'document.documentElement.dataset.theme = {json.dumps(theme)}')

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
        reply = self.send('Runtime.evaluate', expression=expression, awaitPromise=True, returnByValue=True)
        assert 'exceptionDetails' not in reply, reply
        return reply['result'].get('value')

    def wait(self, expression: str, seconds: float = 5) -> None:
        deadline = time.time() + seconds
        while not self.js(f'!!({expression})'):
            assert time.time() < deadline, f'never true: {expression}'
            time.sleep(0.05)

    def card(self, n: int) -> str:
        return f'document.querySelectorAll(".asks > article.ask")[{n}]'

    def tap(self, selector: str) -> None:
        x, y, shown = self.js(
            f'(() => {{ const b = ({selector}).getBoundingClientRect(); '
            'return [b.left + b.width / 2, b.top + b.height / 2, innerHeight]; })()'
        )
        assert 0 <= y <= shown, f'not on the screen without scrolling: y={y}, height={shown}'
        for kind in ('mousePressed', 'mouseReleased'):
            self.send('Input.dispatchMouseEvent', type=kind, x=x, y=y, button='left', clickCount=1)

    def press_enter(self) -> None:
        for kind in ('keyDown', 'keyUp'):
            self.send(
                'Input.dispatchKeyEvent',
                type=kind,
                key='Enter',
                code='Enter',
                windowsVirtualKeyCode=13,
                text='\r' if kind == 'keyDown' else '',
            )

    def close(self) -> None:
        self.ws.close()
        self.proc.terminate()
        self.proc.wait(timeout=20)
        self.server.shutdown()
        self.server.server_close()


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def browser(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Callable[..., Browser]]:
    made: list[Browser] = []

    def open_page(width: int = 390, height: int = 844, theme: str = 'light') -> Browser:
        one = Browser(tmp_path / f'page-{len(made)}', width, height, theme)
        made.append(one)
        return one

    yield open_page
    for one in made:
        one.close()


SIZES = [(390, 844), (1440, 900)]
THEMES = ['light', 'dark']


def _five() -> list[dict[str, Any]]:
    return [_ask(n) for n in range(1, 6)]


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_tapping_an_answer_keeps_the_card_in_place(
    browser: Callable[..., Browser], width: int, height: int, theme: str
) -> None:
    page = browser(width, height, theme)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(f'{page.card(0)}')
    box = f'{page.card(0)}.getBoundingClientRect()'
    before = page.js(f'[{box}.top, {box}.height, {page.card(1)}.getBoundingClientRect().top]')
    page.tap(f'{page.card(0)}.querySelectorAll("button.opt")[1]')
    page.wait(f'{page.card(0)}.querySelector(".onway")')
    time.sleep(0.4)
    assert page.js(f'{page.card(0)}.querySelector(".onway").textContent').startswith(
        ' Answered: Use two. On its way'
    )
    assert page.js(f'{page.card(0)}.querySelector("h3").textContent') == 'Which way for question 1?'
    after = page.js(f'[{box}.top, {box}.height, {page.card(1)}.getBoundingClientRect().top]')
    assert all(abs(a - b) < 2 for a, b in zip(before, after, strict=True)), (before, after)
    assert (
        page.js(
            f'[...{page.card(0)}.querySelectorAll("button.opt")].every('
            '(b) => getComputedStyle(b).visibility === "hidden")'
        )
        is True
    )
    assert page.js('document.querySelectorAll(".asks > article.ask").length') == 5
    assert page.js(f'{page.card(1)}.getBoundingClientRect().top') < height
    assert page.js(f'{page.card(1)}.querySelector("h3").textContent') == 'Which way for question 2?'


@needs_chromium
def test_a_heard_answer_keeps_its_height_and_says_so(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card(0))
    page.js('window.moveToWay("ask-1", "Use two")')
    page.wait(f'{page.card(0)}.querySelector(".onway")')
    height = page.js(f'{page.card(0)}.getBoundingClientRect().height')
    page.js('window.moveOut("ask-1")')
    page.wait(f'{page.card(0)}.querySelector(".onway").textContent.includes("A session heard it.")')
    assert abs(page.js(f'{page.card(0)}.getBoundingClientRect().height') - height) < 2
    assert page.js(f'{page.card(1)}.querySelector("h3").textContent') == 'Which way for question 2?'


@needs_chromium
def test_a_refused_answer_is_not_shown_as_given(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card(0))
    page.js('window.refuse = true')
    page.js(f'{page.card(0)}.querySelectorAll("button.opt")[1].click()')
    time.sleep(0.6)
    assert page.js(f'{page.card(0)}.querySelector(".onway")') is None
    assert page.js(f'{page.card(0)}.querySelectorAll("button.opt").length') == 2
    assert page.js(f'document.activeElement === {page.card(0)}') is False
    # the same question answered elsewhere must not pull the focus to its card either
    page.js('window.moveToWay("ask-1", "Use one")')
    page.wait(f'{page.card(0)}.querySelector(".onway")')
    time.sleep(0.3)
    assert page.js(f'document.activeElement === {page.card(0)}') is False


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
def test_the_keyboard_keeps_its_place_on_the_answer(
    browser: Callable[..., Browser], width: int, height: int
) -> None:
    page = browser(width, height)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card(0))
    page.js(f'{page.card(0)}.querySelectorAll("button.opt")[0].focus()')
    page.press_enter()
    page.wait(f'{page.card(0)}.querySelector(".onway")')
    time.sleep(0.4)
    assert page.js(f'document.activeElement === {page.card(0)}') is True
    assert (
        page.js(f'{page.card(0)}.querySelector(".onway").textContent').strip().startswith('Answered: Use one')
    )


@needs_chromium
def test_an_answer_elsewhere_and_a_new_question_do_not_reorder(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()[:3]))})')
    page.wait(page.card(2))
    page.js('window.moveToWay("ask-2", "Use one")')
    page.wait(f'{page.card(1)}.querySelector(".onway")')
    page.js(f'window.addAsk({json.dumps(_ask(6))})')
    page.wait('document.querySelectorAll(".asks > article.ask").length === 4')
    titles = page.js('[...document.querySelectorAll(".asks > article.ask h3")].map((h) => h.textContent)')
    assert titles == [f'Which way for question {n}?' for n in (1, 2, 3, 6)]
    assert page.js(f'{page.card(1)}.querySelector(".onway")') is not None


def test_the_question_title_wraps_in_the_css() -> None:
    # A check of the rule itself, which runs everywhere: a long word must break inside the card (KAI-218).
    css = (WEB / 'app.css').read_text()
    rule = re.search(r'(?m)^\.ask h3 \{([^}]*)\}', css)
    assert rule and 'overflow-wrap: anywhere' in rule.group(1)


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
def test_a_long_unbroken_title_wraps_inside_its_card(browser: Callable[..., Browser], theme: str) -> None:
    page = browser(390, 844, theme)
    long = 'Q' * 115 + ' Is the longest question that the card allows, one line, read well enough on a phone?'
    page.js(f'window.load({json.dumps(_overview([_ask(1, question=long), _ask(2)]))})')
    page.wait(page.card(0))
    inside = page.js(
        f'(() => {{ const a = {page.card(0)};'
        ' return [document.documentElement.scrollWidth <= innerWidth,'
        ' a.getBoundingClientRect().right <= innerWidth]; })()'
    )
    assert inside == [True, True]
