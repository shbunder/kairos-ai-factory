"""How fast the work goes is on the project's page, whole at 1440, 390 and 320 pixels, light and dark. The
numbers come from the hub's `pace` route; here it answers with fixed numbers, and the page must say each."""

import json
from pathlib import Path

import pytest
import test_asks_stay
from chrome import Chromium
from test_asks_stay import Browser, needs_chromium

# The whole app with the hub's answers faked: one project with its page, and its pace.
APP = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', '/p/thing/sessions');
localStorage.setItem('kairos.look', JSON.stringify({ theme: '__THEME__', right: false, notify: false }));
const project = { id: 'thing', name: 'Thing', about: 'Does things.', role: 'owner', team: [],
  reserve_gap: '', counts: { backlog: 0, active: 1, closed: 0 }, week: { sent: 0, alone: 0 }, asks: 0,
  busy: 0,
  settings: { states: [{ id: 'building', title: 'Building', column: 'active' }], at_most: {},
    coordinator: false } };
const overview = { me: { owner: true }, projects: [project], machines: [], sessions: [], asks: [],
  on_its_way: [], plans: [] };
const pace = __PACE__;
window.fetch = async (url) => {
  const u = String(url);
  const body = u.includes('/thread') ? { messages: [], asks: [], lead: null }
    : u.includes('/pace') ? pace
    : u.includes('/time') ? []
    : u.includes('overview') ? overview : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

WEEKS = [
    {'week': '2026-12-07', 'stories': 3, 'closed_by_kairos': 0},
    {'week': '2026-11-30', 'stories': 0, 'closed_by_kairos': 65},
]
WEEKS += [{'week': f'2026-11-{23 - 7 * n:02d}', 'stories': 0, 'closed_by_kairos': 0} for n in range(6)]
PACE = {
    'since': 1796860000.0,
    'ready': 'Ready',
    'done': 'Done',
    'weeks': WEEKS,
    'finished': {'stories': 3, 'timed': 2, 'median': 259200},
    'states': [
        {
            'state': 'Idea',
            'column': 'backlog',
            'visits': 3,
            'median': 86400,
            'total': 259200,
            'standing': 1,
            'not_timed': 0,
        },
        {
            'state': 'Building',
            'column': 'active',
            'visits': 2,
            'median': 172800,
            'total': 345600,
            'standing': 1,
            'not_timed': 0,
        },
        {
            'state': 'Built',
            'column': None,
            'visits': 1,
            'median': 43200,
            'total': 43200,
            'standing': 0,
            'not_timed': 1,
        },
        {
            'state': 'Done',
            'column': 'closed',
            'visits': 0,
            'median': None,
            'total': 0,
            'standing': 3,
            'not_timed': 0,
        },
    ],
    'holes': {'start': 2, 'unrecorded': 1, 'visits_by_kairos': 1, 'closed_by_kairos': 65, 'no_ready': 1},
}

FITS = """(() => {
  const el = document.querySelector(__SELECTOR__).getBoundingClientRect();
  return { left: el.left, right: el.right, screen: innerWidth, wide: document.documentElement.scrollWidth,
           text: document.querySelector(__SELECTOR__).innerText };
})()"""


def page(pace: dict, theme: str = 'light') -> str:
    """The app keeps its look in the browser: `theme` is set there, as the owner's choice of the page."""
    return APP.replace('__PACE__', json.dumps(pace)).replace('__THEME__', theme)


@needs_chromium
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844), (320, 640)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_how_fast_the_work_goes_is_on_the_page_and_fits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page(PACE, theme))
    one = Browser(tmp_path / 'pace', width, height, theme, chromium)
    try:
        one.wait("!!document.querySelector('.pace h2')")
        one.wait("!!document.querySelector('.pace .week')")
        got = one.js(FITS.replace('__SELECTOR__', "'.pace'"))
        weeks = one.js("[...document.querySelectorAll('.pace .week')].map((week) => week.innerText)")
    finally:
        one.close()
    assert got['left'] >= 0 and got['right'] <= got['screen'] and got['wide'] <= got['screen'], got
    for word in (
        'How fast the work goes',
        'Stories finished per week',
        'Week of',
        '3 stories finished',
        '65 closed at once by a move of Kairos, not counted here',
        'The median is 3 days, over 2 stories of the 3 finished by a person or an agent.',
        'Time in each state',
        'Built (taken out)',
        'The slowest step is Building, with a median of 2 days.',
        'Not in the numbers',
        '2 tickets have no record of the state they began in',
        '1 ticket has no record at all',
        '1 finished story has no record of when it became ready',
    ):
        assert word in got['text'], (word, got['text'])
    assert 'Done' not in got['text'].split('Time in each state')[1], got[
        'text'
    ]  # a closed state is not a step
    assert sum(w.startswith('Week of') for w in weeks) == 2, weeks  # the two weeks with stories or a closing


@needs_chromium
def test_a_project_with_no_record_says_so_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium
) -> None:
    nothing = {'stories': 0, 'timed': 0, 'median': None}
    empty = {
        **PACE,
        'since': None,
        'weeks': WEEKS,
        'states': [],
        'finished': nothing,
        'holes': {'start': 0, 'unrecorded': 0, 'visits_by_kairos': 0, 'closed_by_kairos': 0, 'no_ready': 0},
    }
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page(empty, 'dark'))
    one = Browser(tmp_path / 'empty', 1440, 900, 'light', chromium)
    try:
        one.wait("!!document.querySelector('.pace h2')")
        text = one.js("document.querySelector('.pace').innerText")
    finally:
        one.close()
    assert text.count('The board has no record yet.') == 1, text
    assert 'Stories finished per week' not in text and 'Not in the numbers' not in text, text
