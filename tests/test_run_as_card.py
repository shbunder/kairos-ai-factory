"""The machine's card says as whom its sessions run, in plain words: as the owner, as a session user, or that
Kairos does not know, for a runner that says nothing or a word it does not know. It fits wide and at a phone's
width, light and dark."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

OWNER_SAYS = (
    'The sessions on this machine run as you. They can read your files, your keys and your sign-in,'
    ' and the files of other sessions.'
)
SESSION_USER_SAYS = (
    'The sessions on this machine run as a session user of their own. They cannot read your files or the'
    " machine's key, but they can reach each other's work and keys."
)
NOT_KNOWN = 'This runner does not say as whom its sessions run, so Kairos does not know.'

NOW = 1797774000
REPORT = {'runner': '0.9', 'system': 'Ubuntu 24.04', 'setup': {}}
CASES = {
    'owner': ({'run_as': 'owner'}, OWNER_SAYS),
    'session user': ({'run_as': 'session_user'}, SESSION_USER_SAYS),
    'older runner': ({}, NOT_KNOWN),
    'unknown word': ({'run_as': 'root'}, NOT_KNOWN),
}
SIZES = [(1440, 900), (390, 844), (320, 640)]


def _overview(report: dict[str, Any]) -> dict[str, Any]:
    machine = {
        'id': 'box',
        'name': 'Box',
        'kind': 'server',
        'on': True,
        'seen': NOW,
        'report': {**REPORT, **report},
    }
    return {
        'me': {'owner': True},
        'projects': [],
        'machines': [machine],
        'sessions': [],
        'asks': [],
        'on_its_way': [],
    }


def _card(page: Browser, report: dict[str, Any]) -> None:
    page.js(f'window.load({json.dumps(_overview(report))})')
    page.wait('document.querySelector(".machine")')


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('case', list(CASES))
def test_the_card_says_as_whom_its_sessions_run(
    browser: Callable[..., Browser],  # noqa: F811
    case: str,
    width: int,
    height: int,
) -> None:
    report, sentence = CASES[case]
    page = browser(width, height)
    _card(page, report)
    text = page.js('document.querySelector(".machine").textContent')
    assert sentence in text, (case, text)
    other = OWNER_SAYS if sentence != OWNER_SAYS else SESSION_USER_SAYS
    assert other not in text, (case, text)


@needs_chromium
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('case', list(CASES))
def test_the_sentence_fits_at_a_phone_width_in_both_themes(
    browser: Callable[..., Browser],  # noqa: F811
    case: str,
    theme: str,
) -> None:
    report, _ = CASES[case]
    page = browser(320, 640, theme)
    _card(page, report)
    fits = page.js(
        """(() => {
          const card = document.querySelector('.machine');
          const box = card.getBoundingClientRect();
          const lines = [...card.querySelectorAll('p')].map((p) => p.getBoundingClientRect());
          return {
            page: document.documentElement.scrollWidth <= window.innerWidth,
            inside: lines.every((r) => r.left >= box.left - 1 && r.right <= box.right + 1),
          };
        })()"""
    )
    assert fits == {'page': True, 'inside': True}, (case, theme, fits)
