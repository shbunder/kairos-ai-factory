"""The pillar on the home page divides the compute: a part for each project, with a joint between two parts to
drag or to move with the keys. A project at 0 is paused, and there is always a way back. Each size and theme
fits, and the page is saved as a picture when KAIROS_SHOTS names a folder."""

import base64
import json
import os
from collections.abc import Callable
from itertools import pairwise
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

PILLAR = """(() => {
  const box = (el) => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; };
  const drums = document.querySelector('.drums');
  return {
    parts: [...document.querySelectorAll('.drum')].map((one) => [one.title.split(':')[0], one.textContent, box(one)]),
    joints: [...document.querySelectorAll('.joint')].map(box),
    names: [...document.querySelectorAll('.names span')].map((one) => [one.textContent, box(one)]),
    drums: drums && box(drums),
    fits: document.documentElement.scrollWidth <= window.innerWidth
      && [...document.querySelectorAll('.scroll')].every((p) => p.scrollWidth <= p.clientWidth),
  };
})()"""  # noqa: E501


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
    page.js('new Promise((done) => setTimeout(done, 60))')
    return {name: text for name, text, _ in page.js(PILLAR)['parts']}


def _sent(page: Browser) -> list[dict[str, int]]:
    """Every division the page sent, after the moment it waits for more presses."""
    page.wait('window.sent.length > 0')
    sent = page.js('window.sent')
    assert all(method == 'PUT' and url.endswith('/api/shares') for url, method, _ in sent), sent
    out = [json.loads(body)['shares'] for _, _, body in sent]
    assert all(sum(one.values()) == 100 for one in out), out
    return out


def _drag(page: Browser, joint: int, percent: float) -> None:
    """The joint is dragged with the mouse to this percent of the pillar, from its top or its left end."""
    pillar = page.js(PILLAR)
    at, drums = pillar['joints'][joint], pillar['drums']
    x, y = at['x'] + at['w'] / 2, at['y'] + at['h'] / 2
    flat = drums['w'] > drums['h']
    inner = drums['w'] - 16  # lying flat it has an end of 8 pixels at each side
    to = (drums['x'] + 8 + inner * percent / 100, y) if flat else (x, drums['y'] + drums['h'] * percent / 100)
    page.send('Input.dispatchMouseEvent', type='mousePressed', x=x, y=y, button='left', clickCount=1)
    for go in (((x + to[0]) / 2, (y + to[1]) / 2), to):
        page.send('Input.dispatchMouseEvent', type='mouseMoved', x=go[0], y=go[1], button='left', buttons=1)
    page.send('Input.dispatchMouseEvent', type='mouseReleased', x=to[0], y=to[1], button='left', clickCount=1)


def _press(page: Browser, label: str) -> None:
    page.js(f"document.querySelector('[aria-label={json.dumps(label)}]').click()")


def _open_row(page: Browser, name: str) -> None:
    page.js(f"document.querySelector('.proj[aria-label={name}] .who-is').click()")
    page.wait("document.querySelector('.rest')")


Opens = Callable[..., Browser]


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('count', COUNTS)
def test_the_pillar_divides_the_compute_and_fits(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
    count: int,
    width: int,
    height: int,
    theme: str,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, count), width, theme)
    pillar = page.js(PILLAR)
    assert pillar['fits'], pillar
    _save(page, f'pillar-{count}-{width}-{theme}')
    if count == 1:  # one project has all of it: nothing to divide, so nothing to see
        assert pillar['parts'] == [] and pillar['drums'] is None
        return
    flat = width < 760
    side = 'w' if flat else 'h'
    assert len(pillar['parts']) == count and len(pillar['joints']) == count - 1
    assert abs(sum(box[side] for _, _, box in pillar['parts']) - pillar['drums'][side]) < (18 if flat else 2)
    assert all(joint[side] >= (44 if flat else 28) for joint in pillar['joints']), pillar
    assert sum(int(text.rstrip('%')) for _, text, _ in pillar['parts']) == 100, pillar
    assert len(pillar['names']) == (0 if flat else count)


@needs_chromium
@pytest.mark.parametrize('width', [1440, 390])
def test_dragging_a_joint_changes_only_the_two_beside_it(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
    width: int,
) -> None:
    page = _open(monkeypatch, browser, _given(_overview(hub, 3), thing=40, alpha=40, beta=20), width, 'light')
    page.js("document.querySelector('.drums').scrollIntoView({ block: 'center' })")
    _drag(page, 0, 61)  # between Thing and Alpha: it stops at each 5%
    assert _sent(page) == [{'thing': 60, 'alpha': 20, 'beta': 20}]
    assert _shares(page) == {'Thing': '60%', 'Alpha': '20%', 'Beta': '20%'}


@needs_chromium
def test_dragging_to_the_end_leaves_a_part_that_can_be_dragged_back(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, 2), 1440, 'light')
    _drag(page, 0, 100)
    assert _shares(page) == {'Thing': '95%', 'Alpha': '5%'}
    _drag(page, 0, 50)
    assert _shares(page) == {'Thing': '50%', 'Alpha': '50%'}


