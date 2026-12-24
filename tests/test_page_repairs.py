"""The page says what holds, from the review of 21 December (KAI-296): what a session on a machine that is off
says, what What happened draws and cuts, how the branches are said, the owner's decisions first, the bar of
pages, and what a ticket still waits for.

The pure parts are read by Node. The rest is drawn in headless Chromium with made-up data, and is skipped only
where no Chromium starts (`make check` makes that a failure)."""

import base64
import json
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from chrome import Chromium, needs_chromium
from page_probe import Probe

from kairos.hub import WEB

NOW = time.time()
WIDTHS = (390, 1440)
MACHINES = [
    {
        'id': 'box',
        'name': 'Box',
        'kind': 'server',
        'on': True,
        'seen': NOW - 20,
        'refused': '',
        'report': {'run_as': 'owner', 'room': 5, 'horae': 1, 'where': {}, 'runner': '1', 'system': 'Linux'},
    },
    {
        'id': 'mac',
        'name': 'Laptop',
        'kind': 'laptop',
        'on': False,
        'seen': NOW - 7200,
        'refused': '',
        'report': {'run_as': 'owner', 'room': 1, 'horae': 0, 'where': {}},
    },
]
PROJECT = {
    'id': 'thing',
    'name': 'Thing',
    'about': 'Does things.',
    'role': 'owner',
    'team': [],
    'asks': 0,
    'busy': 1,
    'settings': {
        'branch': 'main',
        'at_most': {},
        'states': [
            {'id': 'ready', 'column': 'backlog', 'title': 'Ready'},
            {'id': 'building', 'column': 'active', 'title': 'Building'},
            {'id': 'done', 'column': 'closed', 'title': 'Done'},
        ],
    },
    'counts': {'backlog': 1, 'active': 1, 'closed': 1},
    'active': [],
    'week': {'sent': 2, 'alone': 3},
}


def _session(n: int, machine: str, started: float, ticket: str) -> dict[str, Any]:
    return {
        'id': f's-{n}',
        'project': 'thing',
        'state': 'working',
        'who': {'id': 'builder', 'name': 'Builder', 'kind': 'agent'},
        'doing': ticket,
        'ticket': ticket,
        'about': f'Work on {ticket}',
        'ours': 1,
        'machine': machine,
        'place': '',
        'started': started,
        'updated': NOW - 10,
        'name': '',
        'address': '',
        'seen_as': '',
        'folder': '/w',
        'cost': 0,
        'log': [],
        'waiting': '',
        'todo': '',
        'retry': False,
        'lead_of': None,
        'schedule': None,
        'branch': f'story/{ticket}',
        'called': f'Builder {ticket}',
        'told_at': 0,
    }


