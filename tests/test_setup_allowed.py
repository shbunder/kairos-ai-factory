"""The settings of a project say what each machine does about it. A machine whose runner.toml allows the
repository, and that has not fetched it yet, says so; only one that does not allow it is told to add it."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import test_asks_stay
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

# The whole app with the hub's answers faked: the project settings of one project, with the machines given.
PAGE = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', '/p/thing/settings');
const project = {
  id: 'thing', name: 'Thing', about: 'Does things.', role: 'owner', team: [], reserve_gap: '',
  repo: 'https://github.com/someone/thing.git', repo_line: 'github.com/someone/thing',
  branch: 'main', machine: '',
  counts: { backlog: 0, active: 0, closed: 0 }, week: { sent: 0, alone: 0 }, asks: 0, busy: 0,
  settings: {
    states: [{ id: 'backlog', title: 'Backlog', column: 'backlog' }], at_most: {}, workers: {},
    coordinator: false, permission_mode: 'auto', builder_starts_per_ticket: 1, sessions_per_day: 1,
    reserve: 0,
  },
};
const overview = {
  me: { owner: true }, projects: [project], machines: __MACHINES__, sessions: [], asks: [], on_its_way: [],
  plans: [],
};
window.fetch = async (url) => {
  const body = String(url).includes('overview') ? overview : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

NOW = 1797774000


def _machine(name: str, report: dict[str, Any]) -> dict[str, Any]:
    return {'id': name.lower(), 'name': name, 'kind': 'laptop', 'on': True, 'seen': NOW, 'report': report}


# A runner that says what it allows, and the hub's word on it: this one allows the project.
ALLOWS = _machine(
    'Laptop', {'runner': '0.9', 'repos': ['github.com/someone/*'], 'setup': {}, 'allows': ['thing']}
)
# A runner that says what it allows, which is not this repository.
NOT_ALLOWED = _machine('Desk', {'runner': '0.9', 'repos': ['github.com/other/*'], 'setup': {}, 'allows': []})
# A runner that does not say what it allows: an older one, which the page can only tell by its report.
OLDER = _machine('Old', {'runner': '0.8', 'setup': {}})


def _page(machines: list[dict[str, Any]]) -> str:
    return PAGE.replace('__MACHINES__', json.dumps(machines))


@pytest.fixture
def settings_page(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[dict[str, Any]]], None]:
    def use(machines: list[dict[str, Any]]) -> None:
        monkeypatch.setattr(test_asks_stay, 'HARNESS', _page(machines))

    return use


def _text_of(page: Browser, name: str) -> str:
    """The line the settings page gives one machine, from its name down to the next machine."""
    page.wait(f'document.body.innerText.includes("{name}")')
    return str(page.js('document.body.innerText'))


@needs_chromium
def test_a_machine_that_allows_the_project_says_so_until_it_fetches_it(
    browser: Callable[..., Browser],  # noqa: F811
    settings_page: Callable[[list[dict[str, Any]]], None],
) -> None:
    settings_page([ALLOWS])
    page = browser(1440, 900)
    text = _text_of(page, 'Laptop')
    assert 'Allowed, not fetched yet' in text, text
    assert 'Not worked on here' not in text, text


LINE = """(() => {
  const words = 'Allowed, not fetched';
  const span = [...document.querySelectorAll('span')].find((s) => s.textContent.startsWith(words));
  if (!span) return null;
  const row = span.parentElement;
  const icon = row.querySelector('svg').getAttribute('class');
  const has = (cls) => row.querySelector(cls) !== null;
  return { text: row.textContent, icon, bronze: has('.c-bronze'), trouble: has('.c-trouble') };
})()"""


@needs_chromium
def test_the_allowed_line_is_neutral_and_waits_for_nobody(
    browser: Callable[..., Browser],  # noqa: F811
    settings_page: Callable[[list[dict[str, Any]]], None],
) -> None:
    # Bronze is for what waits for the owner, and a clock is not a warning: nothing waits for the owner here.
    settings_page([ALLOWS])
    page = browser(1440, 900)
    _text_of(page, 'Laptop')
    page.wait('!!(' + LINE + ')')
    got = page.js(LINE)
    assert got['text'].startswith('Allowed, not fetched yet'), got
    assert not got['bronze'] and not got['trouble'], got
    assert got['icon'] == 'dim', got


@needs_chromium
def test_a_machine_that_does_not_allow_the_project_is_told_to_add_it(
    browser: Callable[..., Browser],  # noqa: F811
    settings_page: Callable[[list[dict[str, Any]]], None],
) -> None:
    settings_page([NOT_ALLOWED])
    page = browser(390, 844)
    text = _text_of(page, 'Desk')
    assert 'Not worked on here' in text and 'runner.toml' in text, text
    assert 'add github.com/someone/thing to repos' in text, text  # the short form, not the whole address
    assert 'Allowed, not fetched yet' not in text, text


@needs_chromium
def test_an_address_no_line_can_allow_is_said_in_words_not_as_a_line(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The hub gives no line for this address, so the page says so instead of showing one that does nothing.
    page_without_line = _page([NOT_ALLOWED]).replace("repo_line: 'github.com/someone/thing'", "repo_line: ''")
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page_without_line)
    page = browser(1440, 900)
    text = _text_of(page, 'Desk')
    assert 'no line of repos can allow it' in text and 'runner.toml' not in text, text


@needs_chromium
def test_an_older_machine_keeps_the_text_it_has(
    browser: Callable[..., Browser],  # noqa: F811
    settings_page: Callable[[list[dict[str, Any]]], None],
) -> None:
    settings_page([OLDER])
    page = browser(390, 844)
    text = _text_of(page, 'Old')
    assert 'Not worked on here' in text and 'runner.toml' in text, text
    assert 'Allowed, not fetched yet' not in text, text
