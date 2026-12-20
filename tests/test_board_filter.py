"""The filter box and New ticket of the board are whole on the screen at phone width, at 390 and 320 pixels,
with the toolbar not scrolled. Fails on the page as it was, where New ticket sits past the edge."""

from collections.abc import Callable

import pytest
import test_asks_stay
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

# The whole app, as the hub serves it, with the hub's answers faked: the board of one project, with tickets
# that have an area and a milestone, so that its toolbar has every control it has on a real board.
APP = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', '/p/thing/board');
const one = (n, area, milestone) => ({
  key: `T-${n}`, title: `A ticket with a fairly long title, number ${n}`, type: 'story', state: 'backlog',
  area, milestone, priority: 3, body: '', done_when: '', branch: '', session: '', assignee: '', has: null,
  blocked_by: [], covers: [], waits_for: [], sessions: [], gate: null, unproven: {}, needs_test: 0,
  activity: [], ask: null, updated: 0, created: 0,
});
const tickets = [one(1, 'web', 'v1'), one(2, 'machines', 'v2')];
const project = {
  id: 'thing', name: 'Thing', about: 'Does things.', role: 'owner', team: [], reserve_gap: '',
  counts: { backlog: 2, active: 0, closed: 0 }, week: { sent: 0, alone: 0 }, asks: 0, busy: 0,
  settings: {
    states: [{ id: 'backlog', title: 'Backlog', column: 'backlog' }], at_most: {}, coordinator: false,
  },
};
const overview = {
  me: { owner: true }, projects: [project], machines: [], sessions: [], asks: [], on_its_way: [],
};
window.fetch = async (url) => {
  const body = String(url).includes('tickets') ? tickets : String(url).includes('overview') ? overview : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

MEASURE = """(() => {
  const box = document.querySelector('.head .find').getBoundingClientRect();
  const add = document.querySelector('.head button.main-act').getBoundingClientRect();
  const row = document.querySelector('.head');
  const head = row.getBoundingClientRect();
  return { left: box.left, right: box.right, width: box.width, height: box.height, screen: innerWidth,
           headRight: head.right, headScroll: row.scrollWidth - row.clientWidth,
           addLeft: add.left, addRight: add.right, addHeight: add.height };
})()"""


@pytest.fixture
def app_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', APP)


@needs_chromium
@pytest.mark.parametrize('width,height', [(390, 844), (320, 640)])
def test_the_filter_box_and_new_ticket_are_whole_on_the_screen_at_phone_width(
    browser: Callable[..., Browser],  # noqa: F811
    app_page: None,
    width: int,
    height: int,
) -> None:
    page = browser(width, height)
    page.wait('document.querySelector(".head .find input")')
    page.wait('!!document.querySelector(".head button.main-act")')
    got = page.js(MEASURE)
    # Whole on the screen, and not only by scrolling the toolbar: nothing is cut off (page-design rule 11).
    assert got['headScroll'] == 0, got
    assert got['left'] >= 0 and got['right'] <= got['screen'], got
    assert got['addLeft'] >= 0 and got['addRight'] <= got['screen'], got
    assert got['right'] <= got['headRight'] and got['addRight'] <= got['headRight'], got
    assert got['width'] >= 120, got
    assert got['height'] >= 44 and got['addHeight'] >= 44, got
