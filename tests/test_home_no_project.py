"""The home page shows a session that belongs to no project, with no error and no link to nowhere."""

import json
from collections.abc import Callable
from typing import Any

from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)


def _session(**more: Any) -> dict[str, Any]:
    one: dict[str, Any] = {
        'id': 'sess-1',
        'project': None,
        'ticket': '',
        'doing': '',
        'machine': 'm1',
        'role': 'builder',
        'who': {'kind': 'agent', 'id': 'builder', 'name': 'Builder'},
        'name': 'a folder of no project',
        'about': '',
        'state': 'working',
        'ours': False,
        'address': '',
        'seen_as': '',
        'started': 1797774000,
        'updated': 1797774000,
        'waiting': '',
        'lead_of': None,
        'people': [],
    }
    one.update(more)
    return one


def _overview(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        'me': {'owner': True},
        'projects': [
            {
                'id': 'thing',
                'name': 'Thing',
                'about': 'Does things.',
                'counts': {'backlog': 0, 'active': 0, 'closed': 0},
                'week': {'sent': 0, 'alone': 0},
                'asks': 0,
                'busy': 0,
                'role': 'owner',
            }
        ],
        'machines': [
            {'id': 'm1', 'name': 'Laptop', 'kind': 'laptop', 'on': True, 'seen': 1797774000, 'report': {}}
        ],
        'sessions': sessions,
        'asks': [],
        'on_its_way': [],
        'plans': [],
    }


@needs_chromium
def test_a_session_of_no_project_shows_on_the_home_page(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    page.js(f'window.load({json.dumps(_overview([_session()]))})')
    page.wait('document.querySelector(".outside .work")')
    assert page.js('document.querySelector(".outside .work .cut").textContent') == 'a folder of no project'
    assert 'At work in no project' in page.js('document.querySelector(".outside").textContent')
    assert page.js('document.querySelectorAll("a.work").length') == 0


@needs_chromium
def test_a_session_of_no_project_that_has_an_address_still_shows(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    page.js(f'window.load({json.dumps(_overview([_session(address="https://claude.ai/code/x")]))})')
    page.wait('document.querySelector(".outside .work")')
    assert page.js('document.querySelectorAll(".outside .work").length') == 1
