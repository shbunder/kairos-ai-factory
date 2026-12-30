"""The board as it is drawn (KAI-391), on a hub that runs: every open ticket stands on it once, in the group
of its reason; a ticket in progress has its way through the steps; the walls of days count what the hub
counts; a ticket is dragged, or moved with the keys; and a filter that is on says so. And the pictures of
an empty board and of a full one, at three widths, light and dark: with KAIROS_PICTURES set they are kept
in that folder."""

import base64
import os
from pathlib import Path

import board_data
import pytest
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import history, tickets
from kairos.floor import board
from kairos.store import Store
from kairos.who import OWNER

OPEN = ('idea', 'ready', 'building', 'built', 'landing')
# Every press that shows more: the rest of a group, the ideas, the titles of Earlier.
SHOW_ALL = """for (let i = 0; i < 20; i++) {
  const all = [...document.querySelectorAll('.tiers button.more, .ideas-word[aria-expanded=false]')];
  const more = all.find((b) => /more|Show them|idea|Earlier/.test(b.textContent)
    && b.getAttribute('aria-expanded') !== 'true');
  if (!more) break;
  more.click(); await pause();
}"""
ROWS = """[...document.querySelectorAll('.tiers [data-key]')].map((a) => [a.dataset.key,
  a.closest('[data-held]')?.dataset.held || a.closest('.tier')?.getAttribute('aria-label')])"""


def _picture(page: HubPage, name: str, folder: Path) -> None:
    kept = Path(os.environ.get('KAIROS_PICTURES') or folder)
    kept.mkdir(parents=True, exist_ok=True)
    shot = page.send('Page.captureScreenshot', format='png', captureBeyondViewport=False)
    (kept / f'{name}.png').write_bytes(base64.b64decode(shot['data']))


def _alt(page: HubPage, key: str, arrow: str) -> None:
    """Alt and an arrow on the row of this ticket, as the keyboard gives them."""
    page.do(f"""const one = document.querySelector('[data-key="{key}"]'); one.focus();
      one.dispatchEvent(new KeyboardEvent('keydown', {{ key: '{arrow}', altKey: true, bubbles: true }}));""")


def _open_tickets(store: Store, project: str) -> list[str]:
    return [row['key'] for row in tickets.board(store, OWNER, project) if row['state'] in OPEN]


