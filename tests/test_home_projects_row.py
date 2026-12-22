"""The first page's row of each project: finished with its number only, the open work on one scale with the
others, a state with one ticket visible beside hundreds, and the change of the backlog in words and colour."""

import json
from collections.abc import Callable
from typing import Any

from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

STATES = [
    {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
    {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
    {'id': 'building', 'title': 'Building', 'column': 'active'},
    {'id': 'built', 'title': 'Built', 'column': 'active'},
    {'id': 'done', 'title': 'Done', 'column': 'closed'},
    {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
]


def _project(
    id: str, n: dict[str, int], since: float | None = None, change: int = 0, week: int = 0
) -> dict[str, Any]:
    """`n`: the tickets of each state by id. The shape is the hub's: its counts by column, and its glance."""
    count = {s['id']: n.get(s['id'], 0) for s in STATES}
    column = {s['id']: s['column'] for s in STATES}
    sums = {c: sum(v for k, v in count.items() if column[k] == c) for c in ('backlog', 'active', 'closed')}
    return {
        'id': id,
        'name': id.title(),
        'about': '',
        'settings': {'states': STATES},
        'counts': sums,
        'active': [],
        'week': {'sent': 0, 'alone': 0},
        'asks': 0,
        'busy': 0,
        'role': 'owner',
        'glance': {
            'done': count['done'],
            'dropped': count['dropped'],
            'finished_week': week,
            'backlog_change': change,
            'since': since,
            'states': [{**s, 'n': count[s['id']]} for s in STATES],
        },
    }


def _load(page: Browser, *projects: dict[str, Any]) -> None:
    page.js(f'window.load({json.dumps(_overview(list(projects)))})')


def _overview(projects: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        'me': {'owner': True},
        'projects': projects,
        'machines': [],
        'sessions': [],
        'asks': [],
        'on_its_way': [],
        'plans': [],
    }


def _bar(page: Browser, id: str) -> dict[str, Any]:
    """The bar of one project, by its name: its width, and the width of each part."""
    return page.js(
        f"""(() => {{
          const name = {json.dumps(id.title())};
          const rows = [...document.querySelectorAll('.proj')];
          const row = rows.find((a) => a.querySelector('h3').textContent === name);
          const bar = row.querySelector('.split-bar');
          return {{
            track: bar.getBoundingClientRect().width,
            parts: [...bar.children].map((i) => i.getBoundingClientRect().width),
            text: row.textContent,
          }};
        }})()"""
    )


@needs_chromium
def test_finished_is_a_count_without_the_dropped_tickets(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    _load(page, _project('kai', {'done': 193, 'dropped': 89, 'building': 3}))
    page.wait('document.querySelector(".proj")')
    said = page.js(
        """(() => {
          const f = document.querySelector('.proj span.row[title]');
          const shown = [...f.childNodes].filter((n) => !(n.classList && n.classList.contains('only-sr')));
          return shown.map((n) => n.textContent).join('');
        })()"""
    )
    assert said == '193 finished', said
    assert (
        page.js('document.querySelector(".proj .only-sr").textContent') == ', 89 dropped'
    )  # for a screen reader
    assert (
        page.js('document.querySelector(".proj span.row[title]").title') == '89 dropped'
    )  # for who points at it


@needs_chromium
def test_closing_more_tickets_does_not_shrink_the_open_part(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    _load(
        page,
        _project('alpha', {'building': 2, 'ready': 2}),
        _project('beta', {'building': 2, 'ready': 2, 'done': 500}),
    )
    page.wait('document.querySelectorAll(".split-bar").length === 2')
    alpha, beta = _bar(page, 'alpha'), _bar(page, 'beta')
    assert abs(alpha['track'] - beta['track']) < 1, (alpha, beta)
    assert alpha['parts'] == beta['parts'], (alpha, beta)


@needs_chromium
def test_two_projects_with_the_same_mix_are_in_proportion_to_their_open_work(
    browser: Callable[..., Browser],  # noqa: F811
) -> None:
    page = browser(1440, 900)
    _load(
        page,
        _project('kai', {'building': 3, 'ready': 3, 'idea': 6}),
        _project('marcel', {'building': 12, 'ready': 12, 'idea': 24}),
    )
    page.wait('document.querySelectorAll(".split-bar").length === 2')
    small, big = _bar(page, 'kai'), _bar(page, 'marcel')
    assert (
        abs(
            big['track']
            - page.js('document.querySelector(".split-bar").parentElement.getBoundingClientRect().width')
        )
        < 1
    )
    assert abs(small['track'] / big['track'] - 1 / 4) < 0.02, (
        small,
        big,
    )  # 12 open against 48: a quarter of the width


@needs_chromium
def test_a_state_with_one_ticket_stays_visible_beside_hundreds(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    _load(page, _project('big', {'building': 1, 'ready': 400}))
    page.wait('document.querySelector(".split-bar")')
    bar = _bar(page, 'big')
    assert bar['parts'][0] >= 6, bar  # the one building ticket: at least six pixels
    assert bar['parts'][1] > bar['parts'][0], bar


@needs_chromium
def test_the_backlog_change_says_its_sign_and_its_days(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    _load(
        page,
        _project('grow', {'idea': 5}, change=2),
        _project('shrink', {'idea': 5}, change=-3, since=1797600000.0),
    )
    page.wait('document.querySelectorAll(".split-bar").length === 2')
    colour = page.js(
        '[...document.querySelectorAll(".proj")]'
        '.map((a) => [...a.querySelectorAll(".row.dim")].pop().lastElementChild.className)'
    )
    assert colour == ['c-bronze', 'dim'], colour  # growing is bronze, shrinking is dim
    text = page.js('[...document.querySelectorAll(".proj")].map((a) => a.textContent).join("\\n")')
    assert '+2 in the last 7 days' in text, text  # the sign says it too
    assert '−3 since' in text, text  # a project younger than the week says from when
