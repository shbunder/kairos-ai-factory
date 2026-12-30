"""The Claude plan shows once for each account, with the machines that use it named beside it. The machine
cards say nothing of the plan. In the settings. Each card fits at 1440, 1000, 390
and 320 pixels, light and dark. The overview is made as the hub makes it: the plans come from `plans_of`."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import test_asks_stay
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)
from test_run_as_card import PAGE

from kairos.floor import machines as floor_machines

NOW = 1797774000
SIZES = [(1440, 900), (1000, 900), (390, 844), (320, 640)]
THEMES = ['light', 'dark']
MARK = 'a' * 64
OTHER = 'b' * 64


def _machine(
    name: str, mark: str, percent: float | None, *, on: bool = True, read: int = NOW
) -> dict[str, Any]:
    report: dict[str, Any] = {'runner': '0.9', 'system': 'Ubuntu 24.04', 'run_as': 'owner'}
    if mark:
        report['account'] = mark
    if percent is not None:
        report['plan'] = [
            {'title': 'Current week (all models)', 'percent': percent, 'reset_at': NOW + DAY, 'seen': read}
        ]
    return {
        'id': name.lower().replace(' ', '-'),
        'name': name,
        'kind': 'server',
        'on': on,
        'seen': NOW if on else NOW - 3 * DAY,
        'report': report,
    }


DAY = 86400


def _overview(machines: list[dict[str, Any]], *, owner: bool = True) -> dict[str, Any]:
    """What the hub sends: each machine with the others on its account, and the plans of `plans_of`."""
    marks: dict[str, list[str]] = {}
    for one in machines:
        if mark := one['report'].get('account'):
            marks.setdefault(mark, []).append(one['id'])
    for one in machines:
        mark = one['report'].get('account', '')
        one['together'] = sorted(marks[mark]) if mark else []
        if not owner:
            one['report'].pop('account', None)
    plans = floor_machines.plans_of(machines)
    return {
        'me': {'owner': owner},
        'machines': machines,
        'plans': plans,
        'version': '0.9',
        'projects': [],
        'asks': [],
        'sessions': [],
        'on_its_way': [],
    }


SHARED = _overview(
    [
        _machine('Laptop', MARK, 40),
        _machine('Server', MARK, 40),  # the same account, the same numbers: one plan, both named
        _machine('Old box', '', 20),  # no mark: stands by itself
    ]
)
TWO_ACCOUNTS = _overview(
    [
        _machine('Laptop', MARK, 40),
        _machine('Server', OTHER, 40),  # another account with equal numbers: its own plan
    ]
)
ALL_OFF = _overview(
    [
        _machine('Laptop', MARK, 30, on=False, read=NOW - 2 * DAY),
        _machine('Server', MARK, 60, on=False, read=NOW - DAY),  # the newest of those that are off
    ]
)
NEWEST_ON = _overview(
    [
        _machine('Laptop', MARK, 80, read=NOW - 600),  # the higher number, but read earlier
        _machine('Server', MARK, 30, read=NOW),  # the newest reading of a machine that is on
    ]
)
OLD_OFF_BEHIND = _overview(
    [
        _machine('Laptop', MARK, 30, read=NOW - 600),
        _machine('Server', MARK, 80, on=False, read=NOW),  # off: does not bring its numbers forward
    ]
)

CARDS = """(() => [...document.querySelectorAll('.machine, .set.plan')].map((c) => {
  const box = c.getBoundingClientRect();
  return {
    plan: c.classList.contains('plan'),
    name: c.querySelector('.set-name > span').textContent,
    text: c.textContent,
    meters: c.querySelectorAll('.meter').length,
    inside: [...c.querySelectorAll('p, .meter')].every((p) => {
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
    monkeypatch: pytest.MonkeyPatch,
    open_page: Callable[..., Browser],
    overview: dict[str, Any],
    width: int,
    theme: str,
    path: str,
) -> list[dict[str, Any]]:
    look = {'theme': theme, 'right': False, 'notify': False}
    html = (
        PAGE.replace('__LOOK__', json.dumps(json.dumps(look)))
        .replace('__OVERVIEW__', json.dumps(overview))
        .replace("history.replaceState({}, '', '/')", f"history.replaceState({{}}, '', '{path}')")
    )
    monkeypatch.setattr(test_asks_stay, 'HARNESS', html)
    page = open_page(width, 900, theme)
    page.wait('document.querySelector(".machine")')
    page.js("document.querySelectorAll('.set-line').forEach((row) => row.click())")  # what a row holds
    page.js('new Promise((done) => setTimeout(done, 60))')
    cards = page.js(CARDS)
    assert page.js('document.documentElement.scrollWidth <= window.innerWidth'), (width, theme, path)
    return cards


def _machines_only(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in cards if not c['plan']]


def _plans_only(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in cards if c['plan']]


def _fits(cards: list[dict[str, Any]]) -> None:
    for card in cards:
        assert card['inside'] and card['inRow'], card


PATHS = ['/settings']


@needs_chromium
@pytest.mark.parametrize('path', PATHS)
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_two_machines_on_one_account_show_one_plan_that_names_both(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
    path: str,
) -> None:
    cards = _open(monkeypatch, browser, SHARED, width, theme, path)
    plans = _plans_only(cards)
    assert len(plans) == 2, cards
    assert 'Laptop' in plans[0]['text'] and 'Server' in plans[0]['text'], plans[0]
    assert 'Old box' in plans[1]['text'] and 'Laptop' not in plans[1]['text'], plans[1]
    _fits(plans)


@needs_chromium
@pytest.mark.parametrize('path', PATHS)
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_the_machine_cards_hold_no_meter_and_say_nothing_of_the_plan(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
    path: str,
) -> None:
    cards = _open(monkeypatch, browser, SHARED, width, theme, path)
    machines = _machines_only(cards)
    assert [c['name'] for c in machines] == ['Laptop', 'Server', 'Old box'], cards
    for card in machines:
        assert card['meters'] == 0, card
        assert '%' not in card['text'], card
    _fits(machines)


@needs_chromium
@pytest.mark.parametrize('path', PATHS)
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_two_accounts_with_equal_percentages_show_two_plans(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
    path: str,
) -> None:
    cards = _open(monkeypatch, browser, TWO_ACCOUNTS, width, theme, path)
    plans = _plans_only(cards)
    assert [('Laptop' in c['text'], 'Server' in c['text']) for c in plans] == [(True, False), (False, True)]
    _fits(plans)


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_the_newest_reading_of_a_machine_on_is_the_one_shown(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
) -> None:
    cards = _open(monkeypatch, browser, NEWEST_ON, width, theme, '/settings')
    (plan,) = _plans_only(cards)
    assert '30%' in plan['text'] and '80%' not in plan['text'], plan


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_an_off_machine_does_not_bring_numbers_forward(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
) -> None:
    cards = _open(monkeypatch, browser, OLD_OFF_BEHIND, width, theme, '/settings')
    (plan,) = _plans_only(cards)
    assert '30%' in plan['text'] and '80%' not in plan['text'], plan


@needs_chromium
@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('width,height', SIZES)
def test_when_all_are_off_the_plan_says_from_when_its_numbers_are(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
    height: int,
    theme: str,
) -> None:
    cards = _open(monkeypatch, browser, ALL_OFF, width, theme, '/settings')
    (plan,) = _plans_only(cards)
    assert '60%' in plan['text'] and 'from' in plan['text'].lower(), plan


@needs_chromium
def test_the_settings_say_how_many_work_outside_the_machines(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
) -> None:
    one = {'id': 's', 'project': None, 'state': 'working', 'ours': 0, 'machine': ''}
    away = {**one, 'place': "Claude's cloud, through Server"}
    given = SHARED | {'sessions': [away, {**one, 'place': ''}], 'outside_places': 4}
    pages: list[Browser] = []

    def keep(*size: Any) -> Browser:
        pages.append(browser(*size))
        return pages[-1]

    _open(monkeypatch, keep, given, 1440, 'light', '/settings')
    assert "1 session is in Claude's cloud, of 4 at once." in pages[0].js('document.body.innerText')
