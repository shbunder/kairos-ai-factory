"""The first page of an empty factory shows three steps, in order.
Each opens when the one before it is done, and ticks by what the hub sees (a machine that joined,
a project, a ticket), not by a press. When all three are done they are gone for good.
A factory with projects never shows them, nor does somebody who is not the owner."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)


def _machine(**more: Any) -> dict[str, Any]:
    one: dict[str, Any] = {
        'id': 'm1',
        'name': 'home-server',
        'kind': 'server',
        'on': True,
        'seen': 1797774000,
    }
    one.update(more)
    one['report'] = {}
    return one


def _project(tickets: int = 0) -> dict[str, Any]:
    return {
        'id': 'thing',
        'name': 'Thing',
        'about': 'Does things.',
        'counts': {'backlog': tickets, 'active': 0, 'closed': 0},
        'active': [],
        'settings': {'states': []},
        'week': {'sent': 0, 'alone': 0},
        'asks': 0,
        'busy': 0,
        'role': 'owner',
    }


def _overview(
    machines: list[dict[str, Any]] | None = None,
    projects: list[dict[str, Any]] | None = None,
    owner: bool = True,
) -> dict[str, Any]:
    return {
        'me': {'owner': owner, 'name': 'Pat'},
        'projects': projects or [],
        'machines': machines or [],
        'sessions': [],
        'asks': [],
        'on_its_way': [],
        'plans': [],
    }


def _show(page: Browser, overview: dict[str, Any]) -> None:
    page.js(f'window.load({json.dumps(overview)})')
    page.wait('document.querySelector(".page h1")')


def _steps(page: Browser) -> list[str]:
    return page.js('[...document.querySelectorAll("ol.first > li")].map((li) => li.className)')


def _shown(page: Browser) -> list[str]:
    return page.js(
        '[...document.querySelectorAll(".page button, .page a.btn")].map((b) => b.textContent.trim())'
    )


@needs_chromium
def test_an_empty_factory_opens_the_first_step_and_only_that(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    _show(page, _overview())
    assert page.js('document.querySelector(".page h1").textContent') == 'Three first steps'
    assert _steps(page) == ['step open', 'step later', 'step later']
    assert 'Connect a computer' in _shown(page)
    assert 'Open the board' not in _shown(page)
    assert 'Nothing waits for you' not in page.js('document.body.innerText')


@needs_chromium
def test_each_step_opens_when_the_one_before_it_is_done(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    _show(page, _overview())
    _show(page, _overview(machines=[_machine()]))  # a machine joins: the first step ticks by itself
    assert _steps(page) == ['step done', 'step open', 'step later']
    assert 'Add an empty one by hand' in _shown(page)
    _show(page, _overview(machines=[_machine()], projects=[_project()]))  # a project is there
    assert _steps(page) == ['step done', 'step done', 'step open']
    assert 'Open the board' in _shown(page)


@needs_chromium
def test_the_steps_are_gone_once_a_ticket_was_started_and_stay_gone(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    _show(page, _overview(machines=[_machine()], projects=[_project(tickets=1)]))
    page.wait('document.querySelector(".page h1")')
    assert page.js('document.querySelector(".first")') is None
    assert page.js('document.querySelector(".page h1").textContent') == 'Nothing waits for you'
    # The steps do not come back when the factory is seen again without its machine.
    _show(page, _overview())
    assert page.js('document.querySelector(".first")') is None


@needs_chromium
def test_a_project_that_comes_first_does_not_end_the_steps(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    _show(page, _overview())
    _show(page, _overview(projects=[_project()]))  # a project is there before any machine has joined
    assert _steps(page) == ['step open', 'step done', 'step later']
    assert 'Add an empty one by hand' not in _shown(page)


@needs_chromium
def test_a_factory_with_projects_never_shows_the_steps(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    _show(page, _overview(projects=[_project()]))
    assert page.js('document.querySelector(".first")') is None
    assert 'Thing' in page.js('document.body.innerText')


@needs_chromium
def test_somebody_who_is_not_the_owner_sees_no_steps(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    _show(page, _overview(owner=False))
    assert page.js('document.querySelector(".first")') is None


@needs_chromium
def test_connect_a_computer_opens_the_window_with_both_choices_on(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    _show(page, _overview())
    page.js('[...document.querySelectorAll("ol.first .body button")][0].click()')
    page.wait('document.querySelector(".dialog")')
    assert page.js('document.querySelector(".dialog h2").textContent') == 'Connect a computer'
    switches = page.js(
        '[...document.querySelectorAll(".dialog [role=switch]")].map((s) => s.getAttribute("aria-checked"))'
    )
    assert switches == ['true', 'true']


@needs_chromium
def test_add_an_empty_project_by_hand_from_the_second_step(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    _show(page, _overview(machines=[_machine()]))
    page.js(
        '[...document.querySelectorAll("ol.first .body button")]'
        '.find((b) => b.textContent.includes("by hand")).click()'
    )
    page.wait('document.querySelector(".dialog")')
    assert page.js('document.querySelector(".dialog input[placeholder]") !== null')


@pytest.mark.parametrize('theme', ['dark', 'light'])
@pytest.mark.parametrize('width', [390, 1440])
@needs_chromium
def test_the_steps_fit_the_screen(browser: Callable[..., Browser], width: int, theme: str) -> None:  # noqa: F811
    page = browser(width, 900, theme)
    _show(page, _overview(machines=[_machine()]))
    page.wait('document.querySelector("ol.first")')
    fits = page.js('document.querySelector("ol.first").getBoundingClientRect().right <= innerWidth')
    assert fits, f'the steps run past the {width} pixels of the screen'