SESSIONS = [_session(1, 'box', NOW - 3000, 'KAI-301'), _session(2, 'mac', NOW - 9000, 'KAI-302')]
OVERVIEW = {
    'me': {'owner': True, 'name': 'Owner', 'id': 'owner'},
    'projects': [PROJECT],
    'machines': MACHINES,
    'sessions': SESSIONS,
    'asks': [],
    'on_its_way': [],
    'plans': [],
    'people': [],
}
BRANCHES = [
    {
        'name': 'story/KAI-301',
        'ticket': 'KAI-301',
        'ahead': 3,
        'behind': 1,
        'at': NOW - 3600,
        'subject': 'KAI-301 The page says what holds',
        'files': ['src/a.js', 'src/b.js'],
        'places': [
            {'machine': 'box', 'folder': '/w/a', 'dirty': True, 'remote': True},
            {'machine': 'mac', 'folder': '/w/b', 'dirty': False, 'remote': False},
        ],
    },
    {
        'name': 'story/KAI-302',
        'ticket': 'KAI-302',
        'ahead': 2,
        'behind': 0,
        'at': NOW - 7200,
        'subject': 'KAI-302 Something else',
        'files': ['src/a.js'],
        'places': [{'machine': 'box', 'folder': '/w/c', 'dirty': False, 'remote': True}],
    },
    {
        'name': 'story/KAI-290',
        'ticket': None,
        'ahead': 0,
        'behind': 4,
        'at': NOW - 90000,
        'subject': 'KAI-290 Done long ago',
        'files': [],
        'places': [{'machine': 'box', 'folder': '/w/d', 'dirty': False, 'remote': True}],
    },
    {
        'name': 'story/KAI-291',
        'ticket': None,
        'ahead': 0,
        'behind': 0,
        'at': NOW - 95000,
        'subject': 'KAI-291 Also merged',
        'files': [],
        'places': [{'machine': '', 'folder': '', 'dirty': False, 'remote': False}],
    },
]
DECISIONS = [
    {
        'id': 'd1',
        'project': 'thing',
        'what': 'Use the first of two ways',
        'why': 'The smaller change.',
        'options': ['Use two'],
        'ask': 'a1',
        'ticket': 'KAI-301',
        'at': NOW - 500,
        'by': {'kind': 'agent', 'id': 'builder', 'name': 'Builder'},
        'decided_by': {'kind': 'person', 'id': 'owner', 'name': 'Owner'},
        'state': 'decided',
        'answer': 'Use one',
        'overturned': None,
        'instead': None,
    },
    {
        'id': 'd2',
        'project': 'thing',
        'what': 'Build the bar from one list',
        'why': 'Less code to keep in step.',
        'options': [],
        'ask': None,
        'ticket': 'KAI-296',
        'at': NOW - 900,
        'by': {'kind': 'agent', 'id': 'builder', 'name': 'Builder'},
        'decided_by': {'kind': 'agent', 'id': 'builder', 'name': 'Builder'},
        'state': 'decided',
        'answer': None,
        'overturned': None,
        'instead': None,
    },
]
TICKET = {
    'key': 'KAI-301',
    'title': 'Make the page say what holds',
    'type': 'bug',
    'state': 'building',
    'priority': 3,
    'body': 'Plain words.',
    'done_when': 'Seen in a browser.',
    'area': '',
    'milestone': '',
    'assignee': '',
    'version': 1,
    'session': 's-2',
    'has': {'how': 'at work', 'id': 'builder', 'name': 'Builder', 'kind': 'agent'},
    'why': None,
    'waits_for': ['KAI-300'],
    'blocked_by': ['KAI-299', 'KAI-300'],
    'at_ceiling': 0,
    'stopped': 0,
    'unproven': {},
    'activity': [],
    'results': [],
    'sessions': [SESSIONS[1]],
    'time': None,
    'branch': 'story/KAI-301',
}
TICKET_CARD = {
    key: TICKET[key]
    for key in ('key', 'title', 'type', 'state', 'priority', 'session', 'has', 'why', 'waits_for', 'area')
} | {key: TICKET[key] for key in ('at_ceiling', 'stopped', 'unproven', 'milestone')}


def _fixtures() -> dict[str, Any]:
    return {
        'overview': OVERVIEW,
        'projects/thing/branches': BRANCHES,
        'projects/thing/tickets': [TICKET_CARD],
        'projects/thing/tickets/KAI-301': TICKET,
        'projects/thing/sessions': SESSIONS,
        'sessions/s-2': SESSIONS[1],
        'projects/thing/screens': [],
        'projects/thing/decisions': DECISIONS,
        'projects/thing/activity': [],
    }


def _node(file: str, expression: str) -> Any:
    """What `expression` gives, with the module `file` of the page in scope. Such a file has no imports."""
    source = base64.b64encode((WEB / 'js' / file).read_bytes()).decode()
    script = (
        f"const m = await import('data:text/javascript;base64,{source}');\n"
        f'console.log(JSON.stringify({expression}));'
    )
    out = subprocess.run(
        ['node', '--input-type=module', '-e', script], capture_output=True, text=True, check=True, timeout=60
    ).stdout
    return json.loads(out)


def _js(value: object) -> str:
    return json.dumps(value)


# --- the pure parts, read by Node ---


def test_a_session_on_a_machine_that_is_off_is_not_at_work() -> None:
    machines = [{'id': 'box', 'on': True, 'seen': 9}, {'id': 'mac', 'on': False, 'seen': 5}]
    away = {'state': 'working', 'machine': 'mac'}
    here = {'state': 'working', 'machine': 'box'}
    done = {'state': 'ended', 'machine': 'mac'}
    expression = ', '.join(
        [
            f'm.atWork({_js(away)}, {_js(machines)})',
            f'm.atWork({_js(here)}, {_js(machines)})',
            f'm.dotOf({_js(away)}, {_js(machines)})',
            f'm.dotOf({_js(done)}, {_js(machines)})',
        ]
    )
    assert _node('states.js', f'[{expression}]') == [False, True, 'off', 'ended']


def test_a_long_text_is_cut_at_the_end_of_a_sentence() -> None:
    short = 'One sentence. Two.'
    long = 'First sentence is here. ' + 'Second sentence goes on and on. ' * 12 + 'The last one.'
    assert _node('cut.js', f'm.cutAtSentence({_js(short)})') is None
    cut = _node('cut.js', f'm.cutAtSentence({_js(long)})')
    assert cut.endswith('on.')
    assert len(cut) <= 280
    no_sentence = 'x' * 40 + ' ' + 'y' * 300
    assert _node('cut.js', f'm.cutAtSentence({_js(no_sentence)})') == 'x' * 40  # at the last space


