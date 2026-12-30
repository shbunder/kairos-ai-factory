"""The time of a ticket is one line under its title, and the project's time per week is on its page: both
whole on the screen at 390 and 320 pixels, and no wider than the screen. Fails on a page without the lines."""

import json
from pathlib import Path

import pytest
import test_asks_stay
from chrome import Chromium
from test_asks_stay import Browser, needs_chromium

# The whole app with the hub's answers faked: one ticket with its time, and the project's weeks.
APP = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', __PATH__);
const project = { id: 'thing', name: 'Thing', about: 'Does things.', role: 'owner', team: [],
  reserve_gap: '',
  counts: { backlog: 0, active: 1, closed: 0 }, week: { sent: 0, alone: 0 }, asks: 0, busy: 0,
  settings: { states: [{ id: 'building', title: 'Building', column: 'active' }], at_most: {},
    coordinator: false } };
const ticket = { key: 'T-1', type: 'story',
  title: 'A ticket with a fairly long title that runs on for a while',
  state: 'building', priority: 3, version: 1, body: 'Some text.', done_when: '', branch: '',
  session: null, area: '', milestone: '', assignee: '', has: null, blocked_by: [],
  waits_for: [], sessions: [], unproven: {}, needs_test: 0, activity: [], results: [], at_ceiling: 0,
  why: null, created: 0, updated: 0, time: __TIME__ };
const weeks = [{ week: '2026-12-14', working: 3725, checks: 712, waiting: 2430, held: 300,
    gap: 0 },
  { week: '2026-12-07', working: 120, checks: 0, waiting: 0, held: 0, gap: 0 },
  { week: '2026-11-30', working: 0, checks: 0, waiting: 0, held: 0, gap: 0 }];
const overview = { me: { owner: true }, projects: [project], machines: [], sessions: [], asks: [],
  on_its_way: [], plans: [] };
window.fetch = async (url) => {
  const u = String(url);
  const body = u.includes('/thread') ? { messages: [], asks: [], lead: null }
    : u.includes('/time') ? weeks : u.includes('/tickets/') ? ticket
    : u.includes('overview') ? overview : u.includes('tickets') ? [ticket] : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

FITS = """(() => {
  const el = document.querySelector(__SELECTOR__).getBoundingClientRect();
  return { left: el.left, right: el.right, screen: innerWidth, wide: document.documentElement.scrollWidth,
           text: document.querySelector(__SELECTOR__).innerText };
})()"""


def page(path: str, time: str) -> str:
    return APP.replace('__PATH__', json.dumps(path)).replace('__TIME__', time)


@needs_chromium
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (320, 640)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_the_time_of_a_ticket_is_one_line_that_fits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    monkeypatch.setattr(
        test_asks_stay,
        'HARNESS',
        page(
            '/p/thing/board/T-1',
            '{working: 3725, checks: 712, waiting: 2430, held: 300, gap: 960, running: true, unmeasured: 1}',
        ),
    )
    one = Browser(tmp_path / 'ticket', width, height, theme, chromium)
    try:
        one.wait("!!document.querySelector('.more-word')")
        one.js("document.querySelector('.more-word').click()")  # where the time went is under More about it
        one.wait("!!document.querySelector('.spent')")
        got = one.js(FITS.replace('__SELECTOR__', "'.spent'"))
    finally:
        one.close()
    assert got['left'] >= 0 and got['right'] <= got['screen'] and got['wide'] <= got['screen'], got
    for word in (
        'Working 1 h 2 min',
        'Checks 12 min',
        'Waiting for you 41 min',
        'Held for a place or a machine 5 min',
        'Not measured 16 min',
        'Still counting',
    ):
        assert word in got['text'], got['text']
    assert 'One session ran before times were kept' in got['text']


@needs_chromium
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (320, 640)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_the_time_per_week_is_on_the_project_page_and_fits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page('/p/thing/sessions', '{}'))
    one = Browser(tmp_path / 'weeks', width, height, theme, chromium)
    try:
        one.wait("!!document.querySelector('.week')")
        got = one.js(FITS.replace('__SELECTOR__', "'.week'"))
        weeks = one.js("[...document.querySelectorAll('.week')].map((week) => week.innerText)")
    finally:
        one.close()
    assert got['left'] >= 0 and got['right'] <= got['screen'] and got['wide'] <= got['screen'], got
    assert len(weeks) == 2, weeks  # the two weeks with time; the one of 2026-11-30 has none
    assert 'Checks 12 min' in weeks[0], weeks
    assert 'Working 2 min' in weeks[1], weeks
