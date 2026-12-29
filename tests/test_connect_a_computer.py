"""One way to connect a computer (KAI-278): one button on the settings page, two choices that can both be on,
the steps for what was chosen with the keys in the order the command asks for them, and a second key that
fails without the first being lost or made again."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
import test_asks_stay
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

ROOT = Path(__file__).parent.parent
GONE = ['Let a machine join', 'Connect Claude Code']  # the two buttons that are one now

# The whole settings page with the hub's answers faked. Every key the page asks for is recorded in `posted`,
# and the key it gets back says which kind it is, so the test can tell the two apart in the page.
PAGE = """<!doctype html><html lang="en" data-theme="__THEME__"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', '/settings');
window.load = () => {};
window.posted = [];
window.refuse = '';
const overview = {
  me: { owner: __OWNER__, name: 'Pat' },
  projects: [__PROJECTS__], machines: [], version: '1.0', sessions: [], asks: [], on_its_way: [],
};
window.fetch = async (url, opts = {}) => {
  const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status, headers: { 'Content-Type': 'application/json' },
  });
  const path = String(url);
  if (path.includes('overview')) return json(overview);
  if (path.includes('people')) return json({ people: [], can_come: true });
  if (path.endsWith('/api/keys') && opts.method === 'POST') {
    const { kind } = JSON.parse(opts.body);
    window.posted.push(kind);
    if (window.refuse === kind) {
      window.refuse = '';
      return json({ said: 'The factory refused this key for a test.' }, 409);
    }
    return json({ key: `kairos_${kind}_KEY${window.posted.length}`, address: 'https://factory.example.com' });
  }
  return json([]);
};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

OWNER = 'true'
PROJECT = (
    "{ id: 'thing', name: 'Thing', about: '', role: 'member', team: [], repo: '', branch: 'main',"
    " machine: '',"
    ' counts: { backlog: 0, active: 0, closed: 0 }, week: { sent: 0, alone: 0 }, asks: 0, busy: 0,'
    " reserve_gap: '', settings: { states: [], at_most: {}, workers: {}, agents: [] } }"
)


def _open(
    make: Callable[..., Browser],
    monkeypatch: pytest.MonkeyPatch,
    *,
    owner: bool = True,
    role: str = 'member',
    refuse: str = '',
    width: int = 1440,
    theme: str = 'light',
    at: str = '/settings',
) -> Browser:
    project = '' if owner else PROJECT.replace("role: 'member'", f"role: '{role}'")
    text = PAGE.replace('__OWNER__', 'true' if owner else 'false').replace('__PROJECTS__', project)
    text = text.replace('__THEME__', theme).replace("'', '/settings'", f"'', '{at}'")
    monkeypatch.setattr(test_asks_stay, 'HARNESS', text)
    page = make(width, 900, theme)
    page.wait('document.body.innerText.includes("Settings")')
    if refuse:
        page.js(f'window.refuse = {json.dumps(refuse)}')
    return page


def _press(page: Browser, label: str, within: str = 'document') -> None:
    """A button by the words it shows, pressed the way a person does."""
    page.js(
        f'[...{within}.querySelectorAll("button")]'
        f'.find((b) => b.textContent.trim() === {json.dumps(label)}).click()'
    )


def _name(page: Browser, name: str) -> None:
    page.js(
        '(() => { const i = document.querySelector(".dialog input.field");'
        f' i.value = {json.dumps(name)}; i.dispatchEvent(new Event("input", {{ bubbles: true }})); }})()'
    )


def _switch(page: Browser, label: str) -> None:
    page.js(f'document.querySelector(`.dialog [role=switch][aria-label="{label}"]`).click()')


def _text() -> str:
    return '(() => document.querySelector(".dialog") ? document.querySelector(".dialog").innerText : "")()'


def _codes() -> str:
    return '[...document.querySelectorAll(".dialog .cmd code")].map((c) => c.textContent)'


WORK = 'Kairos may start work here'
OWN = 'My own Claude sessions here can use Kairos'
JOIN = "kairos join https://factory.example.com --repo 'github.com/YOUR-NAME/*'"


def test_no_text_in_the_repository_names_a_button_that_is_gone() -> None:
    hits = []
    for path in ROOT.rglob('*'):
        parts = set(path.relative_to(ROOT).parts)
        if not path.is_file() or parts & {'.git', '.venv', 'tests', 'vendor', '__pycache__'}:
            continue
        text = path.read_text(errors='ignore').lower()
        hits += [f'{path.relative_to(ROOT)}: {name}' for name in GONE if name.lower() in text]
    assert hits == []


@needs_chromium
def test_the_settings_page_has_one_button_for_a_computer(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch)
    buttons = page.js('[...document.querySelectorAll("button")].map((b) => b.textContent.trim())')
    assert buttons.count('Connect a computer') == 1, buttons
    assert not any(gone in page.js('document.body.innerText') for gone in GONE)
    # The renewal of the plugin stays where it was found: under Claude Code, and it needs no key.
    page = _open(browser, monkeypatch, at='/settings/claude-code')
    page.wait('document.body.innerText.includes("claude plugin marketplace update kairos")')


