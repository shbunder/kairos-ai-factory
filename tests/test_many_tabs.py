"""Many tabs of the hub open side by side in one browser. It allows six connections to one address, for all
its tabs together, so they share the one on which the hub tells what changed (KAI-414). It belongs to none
of them: whichever closes, the others still hear."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from chrome import ELSEWHERE, Chromium
from conftest import listening, until
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import asks, docs, tickets_write
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER, make_key

pytestmark = needs_chromium

PAGES = {
    '/': 'Thing',
    '/p/thing': 'Bread',
    '/p/thing/sessions': 'Nobody is at work now',
    '/p/thing/docs/plan': 'Bake at dawn',
    '/p/thing/docs/oven': 'Hot stones',
    '/p/thing/history': 'nothing finished',
    '/p/thing/settings': 'Main branch',
    '/settings': 'Connect a computer',
    '/p/thing/board/T-1': 'Sourdough',
}
DOOR = 'document.querySelector(".door input")'
# The two long waits of the page are short here: how seldom a tab out of sight asks, and how often a tab asks
# whether the worker is there.
SHORT = """{
  const wait = window.setTimeout, beat = window.setInterval;
  window.setTimeout = (what, ms, ...more) => wait(what, ms === 20000 ? 300 : ms, ...more);
  window.setInterval = (what, ms, ...more) => beat(what, ms === 15000 ? 1000 : ms, ...more);
}"""
OUT_OF_SIGHT = """
Object.defineProperty(document, 'hidden', { get: () => true });
window.notices = [];
window.Notification = class {
  static permission = 'granted';
  constructor(text, { tag }) { notices.push([text, tag]); }
};
"""


class Front:
    """What stands before the hub. While `cut`, it ends the news and refuses new connections for it."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub
        self.state = hub.state
        self.cut = False
        self.refused = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get('path') != '/api/news':
            await self.hub(scope, receive, send)
            return
        if self.cut:
            self.refused += 1
            await send({'type': 'http.response.start', 'status': 503, 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})
            return
        ended = False

        async def passed(message: Any) -> None:
            nonlocal ended
            if ended:
                return
            if self.cut and message['type'] == 'http.response.body':
                ended = True
                message = {'type': 'http.response.body', 'body': b''}
            await send(message)

        await self.hub(scope, receive, passed)


@pytest.fixture
def front(store: Store, tmp_path: Path) -> Front:
    told = Settings(data=tmp_path / 'data', address=f'http://{ELSEWHERE}')
    return Front(make_hub(told, store, ticks=3600))


@pytest.fixture
def address(front: Front) -> Iterator[str]:
    with listening(front) as one:
        yield one


type Open = Callable[..., list[HubPage]]


