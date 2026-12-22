"""The owner's pie on the home page: one bar divided over the projects, with what each was given beside what
it got.
A part is dragged or moved with the keyboard, and that sends the owner's share. Each size and theme fits, and
the
bar is saved as a picture when KAIROS_SHOTS names a folder."""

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
  if (!bar) return null;
  const box = bar.getBoundingClientRect();
  const inside = (el) => {
    const r = el.getBoundingClientRect();
    return r.left >= box.left - 1 && r.right <= box.right + 1;
  };
  return {
    parts: [...bar.querySelectorAll(':scope > i')].map((i) => i.getBoundingClientRect().width),
    handles: [...bar.querySelectorAll('.pie-handle')].map((h) => ({
      label: h.getAttribute('aria-label'),
      now: Number(h.getAttribute('aria-valuenow')),
      inside: inside(h),
      size: Math.min(h.getBoundingClientRect().width, h.getBoundingClientRect().height),
    })),
    legend: [...document.querySelectorAll('.pie-legend li')].map(
      (li) => li.textContent.replace(/\\s+/g, ' ').trim(),
    ),
    fits: document.documentElement.scrollWidth <= window.innerWidth,
    width: box.width,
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
    page.wait('document.querySelector(".pie-bar")')
    return page


def _save(page: Browser, name: str) -> None:
    folder = os.environ.get('KAIROS_SHOTS')
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    shot = page.send('Page.captureScreenshot', format='png')['data']
    (Path(folder) / f'{name}.png').write_bytes(base64.b64decode(shot))


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('count', COUNTS)
def test_the_bar_divides_the_pie_and_fits(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    hub: Hub,
    count: int,
    width: int,
    height: int,
    theme: str,
) -> None:
    overview = _overview(hub, count)
    page = _open(monkeypatch, browser, overview, width, theme)
    pie = page.js(PIE)
    assert pie is not None and pie['fits'], pie
    assert len(pie['legend']) == count, pie
    assert len(pie['parts']) == count and abs(sum(pie['parts']) - pie['width']) < 2, pie
    if count == 1:
        assert pie['handles'] == []  # one project has the whole pie: nothing to divide
    else:
        assert len(pie['handles']) == count
        assert all(h['size'] >= 28 for h in pie['handles']), pie  # the last one reaches past the bar's edge
    _save(page, f'pie-{count}-{width}-{theme}')


@needs_chromium
def test_a_key_moves_the_part_and_sends_the_owners_share(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    hub: Hub,
) -> None:
    overview = _overview(hub, 2)
    page = _open(monkeypatch, browser, overview, 1440, 'light')
    before = {p['id']: p['given'] for p in overview['shares']}
    page.js(
        "document.querySelector('.pie-handle').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}))"
    )
    sent = page.js('window.sent')
    assert len(sent) == 1, sent
    url, method, body = sent[0]
    assert method == 'PUT' and url.endswith('/share'), sent
    project = url.split('/')[-2]
    assert json.loads(body) == {'share': round(before[project]) + 1}, (sent, before)


@needs_chromium
def test_a_project_that_gets_clearly_less_says_why_in_one_sentence(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    hub: Hub,
) -> None:
    overview = _overview(hub, 2)
    overview['shares'][0]['why'] = 'Its other work waits for the Mac.'
    page = _open(monkeypatch, browser, overview, 1440, 'light')
    assert page.js("document.querySelector('.pie-why')?.textContent") == 'Its other work waits for the Mac.'
    assert page.js("document.querySelectorAll('.pie-why').length") == 1
