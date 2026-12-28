"""The page shows one question at a time, and never changes it under a finger that is about to tap (KAI-219,
KAI-373). What is new waits in the list, and a question that ended says so and waits for a tap. The browser
tests run the real page in headless Chromium, with made-up questions; they are skipped where no Chromium
starts."""

import base64
import functools
import http.server
import json
import re
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from chrome import PATIENT, Chromium, PageServer, needs_chromium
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
window.takeAway = (id) => { state.asks = state.asks.filter((a) => a.id !== id); show(); };
window.addFirst = (a) => { state.asks = [a, ...state.asks]; show(); };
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
        'plans': [],
    }


def _run(call: str) -> Any:
    # Node reads a .js file here as CommonJS, so the module is loaded from a data address.
    source = base64.b64encode(STAYS.read_bytes()).decode()
    script = (
        f"const {{ deck, keeps }} = await import('data:text/javascript;base64,{source}');\n"
        f'console.log(JSON.stringify({call}));'
    )
    out = subprocess.run(
        ['node', '--input-type=module', '-e', script], capture_output=True, text=True, check=True, timeout=60
    ).stdout
    return json.loads(out)


def _deck(
    held: dict[str, Any] | None,
    open_: list[dict[str, Any]],
    answered: list[dict[str, Any]] | None = None,
    later: list[str] | None = None,
) -> dict[str, Any]:
    given = ', '.join(json.dumps(one) for one in (held, open_, answered or []))
    return _run(f'deck({given}, new Set({json.dumps(later or [])}))')


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [one['id'] for one in rows]


def test_the_first_question_of_the_hub_is_shown() -> None:
    now = _deck(None, [_ask(2), _ask(1)])
    assert (now['shown']['id'], now['at'], _ids(now['list'])) == ('ask-2', 0, ['ask-2', 'ask-1'])
    assert _deck(None, [])['shown'] is None


def test_a_question_that_goes_first_does_not_take_the_place_of_the_one_that_is_shown() -> None:
    held = _ask(1)
    now = _deck(held, [_ask(3, kind='permission'), _ask(1, holds=5, advice='Other words.'), _ask(2)])
    assert (now['shown']['id'], now['at']) == ('ask-1', 1)
    assert now['shown'] == {**held, 'refused': None}  # as it came up: nothing on it moves


def test_the_card_hears_that_its_pictures_are_old_and_why_an_answer_did_not_go() -> None:
    now = _deck(_ask(1), [_ask(1, pictures_old=True, refused='The session is gone.')])
    assert (now['shown']['pictures_old'], now['shown']['refused']) == (True, 'The session is gone.')


def test_a_question_that_ended_stays_and_says_so() -> None:
    now = _deck(_ask(1), [_ask(2)])
    assert (now['shown']['id'], now['shown']['ended'], now['at']) == ('ask-1', True, -1)


def test_an_answer_keeps_what_the_open_card_had() -> None:
    held = _ask(1)
    way = {k: v for k, v in held.items() if k != 'yours'} | {'answer': 'Use two', 'on_its_way': True}
    shown = _deck(held, [_ask(2)], [way])['shown']
    assert (shown['yours'], shown['options']) == (True, ['Use one', 'Use two'])
    assert (shown['answer'], shown['on_its_way'], shown['heard']) == ('Use two', True, False)
    assert _deck(shown, [_ask(2)])['shown']['heard'] is True  # no session is told of it any more


def test_an_answer_that_was_put_away_elsewhere_says_so_and_not_that_it_was_heard() -> None:
    way = _ask(1, answer='Use two', on_its_way=True, nobody=True, waits='')
    held = _deck(_ask(1), [_ask(2)], [way])['shown']
    assert (held['nobody'], held['away']) == (True, False)
    for _ in range(2):  # it still says so when the page hears of something else
        held = _deck(held, [_ask(2)])['shown']
        assert (held['id'], held['away'], held['heard'], held['nobody']) == ('ask-1', True, False, False)


def test_an_answer_that_was_taken_back_opens_its_card_again() -> None:
    held = _ask(1, ended=True, on_its_way=True)
    shown = _deck(held, [_ask(1, refused='Nobody hears it.')])['shown']
    assert 'ended' not in shown and 'on_its_way' not in shown and shown['refused'] == 'Nobody hears it.'


def test_what_is_put_off_comes_last_and_does_not_come_up_by_itself() -> None:
    both = [_ask(1), _ask(2)]
    now = _deck(None, both, later=['ask-1'])
    assert (now['shown']['id'], _ids(now['list'])) == ('ask-2', ['ask-2', 'ask-1'])
    now = _deck(None, both, later=['ask-1', 'ask-2'])
    assert now['shown'] is None and len(now['list']) == 2


def test_news_that_was_seen_keeps_its_place() -> None:
    given = ', '.join(json.dumps(one) for one in ([_ask(1), _ask(2)], [_ask(2), _ask(3)]))
    rows = _run(f'keeps({given})')
    assert [(one['id'], one.get('gone')) for one in rows] == [
        ('ask-1', True), ('ask-2', None), ('ask-3', None),
    ]  # fmt: skip


