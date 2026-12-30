"""A project with phases has one board: each ticket stands on it once, under the filter, with the steps of the
flow once above the ways and each ticket in progress at its step. The last ticket can be reached by
scrolling."""

import base64
from pathlib import Path

import pytest
import test_board_drawn
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import projects, tickets, tickets_write
from kairos.store import Store
from kairos.who import OWNER

CHECK = {
    'kind': 'command', 'command': 'make check', 'minutes': 30, 'where': 'ticket', 'branch': '', 'to': '',
    'one_at_a_time': False,
}  # fmt: skip
AGENT = {'kind': 'agent'}
PHASES = {
    'building': {'steps': [AGENT, CHECK], 'back': 'building'},
    'built': {'steps': [AGENT], 'back': 'building'},
}
LOOKS = [
    (width, height, theme)
    for width, height in ((390, 844), (1000, 800), (1440, 900), (1440, 700))
    for theme in ('light', 'dark')
]


def _fill(store: Store, project: str, each: int = 6) -> None:
    """Some tickets in every state, enough to fill a screen."""
    projects.update(store, OWNER, project, settings={'phases': PHASES, 'at_most': {}})
    for state in ('idea', 'ready', 'building', 'built', 'done', 'dropped'):
        for n in range(each):
            name = f'{state.title()} number {n}, with a title of some length'
            key = f'{state.upper()}-{n}'
            tickets_write.add(store, OWNER, project, name, key=key)
            store.set('tickets', {'project': project, 'key': key}, state=state)


def _step(store: Store, key: str, at: int) -> None:
    state = tickets.get(store, 'thing', key)['state']
    store.set('tickets', {'project': 'thing', 'key': key}, phase_steps={'state': state, 'at': at})


SHOW_ALL = test_board_drawn.SHOW_ALL


@needs_chromium
@pytest.mark.parametrize('width,height,theme', LOOKS)
def test_every_ticket_stands_once_and_the_last_can_be_reached(
    tmp_path: Path, store: Store, project: str, address: str, chromium: Chromium,
    width: int, height: int, theme: str,
) -> None:  # fmt: skip
    _fill(store, project)
    _step(store, 'BUILDING-1', 1)
    page = HubPage(chromium, address, store, width, height, theme)
    try:
        page.open('/p/thing/board', '.ways')
        (tmp_path / f'board-{width}x{height}-{theme}.png').write_bytes(
            base64.b64decode(page.send('Page.captureScreenshot', format='png')['data'])
        )
        page.do(SHOW_ALL)
        shown = page.js("[...document.querySelectorAll('.tiers [data-key]')].map((a) => a.dataset.key)")
        wider = page.js(
            "(() => { const s = document.querySelector('.board-scroll');"
            ' return s.scrollWidth - s.clientWidth; })()'
        )
        last = shown[-1]
        page.do("const s = document.querySelector('.board-scroll'); s.scrollTo(0, s.scrollHeight)")
        found = page.js(f"""(() => {{
          const r = document.querySelector('[data-key="{last}"]').getBoundingClientRect();
          const at = document.elementFromPoint(r.left + 8, r.top + r.height / 2);
          return at?.closest('[data-key]')?.dataset.key; }})()""")
    finally:
        page.close()
    assert sorted(shown) == sorted(row['key'] for row in tickets.board(store, OWNER, project))
    assert wider <= 0
    assert found == last, f'the board does not scroll to its last ticket: {found}'


@needs_chromium
def test_the_steps_stand_once_above_the_ways_and_each_ticket_at_its_step(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    _fill(store, project, each=2)
    _step(store, 'BUILDING-1', 1)
    page = HubPage(chromium, address, store)
    try:
        page.open('/p/thing/board', '.ways')
        names = page.js("[...document.querySelectorAll('.step-head .step-names')].map((n) => n.innerText)")
        ways = page.js(
            "Object.fromEntries([...document.querySelectorAll('.ways a[data-key]')]"
            ".map((a) => [a.dataset.key, a.querySelector('.way').getAttribute('aria-label')]))"
        )
        page.do("document.querySelector('.filter-word').click()")
        left = page.do("""type(field('Words'), 'BUILDING-1');
          await pause(); return document.querySelectorAll('.tiers a[data-key]').length;""")
    finally:
        page.close()
    assert len(names) == 2 and names[0].split() == [
        'Builder',
        'check',
        'Reviewer',
    ]  # once, and once on a phone
    assert ways['BUILDING-0'].startswith('At Builder, step 1 of 3')
    assert ways['BUILDING-1'].startswith('At make check, step 2 of 3')
    assert ways['BUILT-0'].startswith('At Reviewer, step 3 of 3')
    assert 'READY-0' not in ways  # it waits to start
    assert left == 1, 'the filter leaves tickets on the page'


@needs_chromium
def test_a_ticket_on_a_machine_that_is_off_never_says_at_work(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    _fill(store, project, each=1)
    store.put('machines', ('id',), id='box', seen=1, report={'name': 'Box'})
    store.add('sessions', id='s-1', project=project, ticket='BUILDING-0', machine='box', role='builder',
              name='', state='working', ours=1, started=1, updated=1)  # fmt: skip
    store.run("UPDATE tickets SET session = 's-1' WHERE key = 'BUILDING-0'")
    page = HubPage(chromium, address, store)
    try:
        page.open('/p/thing/board', '.ways')
        said = page.js("document.querySelector('[data-key=\"BUILDING-0\"] .way').getAttribute('aria-label')")
        waves = page.js('document.querySelectorAll(\'[data-key="BUILDING-0"] .wave\').length')
    finally:
        page.close()
    assert 'at work' not in said and waves == 0, said


def test_the_board_gives_the_step_of_a_ticket_in_its_own_state_only(store: Store, project: str) -> None:
    _fill(store, project, each=2)
    _step(store, 'BUILDING-1', 1)
    store.set('tickets', {'project': 'thing', 'key': 'BUILT-1'}, phase_steps={'state': 'building', 'at': 1})
    step = {row['key']: row['step'] for row in tickets.board(store, OWNER, project)}
    assert (step['BUILDING-0'], step['BUILDING-1'], step['BUILT-1']) == (0, 1, 0)