def test_the_bar_keeps_the_open_page_in_its_place() -> None:
    items = [{'key': 'a'}, {'key': 'b', 'on': True}, {'key': 'c'}, {'key': 'd'}]
    shown, dropped = _node('fold.js', f'm.fold({_js(items)}, 2)')
    assert [one['key'] for one in shown] == ['a', 'b']
    assert [one['key'] for one in dropped] == ['c', 'd']
    shown, dropped = _node('fold.js', f'm.fold({_js(items)}, 1)')  # the open one takes the last place
    assert [one['key'] for one in shown] == ['b']
    assert [one['key'] for one in dropped] == ['a', 'c', 'd']
    assert _node('fold.js', f'm.fold({_js(items)}, 9)') == [items, []]  # all of them, when they fit


# --- the page, in headless Chromium ---


@pytest.fixture
def probe(tmp_path: Path, chromium: Chromium) -> Iterator[Callable[..., Probe]]:
    made: list[Probe] = []

    def make(width: int, theme: str = 'dark') -> Probe:
        one = Probe(tmp_path / f'page-{len(made)}', width, 900, theme, chromium)
        made.append(one)
        return one

    yield make
    for one in made:
        one.close()


def _text(page: Probe) -> str:
    return page.js('document.querySelector("#app").innerText')


def _texts(page: Probe, selector: str) -> list[str]:
    return page.js(f'[...document.querySelectorAll({_js(selector)})].map((one) => one.textContent.trim())')


def _labels(page: Probe, selector: str) -> list[str]:
    return page.js(
        f'[...document.querySelectorAll({_js(selector)})].map((one) => one.getAttribute("aria-label"))'
    )


