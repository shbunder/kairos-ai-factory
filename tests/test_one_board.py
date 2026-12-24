"""A project with phases has one board: each ticket stands on it once, under the filter, with the steps of its
phase under the state's title and the step it is at on its card. Every column can be reached by scrolling."""

import base64
from pathlib import Path
from typing import Any

import pytest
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


def _swipe(page: HubPage, x: float, y: float, dx: float, dy: float) -> None:
    page.send('Input.dispatchMouseEvent', type='mouseWheel', x=x, y=y, deltaX=dx, deltaY=dy)
    # A swipe goes on for a moment, and snaps to a column: wait until nothing moves any more.
    page.js("""(async () => { const at = () => [...document.querySelectorAll('.board, .col > div')]
        .map((e) => [e.scrollLeft, e.scrollTop]).join();
      for (let before = null, still = 0; still < 3; before = at()) {
        await pause(60); still = at() === before ? still + 1 : 0; }
    })()""")


@needs_chromium
@pytest.mark.parametrize('width,height,theme', LOOKS)
def test_every_ticket_stands_once_and_every_column_can_be_reached(
    tmp_path: Path, store: Store, project: str, address: str, chromium: Chromium,
    width: int, height: int, theme: str,
) -> None:  # fmt: skip
    _fill(store, project)
    _step(store, 'BUILDING-1', 1)
    page = HubPage(chromium, address, store, width, height, theme)
    try:
        page.open('/p/thing/board', '.card')
        (tmp_path / f'board-{width}x{height}-{theme}.png').write_bytes(
            base64.b64decode(page.send('Page.captureScreenshot', format='png')['data'])
        )
        shown = page.js(
            "[...document.querySelectorAll('.panel.grow a')].map((a) => a.pathname.split('/')[4])"
            '.filter(Boolean)'
        )
        assert sorted(shown) == sorted(row['key'] for row in tickets.board(store, OWNER, project))
        for title, last in (('Backlog', 'IDEA-5'), ('In progress', 'BUILT-5'), ('Closed', 'DROPPED-5')):
            _reach(page, title, last)
    finally:
        page.close()


def _reach(page: HubPage, title: str, last: str) -> None:
    """Scrolls as a hand does, sideways to the column and then down in it, until its last ticket is seen."""
    column = f'document.querySelector(\'.col[aria-label="{title}"]\')'
    board = page.js("""(() => { const b = document.querySelector('.board').getBoundingClientRect();
      return [(b.left + b.right) / 2, (b.top + b.bottom) / 2, b.left, b.right]; })()""")
    for _ in range(4):
        left, right = page.js(
            f'(() => {{ const c = {column}.getBoundingClientRect(); return [c.left, c.right]; }})()'
        )
        if left >= board[2] - 1 and right <= board[3] + 1:
            break
        _swipe(page, board[0], board[1], 400 if right > board[3] else -400, 0)
    middle: Any = page.js(f"""(() => {{ const c = {column}.getBoundingClientRect();
      return [c.left + c.width / 2, c.top + c.height / 2, c.height]; }})()""")
    assert middle[2] >= 300, f'{title} is {middle[2]} pixels high'
    for _ in range(12):
        _swipe(page, middle[0], middle[1], 0, 400)
    found = page.js(f"""(() => {{
      const r = document.querySelector('.card[data-key="{last}"]').getBoundingClientRect();
      const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return at?.closest('.card')?.dataset.key; }})()""")
    assert found == last, f'{title} does not scroll to its last ticket: {found}'


@needs_chromium
def test_the_steps_stand_under_the_state_and_the_step_on_the_card(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    _fill(store, project, each=2)
    _step(store, 'BUILDING-1', 1)
    page = HubPage(chromium, address, store)
    try:
        page.open('/p/thing/board', '.card')
        groups = page.js("[...document.querySelectorAll('.group')].map((g) => g.innerText)")
        cards = page.js(
            "Object.fromEntries([...document.querySelectorAll('.card')]"
            '.map((c) => [c.dataset.key, c.innerText]))'
        )
        left = page.do("""type(document.querySelector('[aria-label="Filter the tickets"]'), 'BUILDING-1');
          await pause(); return document.querySelectorAll('.panel.grow a[href*="/board/"]').length;""")
    finally:
        page.close()
    building, built = (next(g for g in groups if g.startswith(title)) for title in ('Building', 'Built'))
    assert 'Builder, then make check' in building
    assert building.count('Reviewer') == 0 and 'Reviewer' in built
    assert 'Step 1 of 2: Builder' in cards['BUILDING-0']
    assert 'Step 2 of 2: make check' in cards['BUILDING-1']
    assert 'is next' not in cards['BUILDING-1']  # a machine runs its command: no agent is next
    assert (
        'Step' not in cards['BUILT-0'] and 'Step' not in cards['READY-0']
    )  # one step, or none: nothing to add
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
        page.open('/p/thing/board', '.card')
        said = page.js("document.querySelector('.panel.grow').innerText")
    finally:
        page.close()
    assert 'on a machine that is off since' in said
    assert 'At work' not in said


def test_the_board_gives_the_step_of_a_ticket_in_its_own_state_only(store: Store, project: str) -> None:
    _fill(store, project, each=2)
    _step(store, 'BUILDING-1', 1)
    store.set('tickets', {'project': 'thing', 'key': 'BUILT-1'}, phase_steps={'state': 'building', 'at': 1})
    step = {row['key']: row['step'] for row in tickets.board(store, OWNER, project)}
    assert (step['BUILDING-0'], step['BUILDING-1'], step['BUILT-1']) == (0, 1, 0)