# --- the page itself, in headless Chromium ---


class Browser:
    """One page of the shared headless Chromium (chrome.py), in a browser context of its own, driven through
    the DevTools protocol. Its folder holds the harness and the web files that it serves."""

    def __init__(self, folder: Path, width: int, height: int, theme: str, chromium: Chromium) -> None:
        folder.mkdir(parents=True)
        (folder / 'web').symlink_to(WEB)
        (folder / 'harness.html').write_text(HARNESS)
        handler = functools.partial(_Quiet, directory=str(folder))
        self.server = PageServer(('127.0.0.1', 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        address, self.release = chromium.new_page()
        self.ws: ClientConnection = connect(address, max_size=None)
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

    def wait(self, expression: str, seconds: float = PATIENT) -> None:
        deadline = time.time() + seconds
        while not self.js(f'!!({expression})'):
            assert time.time() < deadline, f'never true: {expression}'
            time.sleep(0.05)

    def card(self) -> str:
        """The one question that is shown."""
        return 'document.querySelector(".deck > article.ask")'

    def button(self, words: str) -> str:
        """A button of the questions, by its words."""
        found = f'(b) => b.textContent.trim() === {json.dumps(words)}'
        return f'[...document.querySelectorAll(".deck button")].find({found})'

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
        self.release()  # its page and its browser context end; the Chromium goes on for the next test
        self.server.shutdown()
        self.server.server_close()


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def browser(tmp_path: Path, chromium: Chromium) -> Iterator[Callable[..., Browser]]:
    made: list[Browser] = []

    def open_page(width: int = 390, height: int = 844, theme: str = 'light') -> Browser:
        one = Browser(tmp_path / f'page-{len(made)}', width, height, theme, chromium)
        made.append(one)
        return one

    yield open_page
    for one in made:
        one.close()


SIZES = [(390, 844), (1440, 900)]
THEMES = ['light', 'dark']


def _five() -> list[dict[str, Any]]:
    return [_ask(n) for n in range(1, 6)]


LATER = 'new Promise((done) => setTimeout(done, 450))'  # a tap just after a change counts for nothing


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_tapping_an_answer_keeps_the_card_in_place(
    browser: Callable[..., Browser], width: int, height: int, theme: str
) -> None:
    page = browser(width, height, theme)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card())
    box = f'{page.card()}.getBoundingClientRect()'
    before = page.js(f'[{box}.top, {box}.height]')
    page.tap(f'{page.card()}.querySelectorAll("button.opt")[1]')
    page.wait(f'{page.card()}.querySelector(".onway")?.textContent.includes("On its way")')
    page.js(LATER)
    assert page.js(f'{page.card()}.querySelector(".onway").textContent').startswith(
        ' Answered: Use two. On its way'
    )
    assert page.js(f'{page.card()}.querySelector("h3").textContent') == 'Which way for question 1?'
    after = page.js(f'[{box}.top, {box}.height]')
    assert all(abs(a - b) < 2 for a, b in zip(before, after, strict=True)), (before, after)
    assert (
        page.js(
            f'[...{page.card()}.querySelectorAll("button.opt")].every('
            '(b) => getComputedStyle(b).visibility === "hidden")'
        )
        is True
    )
    assert page.js('document.querySelectorAll(".deck > article.ask").length') == 1
    page.tap(page.button('Next question'))
    page.wait(f'{page.card()}.querySelector("h3").textContent === "Which way for question 2?"')


@needs_chromium
def test_a_heard_answer_keeps_its_height_and_says_so(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card())
    page.js('window.moveToWay("ask-1", "Use two")')
    page.wait(f'{page.card()}.querySelector(".onway")')
    height = page.js(f'{page.card()}.getBoundingClientRect().height')
    page.js('window.moveOut("ask-1")')
    page.wait(f'{page.card()}.querySelector(".onway").textContent.includes("A session heard it.")')
    assert abs(page.js(f'{page.card()}.getBoundingClientRect().height') - height) < 2
    assert page.js(f'{page.card()}.querySelector("h3").textContent') == 'Which way for question 1?'


@needs_chromium
def test_a_question_that_ended_says_so_and_waits_for_a_tap(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()[:2]))})')
    page.wait(page.card())
    page.js('window.takeAway("ask-1")')
    page.wait(f'{page.card()}.querySelector(".onway")?.textContent.includes("This question has ended")')
    page.js(LATER)
    assert page.js(f'{page.card()}.dataset.ask') == 'ask-1'  # it does not go by itself
    page.tap(page.button('Next question'))
    page.wait(f'{page.card()}.dataset.ask === "ask-2"')
    page.js('window.takeAway("ask-2")')
    page.wait(page.button('Close'))
    page.js(LATER)
    page.tap(page.button('Close'))
    page.wait(f'!{page.card()}')


