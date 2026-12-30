"""The page Flow (KAI-317) in a browser, at 1440 and 390 pixels wide, in the light and the dark look: a phase
with an agent and a command is added and saved; a step that is a person asks whom the owner chose (KAI-378); a
ticket in its second round shows both rounds; a failed step opens its report; a waiting ticket names what it
waits for; and the board shows the steps of each phase with its tickets. The hub's answers are fixed here (its
own rules are in test_flow_strip.py). Each picture is kept in the test's folder."""

import base64
import json
from pathlib import Path

import pytest
import test_asks_stay
from chrome import Chromium
from test_asks_stay import Browser, needs_chromium

SIZES = [(1440, 900), (390, 844)]
THEMES = ['light', 'dark']
SAVE = "[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Save')"
BUILDER = {'id': 'builder', 'name': 'Builder', 'at_once': 0, 'model': ''}
SETTINGS = {
    'states': [
        {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
        {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
        {'id': 'building', 'title': 'Building', 'column': 'active'},
        {'id': 'checking', 'title': 'Checking', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed'},
    ],
    'agents': [BUILDER],
    'workers': {'building': 'builder'},
    'phases': {
        'building': {'steps': [{'kind': 'agent'}], 'back': 'building'},
        'checking': {
            'steps': [
                {
                    'kind': 'command',
                    'command': 'make check',
                    'minutes': 30,
                    'where': 'ticket',
                    'branch': '',
                    'to': '',
                    'one_at_a_time': False,
                }
            ],
            'back': 'building',
        },
    },
    'at_most': {},
    'coordinator': False,
    'branch': 'main',
    'builder_starts_per_ticket': 3,
    'sessions_per_day': 20,
    'reserve': 0,
    'schedule_lines': 0,
    'schedule_dollars': 0,
    'permission_mode': 'auto',
    'setup': '',
    'check': '',
    'land': '',
    'lands': False,
    'cloud': False,
    'workers_outside': False,
}
PROJECT = {
    'id': 'thing',
    'name': 'Thing',
    'about': 'Does things.',
    'role': 'owner',
    'team': [
        {**BUILDER, 'kind': 'agent'},
        {'kind': 'person', 'id': '@owner', 'name': 'The owner'},
        {'kind': 'person', 'id': '@b0b', 'name': 'Bob'},
    ],
    'repo': 'github.com/someone/thing',
    'repo_line': '',
    'reserve_gap': '',
    'counts': {'backlog': 0, 'active': 2, 'closed': 0},
    'week': {'sent': 0, 'alone': 0},
    'asks': 0,
    'busy': 0,
    'settings': SETTINGS,
}
ROUNDS = [
    {
        'outcome': 'failed',
        'summary': 'The tests broke.',
        'report': 'boom: the tests broke',
        'seconds': 240,
        'at': 1798000000,
        'machine': 'bunderserver',
        'commit': 'c0ffee1',
        'role': 'builder',
    },
    {
        'outcome': 'success',
        'summary': 'It is built.',
        'report': 'All green now.',
        'seconds': 540,
        'at': 1798003000,
        'machine': 'bunderserver',
        'commit': 'c0ffee2',
        'role': 'builder',
    },
]
FLOW = {
    'sentence': 'Now: Its command starts when its turn comes. Next: Done.',
    'phases': [
        {
            'state': 'building',
            'title': 'Building',
            'at': 'passed',
            'back': 'building',
            'steps': [
                {
                    'index': 0,
                    'kind': 'agent',
                    'label': 'Builder',
                    'minutes': None,
                    'to': '',
                    'status': 'done',
                    'rounds': ROUNDS,
                }
            ],
        },
        {
            'state': 'checking',
            'title': 'Checking',
            'at': 'now',
            'back': 'building',
            'steps': [
                {
                    'index': 0,
                    'kind': 'command',
                    'label': 'make check',
                    'minutes': 30,
                    'to': '',
                    'status': 'now',
                    'rounds': [],
                }
            ],
        },
    ],
}
WAITING_FLOW = {
    'sentence': 'Now: Waits for KAI-316. Next: Checking.',
    'phases': [
        {
            'state': 'building',
            'title': 'Building',
            'at': 'now',
            'back': 'building',
            'steps': [
                {
                    'index': 0,
                    'kind': 'agent',
                    'label': 'Builder',
                    'minutes': None,
                    'to': '',
                    'status': 'now',
                    'rounds': [],
                }
            ],
        },
        {
            'state': 'checking',
            'title': 'Checking',
            'at': 'later',
            'back': 'building',
            'steps': [
                {
                    'index': 0,
                    'kind': 'command',
                    'label': 'make check',
                    'minutes': 30,
                    'to': '',
                    'status': 'next',
                    'rounds': [],
                }
            ],
        },
    ],
}


def _ticket(
    key: str, state: str, flow: dict[str, object], why: object, waits: list[str]
) -> dict[str, object]:
    return {
        'project': 'thing',
        'key': key,
        'type': 'story',
        'title': f'Ticket {key}',
        'state': state,
        'priority': 3,
        'version': 1,
        'body': 'Some text.',
        'done_when': '',
        'branch': f'story/{key}',
        'session': None,
        'area': '',
        'milestone': '',
        'assignee': '',
        'has': None,
        'blocked_by': [],
        'waits_for': waits,
        'sessions': [],
        'unproven': {},
        'activity': [],
        'results': [],
        'at_ceiling': 0,
        'why': why,
        'created': 0,
        'updated': 0,
        'time': {},
        'flow': flow,
        'stopped': 0,
    }


T1 = _ticket('T-1', 'checking', FLOW, None, [])
T2 = _ticket(
    'T-2',
    'building',
    WAITING_FLOW,
    {'rule': 'waits', 'text': 'Waits for KAI-316.', 'starts': False},
    ['KAI-316'],
)
OVERVIEW = {
    'me': {'owner': True},
    'projects': [PROJECT],
    'machines': [],
    'sessions': [],
    'asks': [],
    'on_its_way': [],
    'plans': [],
    'version': 'test',
}
COUNTS = [{'state': 'landing', 'command': 'make land', 'runs': 14, 'waited': 4, 'failed': 2}]
# The whole app, with the hub's answers fixed. A write is kept in `window.sent` and answered with the project.
APP = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', __PATH__);
window.sent = [];
const tickets = __TICKETS__;
const reply = (body) => new Response(JSON.stringify(body), {
  status: 200, headers: { 'Content-Type': 'application/json' } });
window.fetch = async (url, opts = {}) => {
  const u = String(url);
  if (opts.method && opts.method !== 'GET') {
    window.sent.push({ method: opts.method, url: u, body: opts.body ? JSON.parse(opts.body) : null });
    return reply(__PROJECT__);
  }
  if (u.includes('/commands/waited')) return reply(__COUNTS__);
  if (u.includes('/commands')) return reply([]);
  if (u.includes('/thread')) return reply({ messages: [], asks: [], lead: null });
  if (u.includes('/tickets/')) return reply(tickets.find((t) => u.endsWith(t.key)) || tickets[0]);
  if (u.includes('/tickets')) return reply(tickets);
  if (u.includes('overview')) return reply(__OVERVIEW__);
  return reply([]);
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""


def page(path: str, tickets: list[dict[str, object]]) -> str:
    """The page at `path`, with these tickets on the board."""
    return (
        APP.replace('__PATH__', json.dumps(path))
        .replace('__TICKETS__', json.dumps(tickets))
        .replace('__PROJECT__', json.dumps(PROJECT))
        .replace('__OVERVIEW__', json.dumps(OVERVIEW))
        .replace('__COUNTS__', json.dumps(COUNTS))
    )


def _open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chromium: Chromium,
    path: str,
    tickets: list[dict[str, object]],
    width: int,
    height: int,
    theme: str,
) -> Browser:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page(path, tickets))
    return Browser(tmp_path / f'{width}-{theme}', width, height, theme, chromium)


def _more(one: Browser) -> None:
    """Opens "More about it" on the page of a ticket: the phases stand there (KAI-392)."""
    one.wait("!!document.querySelector('.more-word')")
    _press(one, "document.querySelector('.more-word').click()")


def _press(one: Browser, expression: str) -> None:
    """Presses what `expression` finds, and lets the page draw what the press changes."""
    one.js(expression)
    one.js('new Promise((done) => setTimeout(done, 50))')


def _type(one: Browser, label: str, text: str, within: str = '') -> None:
    """Types `text` into the field named `label` (inside the element named `within`, when given)."""
    scope = f'document.querySelector(\'[aria-label="{within}"]\')' if within else 'document'
    one.js(f"""(() => {{ const el = {scope}.querySelector('[aria-label="{label}"]');
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, {json.dumps(text)});
      el.dispatchEvent(new Event('input', {{ bubbles: true }})); }})()""")


def _click(one: Browser, text: str, within: str = '') -> None:
    """Presses the button that says `text` (inside the element named `within`, when given)."""
    scope = f'document.querySelector(\'[aria-label="{within}"]\')' if within else 'document'
    found = f"[...{scope}.querySelectorAll('button')].find((b) => b.textContent.includes({json.dumps(text)}))"
    _press(one, f'{found}.click()')


def _picture(one: Browser, path: Path) -> None:
    """The page as it is drawn now, kept as a picture."""
    path.write_bytes(base64.b64decode(one.send('Page.captureScreenshot', format='png')['data']))


def _fits(one: Browser) -> None:
    """Nothing is wider than the screen, whatever was drawn."""
    got = one.js('[document.documentElement.scrollWidth, innerWidth]')
    assert got[0] <= got[1], got


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_a_state_with_an_agent_and_a_command_is_added_and_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/settings/flow', [T1], width, height, theme)
    try:
        one.wait("!!document.querySelector('.set')")
        _click(one, 'Add a state')
        _type(one, 'Name of a new state', 'Review')
        _click(one, 'Add a state')
        one.wait('!!document.querySelector(\'[aria-label="State Review"]\')')
        _click(one, 'A command', within='State Review')
        _type(one, 'Command of Review', 'make review', within='State Review')
        _press(one, f'{SAVE}.click()')
        one.wait('window.sent.length === 1')
        sent = one.js('window.sent[0]')
        _picture(one, tmp_path / f'flow-add-{width}-{theme}.png')
        _fits(one)
    finally:
        one.close()
    body = sent['body']['settings']
    assert sent['method'] == 'PATCH' and sent['url'].endswith('/api/projects/thing')
    assert body['phases']['review'] == {
        'steps': [
            {'kind': 'agent'},
            {
                'kind': 'command',
                'command': 'make review',
                'minutes': 30,
                'where': 'ticket',
                'branch': '',
                'to': '',
                'one_at_a_time': False,
            },
        ],
        'back': 'checking',
    }
    assert body['workers']['review'] == 'builder'
    assert [s['id'] for s in body['states']] == ['idea', 'ready', 'building', 'checking', 'review', 'done']


def _choose(one: Browser, label: str, value: str) -> None:
    """Picks `value` in the list named `label`."""
    one.js(f"""(() => {{ const el = document.querySelector('[aria-label="{label}"]'); el.value = '{value}';
      el.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()""")
    one.js('new Promise((done) => setTimeout(done, 50))')


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_a_step_that_is_a_person_says_who_is_asked_and_whether_it_is_about_a_look(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/settings/flow', [T1], width, height, theme)
    try:
        one.wait("!!document.querySelector('.set')")
        _click(one, 'Checking', within='State Checking')
        back = one.js('document.querySelector(\'[aria-label="State Checking"]\').innerText')
        _click(one, 'A person', within='State Checking')
        asked = one.js('document.querySelector(\'[aria-label="Who step 2 of Checking asks"]\').innerText')
        _choose(one, 'Who step 2 of Checking asks', '@b0b')
        _press(
            one, 'document.querySelector(\'[aria-label="Step 2 of Checking is about how it looks"]\').click()'
        )
        text = one.js('document.querySelector(\'[aria-label="State Checking"]\').innerText')
        one.js(
            "document.querySelector('[aria-label=\"State Checking\"]').scrollIntoView({ block: 'center' })"
        )
        _picture(one, tmp_path / f'flow-person-{width}-{theme}.png')
        _fits(one)
        # First in the flow, no agent works before it: the page says so before anything is saved.
        _click(one, 'Building', within='State Building')
        _click(one, 'A person', within='State Building')
        _press(one, 'document.querySelector(\'[aria-label="Move step 2 of Building up"]\').click()')
        _press(
            one, 'document.querySelector(\'[aria-label="Step 1 of Building is about how it looks"]\').click()'
        )
        alone = one.js('document.querySelector(\'[aria-label="State Building"]\').innerText')
        _press(one, 'document.querySelector(\'[aria-label="Remove step 1 of Building"]\').click()')
        _press(one, f'{SAVE}.click()')
        one.wait('window.sent.length === 1')
        phases = one.js('window.sent[0]')['body']['settings']['phases']
    finally:
        one.close()
    assert 'The owner' in asked and 'Bob' in asked and 'Builder' not in asked, asked
    assert 'shows the pictures that the agent before this step hands in' in text, text
    assert 'When a step fails, the ticket goes back to' in back, back
    assert 'Put an agent before this step' in alone and 'Put an agent before this step' not in text
    assert phases['checking']['steps'][1] == {'kind': 'person', 'who': '@b0b', 'look': True}
    assert phases['building']['steps'] == [{'kind': 'agent'}]


PERSON_FLOW = {
    'sentence': 'Now: It waits for Bob: a yes to commit c0ffee2 and how it looks. Next: Done.',
    'phases': [
        FLOW['phases'][0],  # type: ignore[index]
        {
            **FLOW['phases'][1],  # type: ignore[index]
            'steps': [
                {
                    'index': 0,
                    'kind': 'person',
                    'label': 'Bob, on how it looks',
                    'minutes': None,
                    'to': '',
                    'status': 'now',
                    'rounds': [
                        {
                            **ROUNDS[0],
                            'summary': 'Bob answered: Change something: too small',
                            'role': 'person',
                        }
                    ],
                },
                {**FLOW['phases'][1]['steps'][0], 'index': 1, 'status': 'next'},  # type: ignore[index]
            ],
        },
    ],
}


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
def test_a_ticket_shows_the_step_of_a_person_and_what_they_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int
) -> None:
    ticket = _ticket('T-1', 'checking', PERSON_FLOW, None, [])
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board/T-1', [ticket], width, height, 'light')
    try:
        _more(one)
        one.wait("!!document.querySelector('.phases')")
        text = one.js("document.querySelector('.phase.now').innerText")
        _picture(one, tmp_path / f'ticket-person-{width}.png')
        _fits(one)
    finally:
        one.close()
    assert (
        'Bob, on how it looks' in text
        and 'Round 1' in text
        and 'Failed' not in text
        and 'Not answered yet' not in text
    ), text


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_a_ticket_in_its_second_round_shows_both_rounds_and_what_comes_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board/T-1', [T1], width, height, theme)
    try:
        _more(one)
        one.wait("!!document.querySelector('.phases')")
        text = one.js("document.querySelector('.flow').innerText")
        _picture(one, tmp_path / f'ticket-rounds-{width}-{theme}.png')
        _fits(one)
    finally:
        one.close()
    assert 'Round 1' in text and 'Round 2' in text, text
    assert 'Failed' in text and 'Success' in text, text
    assert 'Now: Its command starts when its turn comes. Next: Done.' in text, text


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_a_failed_step_opens_its_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board/T-1', [T1], width, height, theme)
    try:
        _more(one)
        one.wait("!!document.querySelector('.round')")
        _press(one, "document.querySelector('.round').click()")
        one.wait("!!document.querySelector('[role=dialog]')")
        report = one.js("document.querySelector('[role=dialog]').innerText")
        _picture(one, tmp_path / f'report-{width}-{theme}.png')
    finally:
        one.close()
    assert 'boom: the tests broke' in report, report
    assert 'round 1' in report, report


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_a_waiting_ticket_names_what_it_waits_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board/T-2', [T2], width, height, theme)
    try:
        _more(one)
        one.wait("!!document.querySelector('.flow-now')")
        now = one.js("document.querySelector('.flow-now').innerText")
        waits = one.js("document.querySelector('.ticket').innerText")
        _picture(one, tmp_path / f'waiting-{width}-{theme}.png')
        _fits(one)
    finally:
        one.close()
    assert now == 'Now: Waits for KAI-316. Next: Checking.', now
    assert 'Waits for KAI-316' in waits


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_the_board_shows_the_steps_of_each_phase_and_why_its_tickets_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board', [T1, T2], width, height, theme)
    try:
        one.wait("!!document.querySelector('.ways [data-key]')")
        names = one.js("[...document.querySelector('.step-head .step-names').children].map((s) => s.title)")
        ways = one.js("""Object.fromEntries([...document.querySelectorAll('.ways a[data-key]')].map((a) =>
          [a.dataset.key, a.querySelector('.way').getAttribute('aria-label')]))""")
        _picture(one, tmp_path / f'board-{width}-{theme}.png')
        _fits(one)
    finally:
        one.close()
    assert names == ['Builder', 'make check'], names
    assert ways['T-1'] == 'At make check, step 2 of 2, waits there.', ways
    assert ways['T-2'] == 'At Builder, step 1 of 2, waits there. Waits for KAI-316.', ways


LANDING = {
    'kind': 'command', 'command': 'make land', 'minutes': 180, 'where': 'fresh', 'branch': 'main',
    'to': 'main', 'one_at_a_time': True, 'together': 5,
}  # fmt: skip


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_the_number_of_tickets_together_stands_with_how_many_waited_and_failed_and_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    settings = json.loads(json.dumps(SETTINGS))
    settings['states'].insert(4, {'id': 'landing', 'title': 'Landing', 'column': 'active'})
    settings['phases']['landing'] = {'steps': [LANDING], 'back': 'building'}
    monkeypatch.setitem(PROJECT, 'settings', settings)
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/settings/flow', [T1], width, height, theme)
    try:
        one.wait("!!document.querySelector('.set')")
        _click(one, 'make check', within='State Checking')
        checking = one.js('document.querySelector(\'[aria-label="State Checking"]\').innerText')
        _click(one, 'make land', within='State Landing')
        one.wait('document.body.innerText.includes("14 runs failed")')
        text = one.js('document.querySelector(\'[aria-label="State Landing"]\').innerText')
        _type(one, 'Tickets together in Landing', '3')
        one.js('document.querySelector(\'[aria-label="Tickets together in Landing"]\').scrollIntoView()')
        _press(one, f'{SAVE}.click()')
        one.wait('window.sent.length === 1')
        sent = one.js('window.sent[0]')
        _picture(one, tmp_path / f'together-{width}-{theme}.png')
        _fits(one)
    finally:
        one.close()
    assert 'at most 4 waited at once, and 2 of 14 runs failed' in text, text
    assert 'together' not in checking, checking  # a command in the ticket's own branch takes one
    assert sent['body']['settings']['phases']['landing']['steps'][0]['together'] == 3


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_a_ticket_shows_with_which_it_is_landed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    flow = json.loads(json.dumps(FLOW))
    flow['sentence'] = 'Now: Its command, together with T-3 and T-4, runs on Box now. Next: Done.'
    before = {**ROUNDS[0], 'role': 'command', 'with': ['T-5']}
    flow['phases'][1]['steps'][0] |= {'with': ['T-3', 'T-4'], 'rounds': [before]}
    ticket = _ticket('T-1', 'checking', flow, None, [])
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board/T-1', [ticket], width, height, theme)
    try:
        _more(one)
        one.wait("!!document.querySelector('.phases')")
        text = one.js("document.querySelector('.flow').innerText")
        _picture(one, tmp_path / f'ticket-together-{width}-{theme}.png')
        _fits(one)
        _press(one, "[...document.querySelectorAll('.round')].at(-1).click()")
        one.wait("!!document.querySelector('[role=dialog]')")
        report = one.js("document.querySelector('[role=dialog]').innerText")
    finally:
        one.close()
    assert 'Together with T-3, T-4' in text and 'with T-5' in text, text
    assert 'together with T-5' in report, report


GROUPED = [
    {**T1, 'state': 'building', 'group_of': 'T-1', 'group': ['T-1', 'T-2'],
     'waits_for': ['T-8', 'T-9'], 'blocked_by': ['T-8']},  # T-9 is what T-2 waits for
    {**T2, 'waits_for': [], 'group_of': 'T-1', 'group': ['T-1', 'T-2'],
     'why': {'rule': 'group', 'text': 'T-2 is built in one group with T-1.', 'starts': False}},
]  # fmt: skip


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize('theme', THEMES)
def test_the_board_and_the_ticket_show_which_tickets_are_one_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    one = _open(tmp_path, monkeypatch, chromium, '/p/thing/board', GROUPED, width, height, theme)
    try:
        one.wait("document.querySelectorAll('.ways [data-key]').length === 2")
        rows = one.js("[...document.querySelectorAll('.ways [data-key]')].map((c) => c.dataset.key)")
        _picture(one, tmp_path / f'group-board-{width}-{theme}.png')
        _fits(one)
        one.js(
            "history.pushState({}, '', '/p/thing/board/T-2'); dispatchEvent(new PopStateEvent('popstate'))"
        )
        one.wait("(document.querySelector('.ticket')?.innerText || '').includes('T-2')")
        page = one.js("document.querySelector('.ticket').innerText")
        _picture(one, tmp_path / f'group-ticket-{width}-{theme}.png')
        _fits(one)
        one.js(
            "history.pushState({}, '', '/p/thing/board/T-1'); dispatchEvent(new PopStateEvent('popstate'))"
        )
        one.wait("(document.querySelector('.ticket')?.innerText || '').includes('T-9')")
        _more(one)
        fact = (
            "[...document.querySelectorAll('.more-about .fact')].find((f) => /Waits for/.test(f.innerText))"
        )
        waits = one.js(f'{fact}.lastElementChild.textContent')
    finally:
        one.close()
    assert sorted(rows) == ['T-1', 'T-2'], rows  # each of the group stands on its way
    assert 'Built as one group' in page and 'T-1' in page, page
    assert waits == 'T-8'  # a change there is kept as its own