@pytest.fixture
def tabs(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[Open]:
    """Opens tabs in one browser context until there are so many, each on a page of its own."""
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Sourdough')
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dawn', title='The plan')
    docs.save(store, OWNER, 'thing', 'oven', 'Hot stones', title='The oven')
    made: list[HubPage] = []

    def opened(many: int, first: str = '', host: str = '127.0.0.1') -> list[HubPage]:
        at = address.replace('127.0.0.1', host)
        for path in list(PAGES)[len(made) : many]:
            beside = made[0] if made else None
            made.append(HubPage(chromium, at, store, beside=beside, first=SHORT + first))
            made[-1].open(path)
        return made

    yield opened
    for one in made:
        one.close()


def _hears(tabs: list[HubPage], store: Store) -> None:
    """A new question is in the title of each tab, wherever it stands."""
    waiting = len(store.all('SELECT id FROM asks')) + 1
    asks.ask(store, OWNER, 'thing', f'Question {waiting}?', '', ['Yes', 'No'])
    _shows(tabs, waiting)


def _shows(tabs: list[HubPage], waiting: int) -> None:
    for tab in tabs:
        tab.wait(f'document.title.startsWith("({waiting}) ")')


@pytest.mark.parametrize('host', ['127.0.0.1', ELSEWHERE])
def test_nine_tabs_each_show_their_page_and_hear_news(tabs: Open, store: Store, host: str) -> None:
    nine = tabs(9, host=host)
    assert len(nine) == 9
    for tab, shows in zip(nine, PAGES.values(), strict=True):
        assert tab.js('isSecureContext') == (host != ELSEWHERE)
        tab.wait(f'document.body.innerText.includes({json.dumps(shows)})')
        tab.wait('!asking.size')  # nothing the page asked for is left without an answer
    _hears(nine, store)


def test_whichever_tab_leaves_or_closes_the_others_hear_what_comes_next(tabs: Open, store: Store) -> None:
    four = tabs(4)
    _hears(four, store)
    four[0].send('Page.navigate', url=four[0].address + '/web/mark.svg')  # one goes elsewhere
    four[0].wait('location.pathname === "/web/mark.svg"')
    _hears(four[1:], store)
    while len(four) > 1:
        four.pop(0).close()
        _hears(four, store)


def test_when_the_browser_ends_the_worker_the_tabs_start_another_and_miss_nothing(
    tabs: Open, store: Store, chromium: Chromium
) -> None:
    three = tabs(3)
    _hears(three, store)
    assert chromium.end_shared_workers(three[0].target) == 1
    _hears(three, store)  # asked while no tab listened
    _hears(three, store)


def test_a_tab_opened_while_the_connection_is_away_misses_nothing(
    tabs: Open, store: Store, front: Front
) -> None:
    two = tabs(2)
    _hears(two, store)
    front.cut = True
    store.tell('thing', 'tickets')  # the connection says something, and so finds that it is cut
    until(lambda: front.refused)
    three = tabs(3)
    _shows(three, 1)
    three[2].settle()
    asks.ask(store, OWNER, 'thing', 'Asked while no tab hears?', '', ['Yes', 'No'])
    front.cut = False
    _shows(three, 2)
    _hears(three, store)


def test_a_question_gives_its_notice_when_no_tab_is_in_sight(tabs: Open, store: Store) -> None:
    three = tabs(3, first=OUT_OF_SIGHT)
    _hears(three, store)
    for tab in three:  # a notice each, with one tag: the browser shows it once
        tab.wait('notices.length')
        assert tab.js('notices.map(([text]) => text)') == ['Question 1?']
    assert len({tab.js('notices[0][1]') for tab in three}) == 1


def test_signing_out_in_one_tab_closes_every_tab_and_signing_in_opens_it(tabs: Open, store: Store) -> None:
    three = tabs(3)
    _hears(three, store)
    three[1].js("fetch('/api/sign-out', { method: 'POST', headers: { 'X-Kairos': '1' } }).then(() => true)")
    three[1].open('/', '.door')  # as the button does
    for tab in three:
        tab.wait(DOOR)
    # Signed in again in one, the connection is a new one: nothing of the old sign-in is left in it.
    key = json.dumps(json.dumps({'key': make_key(store, 'owner', 'again')}))
    three[2].js(f"""fetch('/api/sign-in', {{ method: 'POST', body: {key},
      headers: {{ 'X-Kairos': '1', 'Content-Type': 'application/json' }} }}).then((r) => r.json())""")
    three[2].open('/')
    _hears(three[2:], store)


def test_a_sign_in_that_ended_closes_every_tab(tabs: Open, store: Store) -> None:
    three = tabs(3)
    _hears(three, store)
    store.run("UPDATE keys SET revoked = 1 WHERE kind = 'owner'")
    store.tell('thing', 'tickets')
    for tab in three:
        tab.wait(DOOR)


@pytest.mark.parametrize(
    'without',
    [
        'delete window.SharedWorker;',
        "window.SharedWorker = class { constructor() { throw new Error('not allowed'); } };",
        """{ const real = window.SharedWorker;
          window.SharedWorker = class { constructor(at, how) { return new real(at + '.gone', how); } }; }""",
    ],
    ids=['not there', 'not allowed', 'does not load'],
)
def test_where_tabs_cannot_share_each_listens_by_itself(tabs: Open, store: Store, without: str) -> None:
    two = tabs(2, first=without)
    _hears(two, store)
    _hears(two, store)