@needs_chromium
def test_a_tap_just_after_the_card_changed_is_not_for_the_new_one(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()[:2]))})')
    page.wait(page.card())
    # Later, and at once a tap on an answer of the card that came up: it was still on its way.
    page.js(f"""(async () => {{ {page.button('Later')}.click();
      while ({page.card()}.dataset.ask !== 'ask-2') await new Promise(requestAnimationFrame);
      {page.card()}.querySelector('button.opt').click(); }})()""")
    page.js(LATER)
    assert page.js(f'{page.card()}.querySelector(".onway")') is None
    page.js(f'{page.card()}.querySelector("button.opt").click()')
    page.wait(f'{page.card()}.querySelector(".onway")')


@needs_chromium
def test_later_leaves_the_question_open_and_all_of_them_are_in_a_list(
    browser: Callable[..., Browser],
) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()[:2]))})')
    page.wait(page.card())
    page.tap(page.button('Later'))
    page.wait(f'{page.card()}.dataset.ask === "ask-2"')
    page.tap(page.button('Later'))
    page.wait(f'!{page.card()}')
    assert 'You put 2 questions off for later.' in page.js('document.querySelector(".deck").innerText')
    page.tap(page.button('Show all'))
    page.wait('document.querySelectorAll(".ask-line").length === 2')
    page.tap('document.querySelectorAll(".ask-line")[1]')
    page.wait(f'{page.card()}?.dataset.ask === "ask-2"')
    page.wait(f'document.activeElement === {page.card()}')


@needs_chromium
def test_a_tap_before_the_list_is_painted_still_takes_the_keyboard_to_the_card(
    browser: Callable[..., Browser],
) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()[:2]))})')
    page.wait(page.card())
    page.js(f"""(async () => {{ {page.button('Show all')}.click();
      for (let i = 0; i < 50 && !document.querySelector('.ask-line'); i++) await Promise.resolve();
      document.querySelectorAll('.ask-line')[1].click(); }})()""")
    page.wait(f'{page.card()}?.dataset.ask === "ask-2"')
    page.wait(f'document.activeElement === {page.card()}')


@needs_chromium
def test_a_refused_answer_is_not_shown_as_given(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card())
    page.js('window.refuse = true')
    page.js(f'{page.card()}.querySelectorAll("button.opt")[1].click()')
    time.sleep(0.6)
    assert page.js(f'{page.card()}.querySelector(".onway")') is None
    assert page.js(f'{page.card()}.querySelectorAll("button.opt").length') == 2
    assert page.js(f'document.activeElement === {page.card()}') is False
    # the same question answered elsewhere must not pull the focus to its card either
    page.js('window.moveToWay("ask-1", "Use one")')
    page.wait(f'{page.card()}.querySelector(".onway")')
    time.sleep(0.3)
    assert page.js(f'document.activeElement === {page.card()}') is False


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
def test_the_keyboard_keeps_its_place_on_the_answer(
    browser: Callable[..., Browser], width: int, height: int
) -> None:
    page = browser(width, height)
    page.js(f'window.load({json.dumps(_overview(_five()))})')
    page.wait(page.card())
    page.js(f'{page.card()}.querySelectorAll("button.opt")[0].focus()')
    page.press_enter()
    page.wait(f'{page.card()}.querySelector(".onway")')
    time.sleep(0.4)
    assert page.js(f'document.activeElement === {page.card()}') is True
    assert (
        page.js(f'{page.card()}.querySelector(".onway").textContent').strip().startswith('Answered: Use one')
    )


@needs_chromium
def test_new_questions_move_nothing_on_the_card_that_is_shown(browser: Callable[..., Browser]) -> None:
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview(_five()[:1]))})')
    page.wait(page.card())
    top = f'{page.card()}.querySelector("button.opt").getBoundingClientRect().top'
    before = page.js(top)
    page.js(f'window.addAsk({json.dumps(_ask(6))})')
    page.js(f'window.addFirst({json.dumps(_ask(7, kind="permission"))})')
    page.wait('document.querySelector(".deckbar .count")?.textContent === "2 of 3"')
    assert page.js(f'{page.card()}.dataset.ask') == 'ask-1' and abs(page.js(top) - before) < 1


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
    page.wait(page.card())
    inside = page.js(
        f'(() => {{ const a = {page.card()};'
        ' return [document.documentElement.scrollWidth <= innerWidth,'
        ' a.getBoundingClientRect().right <= innerWidth]; })()'
    )
    assert inside == [True, True]


@needs_chromium
def test_only_an_answer_no_session_waits_for_can_be_put_away(browser: Callable[..., Browser]) -> None:
    page = browser()
    kept = _ask(1, answer='Use two', on_its_way=True, nobody=True, waits='', ticket=None)
    going = _ask(2, answer='Use one', on_its_way=True, nobody=False, waits='it waits for its machine')
    page.js(f'window.load({json.dumps(_overview([_ask(3)], [kept, going]))})')
    page.wait('document.querySelectorAll(".way").length === 2')
    said = page.js("""[...document.querySelectorAll('.way')].map((one) => [
      one.querySelector('.onway').textContent.trim(), one.querySelector('button')?.textContent ?? null])""")
    assert said == [
        ['Answered: Use two. No session waits for this answer any more.', 'Put away'],
        ['Answered: Use one. On its way: it waits for its machine.', None],
    ]
    assert 'Put away' not in page.js(f'{page.card()}.textContent')  # nor has one with no answer yet