BAR_LINKS = 'nav.bar > a'
MORE = 'button[aria-label="More pages"]'
MORE_LINKS = '.menu.more a'


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_yesterday_names_each_project_and_has_no_colour_of_what_waits(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    none = {'n': 0, 'rows': []}
    decided = {
        'n': 9,
        'rows': [{'ticket': None, 'what': 'Use one table', 'by': 'Builder', 'overturned': False}],
    }
    day = {'day': '2026-12-23', 'landed': none, 'decided': decided, 'failed': none, 'waits': none}
    page.show('home', {'overview': OVERVIEW | {'projects': [PROJECT | {'yesterday': day}]}}, _fixtures())
    name = "document.querySelector('.day h3')"
    assert page.js(f'{name}.getBoundingClientRect().width > 100'), 'the name is cut to a letter'
    assert page.js(f'{name}.scrollWidth <= {name}.clientWidth + 1')
    assert page.js('document.querySelector(\'.day a[href="/p/thing/decisions"]\').textContent') == '8 more'
    assert page.js("document.querySelector('.day .c-bronze') === null")


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_a_session_on_a_machine_that_is_off_says_so_and_is_not_at_work(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    page.show('home', {'overview': OVERVIEW}, _fixtures())
    assert 'One session is at work' in _text(page)
    assert 'Machine off since' in _text(page)
    sections = 'const all = [...document.querySelectorAll("section.sec")];'
    find = 'all.find((s) => s.querySelector("h2").textContent === "{}").textContent'
    away = page.js(f'(() => {{ {sections} return {find.format("On a machine that is off")}; }})()')
    working = page.js(f'(() => {{ {sections} return {find.format("At work now")}; }})()')
    assert 'KAI-302' in away
    assert 'KAI-302' not in working
    assert 'KAI-301' in working


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_who_is_at_work_puts_a_session_on_an_off_machine_in_a_group_of_its_own(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    props = {'project': PROJECT, 'part': ['s-2'], 'sessions': SESSIONS, 'overview': OVERVIEW, 'asks': []}
    page.show('sessions', props, _fixtures())
    assert 'Machine off since' in _text(page)
    group = (
        'let one = [...document.querySelectorAll("nav a.item")]'
        '.find((a) => a.textContent.includes("KAI-302"));'
        ' while (one.tagName !== "H2") one = one.previousElementSibling;'
        ' return one.textContent;'
    )
    assert page.js(f'(() => {{ {group} }})()') == 'On a machine that is off'


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_what_happened_draws_markdown_and_cuts_a_long_text_at_a_sentence(
    probe: Callable[..., Probe], width: int
) -> None:
    text = 'Looked at **the board** first. It has `three` columns. '
    text += 'Then the builder wrote the page and the tests passed. ' * 5
    text += 'Last fourth line.'
    rows = [{'id': 1, 'kind': 'comment', 'text': text, 'by': 'Builder', 'at': NOW - 60, 'ticket': ''}]
    page = probe(width)
    page.show('happened', {'list': rows, 'keys': False}, {})
    assert page.js('document.querySelector(".md strong").textContent') == 'the board'
    assert page.js('document.querySelector(".md code").textContent') == 'three'
    assert 'Last fourth line' not in _text(page)
    button = 'document.querySelector("button[aria-expanded]")'
    assert page.js(f'{button}.textContent') == 'Read on'
    page.act(f'{button}.click()')
    assert 'Last fourth line.' in _text(page)
    assert page.js(f'{button}.textContent') == 'Show less'


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_branches_say_each_thing_once_and_fold_what_is_all_on_main(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    page.show('branches', {'project': PROJECT, 'overview': OVERVIEW}, _fixtures())
    assert page.js('document.querySelectorAll(".branch").length') == 2
    assert _text(page).count('Changes the same files as') == 1, 'the same words stand twice'
    summary = 'document.querySelector("details.landed summary").textContent'
    assert page.js(summary) == '2 branches are all on main'
    assert page.js('!document.querySelector("details.landed").open')
    # No two labels lie over each other: the children of one line never overlap.
    overlap = """[...document.querySelectorAll('.branch .row, .landed .row')].some((row) => {
      const boxes = [...row.children].map((c) => c.getBoundingClientRect()).filter((b) => b.width > 0);
      return boxes.some((a, i) => boxes.slice(i + 1).some((b) => a.left < b.right - 1 && b.left < a.right - 1
        && a.top < b.bottom - 1 && b.top < a.bottom - 1));
    })"""
    assert page.js(overlap) is False


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_decisions_show_the_owners_kinds_first_and_the_agents_one_press_away(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    page.show('decisions', {'project': PROJECT}, _fixtures())
    assert _texts(page, 'article.decision h3') == ['Use the first of two ways']
    press = '[...document.querySelectorAll("[role=group] button")]'
    press += '.find((b) => b.textContent === "Decided without you")'
    page.act(f'{press}.click()')
    assert _texts(page, 'article.decision h3') == ['Build the bar from one list']


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_the_bar_shows_four_pages_and_the_rest_stands_under_more(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    shown = {'project': PROJECT, 'at': ['p', 'thing', 'board'], 'screens': [], 'asks': []}
    page.show('bar', {**shown, 'sessions': SESSIONS, 'machines': MACHINES}, _fixtures())
    in_bar = set(_labels(page, BAR_LINKS))
    assert {'Board', 'Who is at work', 'Documents', 'Decisions'} <= in_bar
    assert not {'Branches', 'Links', 'What happened'} & in_bar, 'they stand under More'
    page.act(f'document.querySelector({_js(MORE)}).click()')
    assert {'Branches', 'Links', 'What happened'} <= set(_texts(page, MORE_LINKS))


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_the_open_page_stands_in_the_bar_even_when_it_is_one_of_the_rest(
    probe: Callable[..., Probe], width: int
) -> None:
    page = probe(width)
    shown = {'project': PROJECT, 'at': ['p', 'thing', 'branches'], 'screens': [], 'asks': []}
    page.show('bar', {**shown, 'sessions': SESSIONS, 'machines': MACHINES}, _fixtures())
    assert 'Branches' in _labels(page, BAR_LINKS)
    page.act(f'document.querySelector({_js(MORE)}).click()')
    under = _texts(page, MORE_LINKS)
    assert 'Branches' not in under
    assert 'Links' in under


@needs_chromium
@pytest.mark.parametrize('width', WIDTHS)
def test_a_ticket_waits_for_only_what_is_not_done(probe: Callable[..., Probe], width: int) -> None:
    page = probe(width)
    props = {'project': PROJECT, 'part': ['KAI-301'], 'sessions': SESSIONS, 'asks': [], 'overview': OVERVIEW}
    page.show('board', props, _fixtures())
    field = (
        '[...document.querySelectorAll("fieldset.its label")]'
        '.find((l) => l.querySelector("span").textContent === "Waits for").querySelector("input").value'
    )
    assert page.js(field) == 'KAI-300', 'the ticket waits for what is done too'
    # Its session is on the laptop, which is off: the page says since when, and does not say that it works.
    assert 'Machine off since' in _text(page)
    card = 'document.querySelector(\'.card[data-key="KAI-301"]\').textContent'  # the board holds it, hidden
    assert 'on a machine that is off since' in page.js(card)
    assert 'Working' not in page.js(card)
