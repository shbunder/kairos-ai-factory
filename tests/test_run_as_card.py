"""The machine's card says as whom its sessions run, in plain words. The owner reads the runner's word ("as
you", or "a session user of their own"). Anybody else reads words true for them ("the person whose machine it
is"), never "as you". A runner from before, or a word nobody knows, says that Kairos does not know. Each card
fits at 1440, 1000, 390 and 320 pixels, light and dark."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import test_asks_stay
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

# The whole app, with one viewer's overview and the theme the test picks. Only the answers are faked.
PAGE = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
localStorage.setItem('kairos.look', __LOOK__);
history.replaceState({}, '', '/');
const overview = __OVERVIEW__;
window.fetch = async (url) => {
  const body = String(url).includes('overview') ? overview : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

OWNER_SAYS = (
    'The sessions on this machine run as you. They can read your files, your keys and your sign-in,'
    ' and the files of other sessions.'
)
SESSION_USER_SAYS = (
    'The sessions on this machine run as one session user of their own, and all of them share it. They cannot'
    " read your files or the machine's key, but each session can reach the keys and the work of the others."
)
PERSON_SAYS = (
    'The sessions on this machine run as the person whose machine it is, so what a session can read is that'
    " person's."
)
OTHER_USER_SAYS = (
    'The sessions on this machine run as one session user of their own, and all of them share it. They cannot'
    " read the owner's files, but each session can reach the keys and the work of the others."
)
NOT_KNOWN = 'This runner does not say as whom its sessions run, so Kairos does not know.'
SENTENCES = [OWNER_SAYS, SESSION_USER_SAYS, PERSON_SAYS, OTHER_USER_SAYS, NOT_KNOWN]

NOW = 1797774000
SIZES = [(1440, 900), (1000, 900), (390, 844), (320, 640)]
THEMES = ['light', 'dark']


def _machine(name: str, run_as: str | None) -> dict[str, Any]:
    report: dict[str, Any] = {'runner': '0.9', 'system': 'Ubuntu 24.04', 'setup': {}}
    if run_as is not None:
        report['run_as'] = run_as
    return {
        'id': name.lower().replace(' ', '-'),
        'name': name,
        'kind': 'server',
        'on': True,
        'seen': NOW,
        'report': report,
    }


# What the hub sends the owner: its own words.
OWNER_VIEW = {
    'me': {'owner': True},
    'machines': [
        _machine('Owner box', 'owner'),
        _machine('Session box', 'session_user'),
        _machine('Old box', None),
        _machine('Odd box', 'root'),  # never sent by the hub; the page still says not known
    ],
}
# What the hub sends a member or a guest: the words true for them, and no "owner".
OTHER_VIEW = {
    'me': {'owner': False},
    'machines': [
        _machine('Owner box', 'person'),
        _machine('Session box', 'other_user'),
        _machine('Old box', None),
    ],
}
EXPECT = {
    'owner': {
        'Owner box': OWNER_SAYS,
        'Session box': SESSION_USER_SAYS,
        'Old box': NOT_KNOWN,
        'Odd box': NOT_KNOWN,
    },
    'member': {'Owner box': PERSON_SAYS, 'Session box': OTHER_USER_SAYS, 'Old box': NOT_KNOWN},
}
VIEWS = {'owner': OWNER_VIEW, 'member': OTHER_VIEW, 'guest': OTHER_VIEW}

CARDS = """(() => [...document.querySelectorAll('.machine')].map((c) => {
  const box = c.getBoundingClientRect();
  return {
    name: c.querySelector('h3').textContent,
    text: c.textContent,
    inside: [...c.querySelectorAll('p')].every((p) => {
      const r = p.getBoundingClientRect();
      return r.left >= box.left - 1 && r.right <= box.right + 1;
    }),
    inRow: (() => {
      const row = c.parentElement.getBoundingClientRect();
      return box.left >= row.left - 1 && box.right <= row.right + 1;
    })(),
  };
}))()"""


def _open(
    monkeypatch: pytest.MonkeyPatch, open_page: Callable[..., Browser], view: str, width: int, theme: str
) -> list[dict[str, Any]]:
    """The page as this viewer sees it, in this theme, with the cards it shows."""
    overview = {**VIEWS[view], 'projects': [], 'asks': [], 'sessions': [], 'on_its_way': []}
    look = {'theme': theme, 'right': False, 'notify': False}
    html = PAGE.replace('__LOOK__', json.dumps(json.dumps(look))).replace(
        '__OVERVIEW__', json.dumps(overview)
    )
    monkeypatch.setattr(test_asks_stay, 'HARNESS', html)
    page = open_page(width, 900, theme)
    page.wait('document.querySelector(".machine")')
    cards = page.js(CARDS)
    assert page.js('document.documentElement.scrollWidth <= window.innerWidth'), (view, width, theme)
    return cards


def _check(cards: list[dict[str, Any]], expect: dict[str, str], view: str) -> None:
    assert [c['name'] for c in cards] == list(expect), cards
    for card in cards:
        said = [one for one in SENTENCES if one in card['text']]
        assert said == [expect[card['name']]], (view, card)  # its one sentence, and no other
        assert card['inside'] and card['inRow'], (view, card)
        if view != 'owner':
            assert 'as you' not in card['text'], (view, card)  # never "you" for somebody who is not the owner


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_the_owner_reads_the_word_of_the_runner(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
) -> None:
    cards = _open(monkeypatch, browser, 'owner', width, theme)
    _check(cards, EXPECT['owner'], 'owner')


@needs_chromium
@pytest.mark.parametrize('view', ['member', 'guest'])
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_a_member_or_guest_never_reads_as_you(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    view: str,
    width: int,
    height: int,
    theme: str,
) -> None:
    cards = _open(monkeypatch, browser, view, width, theme)
    _check(cards, EXPECT['member'], view)
