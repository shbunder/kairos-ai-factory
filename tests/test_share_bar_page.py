"""The division of the work on the home page: one bar over the projects, with a line between two parts to
drag, and a number in the row of each. A project at 0 is paused, and there is always a way back. Each size and
theme fits, and the page is saved as a picture when KAIROS_SHOTS names a folder."""

import base64
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import test_asks_stay
from conftest import REPO, Hub
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

from kairos import projects
from kairos.who import OWNER

SIZES = [(1440, 900), (390, 844)]  # wide and narrow
THEMES = ['light', 'dark']
COUNTS = [1, 2, 6]  # one project, two, six

PAGE = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
localStorage.setItem('kairos.look', __LOOK__);
history.replaceState({}, '', '/');
const overview = __OVERVIEW__;
window.sent = [];
window.fetch = async (url, options = {}) => {
  if (options.method && options.method !== 'GET') {
    window.sent.push([String(url), options.method, options.body]);
  }
  const body = String(url).includes('overview') ? overview : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

PIE = """(() => {
  const bar = document.querySelector('.pie-bar');
  const wide = (el) => el.getBoundingClientRect();
  return {
    parts: [...document.querySelectorAll('.pie-part')].map((i) => [i.title, wide(i).width]),
    lines: [...document.querySelectorAll('.pie-line')].map((h) => {
      const r = wide(h);
      return { x: r.left + r.width / 2, y: r.top + r.height / 2, size: Math.min(r.width, r.height) };
    }),
    shares: [...document.querySelectorAll('.proj')].map((p) => [
      p.querySelector('h3').textContent, p.querySelector('.share .field')?.value ?? 'paused',
    ]),
    fits: document.documentElement.scrollWidth <= window.innerWidth
      && [...document.querySelectorAll('.page')].every((p) => p.scrollWidth <= p.clientWidth),
    left: bar && wide(bar).left, width: bar && wide(bar).width,
  };
})()"""


def _overview(hub: Hub, count: int) -> dict[str, Any]:
    """The home page's overview, as the hub makes it for the owner, with `count` projects on it."""
    names = ['Thing', 'Alpha', 'Beta', 'Gamma', 'Delta', 'Epsilon']
    for name in names[:count]:
        if name != 'Thing':
            projects.create(hub.store, OWNER, name.lower(), name, '', REPO.replace('thing', name.lower()), {})
        else:
            projects.create(hub.store, OWNER, 'thing', 'Thing', '', REPO, {})
    return hub.web.get('/api/overview').json()


def _open(
    monkeypatch: pytest.MonkeyPatch,
    open_page: Callable[..., Browser],
    overview: dict[str, Any],
    width: int,
    theme: str,
) -> Browser:
    look = {'theme': theme, 'right': False, 'notify': False}
    html = PAGE.replace('__LOOK__', json.dumps(json.dumps(look))).replace(
        '__OVERVIEW__', json.dumps(overview)
    )
    monkeypatch.setattr(test_asks_stay, 'HARNESS', html)
    page = open_page(width, 900, theme)
    page.wait('document.querySelector(".proj")')
    return page


def _save(page: Browser, name: str) -> None:
    folder = os.environ.get('KAIROS_SHOTS')
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    shot = page.send('Page.captureScreenshot', format='png')['data']
    (Path(folder) / f'{name}.png').write_bytes(base64.b64decode(shot))


def _given(overview: dict[str, Any], **given: float) -> dict[str, Any]:
    for one in overview['shares']:
        one['given'] = given[one['id']]
    return overview


def _shares(page: Browser) -> dict[str, str]:
    return dict(page.js(PIE)['shares'])


def _sent(page: Browser) -> list[dict[str, int]]:
    """Every division the page sent, after the moment it waits for more presses."""
    page.wait('window.sent.length > 0')
    sent = page.js('window.sent')
    assert all(method == 'PUT' and url.endswith('/api/shares') for url, method, _ in sent), sent
    out = [json.loads(body)['shares'] for _, _, body in sent]
    assert all(sum(one.values()) == 100 for one in out), out
    return out


def _drag(page: Browser, line: int, percent: float) -> None:
    """The line is dragged with the mouse to this percent of the bar."""
    pie = page.js(PIE)
    at, to = pie['lines'][line], pie['left'] + pie['width'] * percent / 100
    page.send(
        'Input.dispatchMouseEvent', type='mousePressed', x=at['x'], y=at['y'], button='left', clickCount=1
    )
    for x in ((at['x'] + to) / 2, to):
        page.send('Input.dispatchMouseEvent', type='mouseMoved', x=x, y=at['y'], button='left', buttons=1)
    page.send('Input.dispatchMouseEvent', type='mouseReleased', x=to, y=at['y'], button='left', clickCount=1)


def _press(page: Browser, label: str) -> None:
    page.js(f"document.querySelector('[aria-label={json.dumps(label)}]').click()")


Opens = Callable[..., Browser]


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('count', COUNTS)
def test_the_bar_divides_the_work_and_fits(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
    count: int,
    width: int,
    height: int,
    theme: str,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, count), width, theme)
    pie = page.js(PIE)
    assert pie['fits'], pie
    _save(page, f'pie-{count}-{width}-{theme}')
    if count == 1:  # one project has all the work: nothing to divide, so nothing to see
        assert pie['parts'] == [] and pie['shares'] == [['Thing', 'paused']]
        assert page.js("document.querySelector('.share, .pie-bar')") is None
        return
    assert len(pie['parts']) == count and abs(sum(w for _, w in pie['parts']) - pie['width']) < 2, pie
    assert len(pie['lines']) == count - 1  # between two parts, and never at the end
    assert all(line['size'] >= (44 if width < 760 else 28) for line in pie['lines']), pie
    assert sum(int(n) for _, n in pie['shares']) == 100, pie