@needs_chromium
def test_every_open_ticket_stands_once_in_the_group_of_its_reason(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    keys = board_data.fill(store, project)
    held = {row['key']: row['held'] for row in board.board(store, OWNER, project, drawn=True)}
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board', '.ways')
        page.do(SHOW_ALL)
        shown = page.js(ROWS)
    finally:
        page.close()
    where = dict(shown)
    open_keys = _open_tickets(store, project)
    counted = [key for key, _ in shown if key in open_keys]
    assert sorted(counted) == sorted(open_keys)  # each once: no key twice, none left out
    for key in keys['free'] + keys['after'] + keys['question'] + keys['still']:
        assert where[key] == held[key], (key, where[key], held[key])
    assert where[keys['both'][0]] == 'you'  # two reasons hold it, and it stands once, under the hub's first
    assert {where[key] for key in keys['way'] + keys['building']} == {'On its way'}
    assert {where[key] for key in keys['idea']} == {'Ideas'}


@needs_chromium
def test_a_ticket_on_its_way_shows_its_step_its_mark_and_where_it_came_back_from(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    keys = board_data.fill(store, project)
    ways = {row['key']: row['way'] for row in board.board(store, OWNER, project, drawn=True)}
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board', '.ways')
        said = page.js("""Object.fromEntries([...document.querySelectorAll('.ways a[data-key]')].map((a) =>
          [a.dataset.key, a.querySelector('.way').getAttribute('aria-label')]))""")
        names = page.js(
            "[...document.querySelector('.step-head .step-names').children].map((s) => s.textContent)"
        )
        full = page.js("[...document.querySelector('.step-head .step-names').children].map((s) => s.title)")
        order = page.js("[...document.querySelectorAll('.ways a[data-key]')].map((a) => a.dataset.key)")
    finally:
        page.close()
    assert names == ['Builder', 'check', 'Reviewer', 'Your yes', 'land']  # a command by its last word
    assert full == ['Builder', 'make check', 'Reviewer', 'Your yes', 'make land']
    working, reviewing, waiting_yes, sent_back = (
        keys['way'][1],
        keys['way'][2],
        keys['way'][3],
        keys['way'][7],
    )
    assert said[working] == 'At Builder, step 1 of 5, at work now.'
    assert said[reviewing] == 'At Reviewer, step 3 of 5, at work now.'
    assert said[waiting_yes].startswith(
        'At Your yes, step 4 of 5, waits for you.'
    )  # and why, as the hub says it
    assert 'Came back from Reviewer.' in said[sent_back], said[sent_back]
    assert [ways[key]['at'] for key in order] == sorted((ways[key]['at'] for key in order), reverse=True)


@needs_chromium
@pytest.mark.parametrize('steps', [2, 8])
def test_a_flow_of_two_steps_and_one_of_eight_have_their_own_way(
    tmp_path: Path, store: Store, project: str, address: str, chromium: Chromium, steps: int
) -> None:
    if steps == 2:
        phases = {
            'building': {'steps': [board_data.AGENT, board_data.command('make check')], 'back': 'building'}
        }
        states = [s for s in board_data.STATES if s['id'] not in ('built', 'landing')]
    else:
        states = board_data.STATES
        phases = {
            'building': {'steps': [board_data.AGENT, *map(board_data.command, ('make lint', 'make test'))],
                         'back': 'building'},
            'built': {'steps': [board_data.AGENT, board_data.command('make look')], 'back': 'building'},
            'landing': {'steps': [board_data.command(f'make {w}', 'fresh') for w in ('land', 'go', 'tell')],
                        'back': 'building'},
        }  # fmt: skip
    board_data.flow(store, project, states, phases)
    for n, (state, at) in enumerate([('building', 0), ('building', 1), (states[-3]['id'], 0)]):
        board_data.add(store, project, f'T-{n + 1}', state, phase_steps={'state': state, 'at': at})
    page = HubPage(chromium, address, store, 1440, 900, 'dark')
    try:
        page.open('/p/thing/board', '.ways')
        names = page.js(
            "[...document.querySelector('.step-head .step-names').children].map((s) => s.textContent)"
        )
        wide = page.js(
            "document.querySelector('.ways').scrollWidth <= document.querySelector('.ways').clientWidth"
        )
        _picture(page, f'board-flow-of-{steps}-1440-dark', tmp_path)
    finally:
        page.close()
    assert len(names) == steps
    assert wide


@needs_chromium
def test_the_walls_count_what_the_hub_counts(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.fill(store, project)
    week = {day['day']: day['n'] for day in history.wall(store, OWNER, project, 7)['days']}
    fortnight = history.wall(store, OWNER, project, 14)['days']
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board', '.done .day')
        on_board = page.js(
            "[...document.querySelectorAll('.done .day')].map((d) => d.getAttribute('aria-label'))"
        )
        page.do("document.querySelectorAll('.done .day')[5].click()")
        chosen = page.js("[...document.querySelectorAll('.done .done-row')].map((a) => a.textContent)")
        page.open('/p/thing/history', '.wall-of-days .day')
        in_history = page.js(
            "[...document.querySelectorAll('.wall-of-days .day')].map((d) => d.getAttribute('aria-label'))"
        )
    finally:
        page.close()
    assert [label.rsplit(': ', 1)[1] for label in on_board] == [f'{n} finished' for n in week.values()]
    assert [label.rsplit(': ', 1)[1] for label in in_history] == [f'{d["n"]} finished' for d in fortnight]
    assert len(in_history) == 14 and on_board[-1].startswith('Today')
    the_day = list(week.values())[5]
    assert len(chosen) == min(the_day, 5)


@needs_chromium
def test_a_ticket_is_dragged_and_moved_with_the_keys(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.flow(store, project)
    for n in range(1, 4):
        board_data.add(store, project, f'T-{n}', 'ready')
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board', '.next [data-key]')
        page.do(SHOW_ALL)
        # T-3 dragged onto T-1: it goes before it, in the same state.
        page.do("""const from = document.querySelector('[data-key="T-3"]');
          const to = document.querySelector('[data-key="T-1"]');
          const data = new DataTransfer();
          from.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: data }));
          await pause();
          const over = { bubbles: true, cancelable: true, dataTransfer: data };
          to.dispatchEvent(new DragEvent('dragover', over));
          await pause();
          to.dispatchEvent(new DragEvent('drop', over));
          from.dispatchEvent(new DragEvent('dragend', { bubbles: true, dataTransfer: data }));""")
        page.wait("document.querySelector('.next [data-key]').dataset.key === 'T-3'")
        dragged = [row['key'] for row in tickets.board(store, OWNER, project)]
        # With the keys: Alt and Down puts T-3 after T-1 again, Alt and Right moves T-2 on to Building.
        _alt(page, 'T-3', 'ArrowDown')
        page.wait("document.querySelector('.next [data-key]').dataset.key === 'T-1'")
        keyed = [row['key'] for row in tickets.board(store, OWNER, project)]
        focused = page.js('document.activeElement.dataset.key')
        _alt(page, 'T-2', 'ArrowRight')
        page.wait('!!document.querySelector(\'.on-its-way [data-key="T-2"]\')')
    finally:
        page.close()
    assert dragged[:3] == ['T-3', 'T-1', 'T-2']
    assert keyed[:3] == ['T-1', 'T-3', 'T-2'] and focused == 'T-3'
    assert tickets.get(store, project, 'T-2')['state'] == 'building'


@needs_chromium
def test_a_filter_that_is_on_says_so(store: Store, project: str, address: str, chromium: Chromium) -> None:
    board_data.flow(store, project)
    for n in range(1, 4):
        board_data.add(store, project, f'T-{n}', 'ready', type='bug' if n == 2 else 'story')
    page = HubPage(chromium, address, store, 1000, 800)
    try:
        page.open('/p/thing/board', '.filter-word')
        before = page.js("document.querySelector('.filter-word').textContent")
        page.do("document.querySelector('.filter-word').click()")
        page.do("type(field('Type'), 'bug')")
        page.do("document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))")
        page.do(SHOW_ALL)
        word = page.js("document.querySelector('.filter-word').textContent")
        rows = page.js("[...document.querySelectorAll('.tiers [data-key]')].map((a) => a.dataset.key)")
        page.reload()
        page.wait("document.querySelector('.filter-word')")
        kept = page.js("document.querySelector('.filter-word').textContent")
        page.do("document.querySelector('.filter .clear').click()")
        after = page.js("document.querySelector('.filter-word').textContent")
    finally:
        page.close()
    assert before == 'Filter' and after == 'Filter'
    assert word == kept == 'Filter: Bug'
    assert rows == ['T-2']


LOOKS = [(w, h, theme) for w, h in ((1440, 900), (1000, 800), (390, 844)) for theme in ('light', 'dark')]


@needs_chromium
@pytest.mark.parametrize('width,height,theme', LOOKS)
@pytest.mark.parametrize('full', [False, True])
def test_the_pictures_of_an_empty_board_and_a_full_one(
    tmp_path: Path, store: Store, project: str, address: str, chromium: Chromium,
    width: int, height: int, theme: str, full: bool,
) -> None:  # fmt: skip
    if full:
        board_data.fill(store, project)
    else:
        board_data.flow(store, project)
    page = HubPage(chromium, address, store, width, height, theme)
    try:
        page.open('/p/thing/board', '.ways' if full else '.tiers .empty')
        page.settle(300)
        name = f'board-{"full" if full else "empty"}-{width}-{theme}'
        _picture(page, name, tmp_path)
        cut = page.js("""(() => { const s = document.querySelector('.board-scroll');
          return s.scrollWidth - s.clientWidth; })()""")
        if full and width == 390:
            page.do("document.querySelector('.board-scroll').scrollTo(0, 900)")
            _picture(page, f'{name}-further', tmp_path)
        if full and width == 1440:
            page.open('/p/thing/history', '.wall-of-days .day')
            page.settle(300)
            _picture(page, f'history-{width}-{theme}', tmp_path)
    finally:
        page.close()
    assert cut <= 0, f'the board is {cut} pixels wider than its panel'