@needs_chromium
def test_a_guest_sees_no_button_for_a_computer(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch, owner=False, role='guest')
    assert 'Connect a computer' not in page.js('document.body.innerText')


@needs_chromium
def test_the_owner_chooses_both_and_gets_both_keys_in_the_order_the_command_asks(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch)
    _press(page, 'Connect a computer')
    page.wait(f'{_text()}.includes("{WORK}")')
    assert (
        page.js(
            f'document.querySelector(`.dialog [role=switch][aria-label="{WORK}"]`)'
            '.getAttribute("aria-checked")'
        )
        == 'true'
    )
    assert (
        page.js(
            f'document.querySelector(`.dialog [role=switch][aria-label="{OWN}"]`)'
            '.getAttribute("aria-checked")'
        )
        == 'true'
    )
    _name(page, 'Home Server')
    _press(page, 'Make the keys')
    page.wait('document.querySelector(".dialog .steps")')
    assert page.js('window.posted') == ['machine', 'agent']
    codes = page.js(_codes())
    assert codes[:2] == ['kairos_machine_KEY1', 'kairos_agent_KEY2'], codes
    # The keys stand alone, and never in a command.
    assert [c for c in codes if 'kairos_' in c] == codes[:2], codes
    steps = page.js(f'{_text()}')
    assert f'{JOIN} --connect' in steps
    assert "asks for the machine's key, then for the key for Claude Code" in steps
    assert 'kairos runner' in steps
    assert 'kairos connect' not in steps


@needs_chromium
def test_own_sessions_alone_show_only_the_plugin_steps(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch)
    _press(page, 'Connect a computer')
    page.wait(f'{_text()}.includes("{WORK}")')
    _switch(page, WORK)
    _name(page, 'laptop')
    _press(page, 'Make the key')
    page.wait('document.querySelector(".dialog .steps")')
    assert page.js('window.posted') == ['agent']
    steps = page.js(_text())
    assert 'kairos connect' in steps and 'uvx --from' in steps
    assert 'kairos join' not in steps and 'kairos runner' not in steps
    assert page.js(_codes()) == [
        'kairos_agent_KEY1',
        'kairos connect',
        'uvx --from git+https://github.com/shbunder/kairos-ai-factory kairos connect https://factory.example.com',
    ]


@needs_chromium
def test_work_alone_shows_the_runner_steps_and_no_plugin(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch)
    _press(page, 'Connect a computer')
    page.wait(f'{_text()}.includes("{OWN}")')
    _switch(page, OWN)
    _name(page, 'home-server')
    _press(page, 'Make the key')
    page.wait('document.querySelector(".dialog .steps")')
    assert page.js('window.posted') == ['machine']
    steps = page.js(_text())
    assert f'{JOIN}' in steps and '--connect' not in steps
    assert 'It asks for the key.' in steps and 'kairos runner' in steps
    assert 'kairos connect' not in steps and 'Onboard' not in steps


@needs_chromium
def test_a_member_sees_no_choice_that_is_refused(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch, owner=False, role='member', at='/settings/claude-code')
    _press(page, 'Make a key')
    page.wait(f'{_text()}.includes("{OWN}")')
    assert page.js('document.querySelectorAll(".dialog [role=switch]").length') == 0
    assert WORK not in page.js(_text())
    _name(page, 'my laptop')
    _press(page, 'Make the key')
    page.wait('document.querySelector(".dialog .steps")')
    assert page.js('window.posted') == ['agent']


@needs_chromium
def test_a_second_key_that_fails_keeps_the_first_and_makes_only_the_second_again(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch, refuse='agent')
    _press(page, 'Connect a computer')
    page.wait(f'{_text()}.includes("{WORK}")')
    _name(page, 'Home Server')
    _press(page, 'Make the keys')
    page.wait('document.querySelector(".dialog .c-trouble")')
    assert page.js('window.posted') == ['machine', 'agent']
    text = page.js(_text())
    assert 'The factory refused this key for a test.' in text and 'not made again' in text
    assert page.js(_codes()) == ['kairos_machine_KEY1']
    assert page.js('!document.querySelector(".dialog .steps")')
    _press(page, 'Make the key for Claude Code')
    page.wait('document.querySelector(".dialog .steps")')
    assert page.js('window.posted') == ['machine', 'agent', 'agent']
    assert page.js(_codes())[:2] == ['kairos_machine_KEY1', 'kairos_agent_KEY3']


@needs_chromium
@pytest.mark.parametrize('width', [390, 1000, 1440])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_the_dialog_fits_the_window_at_each_width(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    theme: str,
) -> None:
    page = _open(browser, monkeypatch, width=width, theme=theme)
    _press(page, 'Connect a computer')
    page.wait(f'{_text()}.includes("{WORK}")')
    box = page.js(
        '(() => { const r = document.querySelector(".dialog").getBoundingClientRect();'
        ' return [r.left, r.right]; })()'
    )
    assert box[0] >= 0 and box[1] <= width, box
    assert page.js('document.documentElement.scrollWidth') <= width