@needs_chromium
def test_dragging_a_line_changes_only_the_two_beside_it(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    overview = _given(_overview(hub, 3), thing=40, alpha=40, beta=20)
    page = _open(monkeypatch, browser, overview, 1440, 'light')
    _drag(page, 0, 61)  # between Thing and Alpha: it stops at each 5%
    assert _sent(page) == [{'thing': 60, 'alpha': 20, 'beta': 20}]
    assert _shares(page) == {'Thing': '60', 'Alpha': '20', 'Beta': '20'}


@needs_chromium
def test_dragging_to_the_end_leaves_a_part_that_can_be_dragged_back(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, 2), 1440, 'light')
    _drag(page, 0, 100)
    assert _shares(page) == {'Thing': '95', 'Alpha': '5'}
    _drag(page, 0, 50)
    assert _shares(page) == {'Thing': '50', 'Alpha': '50'}


@needs_chromium
def test_a_project_at_0_is_paused_and_one_press_brings_it_back(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _given(_overview(hub, 2), thing=100, alpha=0), 1440, 'dark')
    _save(page, 'pie-paused-1440-dark')
    assert _shares(page) == {'Thing': '100', 'Alpha': 'paused'}
    _press(page, 'Resume Alpha')
    assert _sent(page) == [{'thing': 50, 'alpha': 50}]


@needs_chromium
def test_presses_on_more_are_sent_as_one_and_the_others_give_way_in_proportion(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    overview = _given(_overview(hub, 3), thing=20, alpha=60, beta=20)
    page = _open(monkeypatch, browser, overview, 1440, 'light')
    for _ in range(4):
        _press(page, 'More for Thing')
    assert _shares(page) == {'Thing': '40', 'Alpha': '45', 'Beta': '15'}
    assert _sent(page) == [{'thing': 40, 'alpha': 45, 'beta': 15}]


@needs_chromium
@pytest.mark.parametrize(
    'typed,held', [('70', '70'), ('100', '95'), ('2', '5'), ('-4', 'paused'), ('0', 'paused')]
)
def test_a_typed_number_holds_within_the_ends(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
    typed: str,
    held: str,
) -> None:
    """Typing 100 does not pause the others unseen: only 0, or Pause, pauses, and only that project."""
    page = _open(monkeypatch, browser, _overview(hub, 2), 1440, 'light')
    page.js(
        '(() => { const f = document.querySelector(\'[aria-label="Percent of the work for Alpha"]\');'
        f" f.value = '{typed}'; f.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()"
    )
    _sent(page)
    assert _shares(page)['Alpha'] == held


@needs_chromium
def test_the_arrow_keys_move_a_line(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, 2), 1440, 'light')
    for key, shift in (('ArrowRight', 'false'), ('ArrowRight', 'true')):
        page.js(
            "document.querySelector('.pie-line').dispatchEvent(new KeyboardEvent('keydown',"
            f" {{key: '{key}', shiftKey: {shift}, bubbles: true}}))"
        )
    assert _sent(page)[-1] == {'thing': 56, 'alpha': 44}


@needs_chromium
def test_a_project_keeps_its_colour_when_another_is_renamed_or_archived(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    _overview(hub, 4)
    projects.update(hub.store, OWNER, 'alpha', archived=True)
    projects.update(hub.store, OWNER, 'beta', name='Zeta')
    page = _open(monkeypatch, browser, hub.web.get('/api/overview').json(), 1440, 'light')
    colours = page.js(
        "Object.fromEntries([...document.querySelectorAll('.proj h3')].map((h) =>"
        " [h.textContent, h.querySelector('i').className]))"
    )
    assert colours == {'Thing': 'hue hue-0', 'Zeta': 'hue hue-2', 'Gamma': 'hue hue-3'}


@needs_chromium
def test_a_project_that_gets_clearly_less_says_why_in_one_sentence(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    overview = _overview(hub, 2)
    overview['shares'][0]['why'] = 'Its other work waits for the Mac.'
    page = _open(monkeypatch, browser, overview, 1440, 'light')
    assert page.js("[...document.querySelectorAll('.why-less')].map((x) => x.textContent)") == [
        'Its other work waits for the Mac.'
    ]