@needs_chromium
def test_a_project_is_paused_in_its_row_and_comes_back_from_0(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _given(_overview(hub, 3), thing=40, alpha=40, beta=20), 1440, 'dark')
    _open_row(page, 'Alpha')
    _press(page, 'Pause Alpha')
    assert _shares(page) == {'Thing': '67%', 'Beta': '33%'}
    assert _sent(page)[-1] == {'thing': 67, 'alpha': 0, 'beta': 33}
    # Paused, it is the last row, one quiet line, and Resume shows when that opens.
    assert page.js("[...document.querySelectorAll('.proj')].pop().className").startswith('proj paused')
    if page.js("document.querySelector('.paused .rest')") is None:
        _open_row(page, 'Alpha')
    _press(page, 'Resume Alpha')
    page.wait('window.sent.length === 2')
    assert _sent(page)[-1] == {'thing': 45, 'alpha': 33, 'beta': 22}


@needs_chromium
def test_presses_on_more_are_sent_as_one_and_the_others_give_way_in_proportion(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _given(_overview(hub, 3), thing=20, alpha=60, beta=20), 1440, 'light')
    for _ in range(4):
        _press(page, 'More for Thing')
    assert _shares(page) == {'Thing': '40%', 'Alpha': '45%', 'Beta': '15%'}
    assert _sent(page) == [{'thing': 40, 'alpha': 45, 'beta': 15}]


@needs_chromium
@pytest.mark.parametrize(
    'width,more,less', [(1440, 'ArrowDown', 'ArrowUp'), (390, 'ArrowRight', 'ArrowLeft')]
)
def test_the_arrow_keys_move_a_joint_the_way_they_point(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
    width: int,
    more: str,
    less: str,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, 2), width, 'light')
    page.js("document.querySelector('.joint').focus()")
    before = page.js(PILLAR)['joints'][0]
    for key, modifiers in ((more, 0), (more, 0), (more, 8), (less, 0)):  # 8: with Shift it goes by 1
        page.send('Input.dispatchKeyEvent', type='keyDown', key=key, modifiers=modifiers)
        page.js('new Promise((done) => setTimeout(done, 30))')
    after = page.js(PILLAR)['joints'][0]
    assert after['y'] > before['y'] if width > 900 else after['x'] > before['x']
    assert _sent(page)[-1] == {'thing': 56, 'alpha': 44}
    assert page.js("document.activeElement.getAttribute('aria-valuetext')") == 'Thing 56%, Alpha 44%'


@needs_chromium
def test_pointing_at_a_row_dims_the_other_parts(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    page = _open(monkeypatch, browser, _overview(hub, 3), 1440, 'light')
    dimmed = "[...document.querySelectorAll('.drum.dimmed')].map((one) => one.title.split(':')[0])"
    assert page.js(dimmed) == []
    x, y = page.js(
        "(() => { const r = document.querySelector('.proj[aria-label=Alpha]').getBoundingClientRect();"
        ' return [r.left + 20, r.top + 20]; })()'
    )
    page.send('Input.dispatchMouseEvent', type='mouseMoved', x=x, y=y)
    page.wait(f'{dimmed}.length === 2')
    assert page.js(dimmed) == ['Thing', 'Beta']
    page.send('Input.dispatchMouseEvent', type='mouseMoved', x=5, y=5)
    page.wait(f'{dimmed}.length === 0')


@needs_chromium
def test_names_beside_small_parts_do_not_lie_over_each_other(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    given = _given(_overview(hub, 6), thing=1, alpha=1, beta=1, gamma=1, delta=1, epsilon=95)
    page = _open(monkeypatch, browser, given, 1440, 'light')
    pillar = page.js(PILLAR)
    tops = [box['y'] for _, box in pillar['names']]
    assert len(tops) == 6 and all(b - a >= 19.9 for a, b in pairwise(tops)), tops
    assert tops[0] >= pillar['drums']['y'] - 1


@needs_chromium
def test_under_it_stands_how_much_of_the_plan_is_used(
    monkeypatch: pytest.MonkeyPatch,
    browser: Opens,  # noqa: F811
    hub: Hub,
) -> None:
    plan = [{'title': 'Current week', 'percent': 11, 'resets': ''}, {'title': 'Session', 'percent': 7}]
    box = {'id': 'box', 'name': 'Box', 'on': True, 'seen': 1, 'report': {'plan': plan}}
    given = _overview(hub, 2) | {'machines': [box]}
    page = _open(monkeypatch, browser, given, 1440, 'light')
    assert page.js("document.querySelector('.plan-used').textContent") == 'Plan 11% used'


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
        "Object.fromEntries([...document.querySelectorAll('.who-is')].map((h) =>"
        " [h.querySelector('.name').textContent, h.querySelector('i').className]))"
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
    _open_row(page, overview['shares'][0]['name'])
    assert page.js("[...document.querySelectorAll('.why-less')].map((x) => x.textContent)") == [
        'Its other work waits for the Mac.'
    ]
