"""The page of a ticket as it is drawn (KAI-392), on a hub that runs: its way through the steps is the line of
the board, for a ticket in each state, for one that was sent back, and for a flow with other steps; the
question that waits for the owner stands under it and Answer opens its card; everything the page showed
before is still reachable; an edit of all fields survives leaving the page. No step name touches the next
one, on the board or on a ticket. History has no more room above its wall than other pages above their first
line. And the pictures of a short and a very long ticket, at three widths, light and dark: with
KAIROS_PICTURES set they are kept in that folder."""

import base64
import os
import time
from pathlib import Path

import board_data
import pytest
from chrome import Chromium
from frame_data import machine, session
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import asks, tickets, tickets_write
from kairos.store import Store
from kairos.who import OWNER, Who

pytestmark = needs_chromium
LINE = "document.querySelector('.line-of .way').getAttribute('aria-label')"
NAMES = "[...document.querySelector('.line-of .step-names').children].map((s) => s.textContent)"
SENTENCE = "document.querySelector('.line-of > p')?.textContent || ''"
TEXT = "document.querySelector('.ticket').innerText"
BUILDER = Who('agent', 'builder', 'thing', 'over')


def _picture(page: HubPage, name: str, folder: Path) -> None:
    kept = Path(os.environ.get('KAIROS_PICTURES') or folder)
    kept.mkdir(parents=True, exist_ok=True)
    shot = page.send('Page.captureScreenshot', format='png', captureBeyondViewport=False)
    (kept / f'{name}.png').write_bytes(base64.b64decode(shot['data']))


def _ticket(store: Store, project: str, key: str, state: str, at: int = 0, **more: object) -> None:
    board_data.add(store, project, key, state, phase_steps={'state': state, 'at': at}, **more)


def _sent_back(store: Store, project: str, key: str, times: int) -> None:
    for n in range(times):
        store.add(
            'results', session=f'r-{key}-{n}', project=project, ticket=key, role='reviewer', state='built',
            outcome='failed', summary='No.', report='', at=time.time() - 3600 * (n + 1),
        )  # fmt: skip


def _check(store: Store, project: str, key: str, n: int, outcome: str) -> None:
    result = {'outcome': outcome, 'sentence': 'It ended.', 'output': '', 'commit': ''}
    payload = {'project': project, 'ticket': key, 'state': 'building', 'step': 1, 'command': 'make check',
               'ref': '', 'result': result}  # fmt: skip
    at = time.time() - 3600 + n
    store.add('jobs', id=f'c-{key}-{n}', machine='box', kind='command', payload=payload, state='failed',
              created=at, taken=at, finished=at)  # fmt: skip


def test_the_line_is_right_for_a_ticket_in_each_state_and_the_same_as_on_the_board(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.flow(store, project)
    machine(store, 'box', 'Box', 'server', on=True)
    for key, state, at in (
        ('T-1', 'idea', 0), ('T-2', 'ready', 0), ('T-3', 'ready', 0), ('T-4', 'building', 0),
        ('T-5', 'building', 1), ('T-6', 'built', 0), ('T-7', 'built', 1), ('T-8', 'landing', 0),
        ('T-9', 'done', 0), ('T-10', 'dropped', 0),
    ):  # fmt: skip
        _ticket(store, project, key, state, at)
    session(store, project, 's-4', 'T-4', 'box')
    asks.add(store, BUILDER, project, 'Blue or green?', ticket='T-3')
    page = HubPage(chromium, address, store, 1440, 900)
    said, names, stones, behind = {}, [], {}, {}
    try:
        page.open('/p/thing/board', '.ways')
        on_board = page.js("""Object.fromEntries([...document.querySelectorAll('.ways a[data-key]')]
          .map((a) => [a.dataset.key, a.querySelector('.way').getAttribute('aria-label')]))""")
        for n in range(1, 11):
            page.go(f'/p/thing/board/T-{n}', '.line-of')
            page.wait(f"document.querySelector('.what h1')?.textContent.endsWith('({n})')")
            said[f'T-{n}'] = page.js(LINE)
            stones[f'T-{n}'] = page.js(
                "[...document.querySelectorAll('.line-of .stone')].map((s) => s.className)"
            )
            behind[f'T-{n}'] = page.js("document.querySelector('.line-of .behind')?.style.width || ''")
            names = page.js(NAMES)
    finally:
        page.close()
    assert names == ['Builder', 'check', 'Reviewer', 'Your yes', 'land']
    assert said['T-1'] == 'Not on its way.' and stones['T-1'] == []
    assert said['T-2'].startswith('Not on its way yet, can start now.') and 'can' in stones['T-2'][0]
    assert said['T-3'].startswith('Not on its way yet, waits for you.') and 'you' in stones['T-3'][0]
    assert said['T-4'] == 'At Builder, step 1 of 5, at work now.'
    assert said['T-5'].startswith('At make check, step 2 of 5')
    assert said['T-6'].startswith('At Reviewer, step 3 of 5')
    assert said['T-7'].startswith('At Your yes, step 4 of 5, waits for you.')
    assert said['T-8'].startswith('At make land, step 5 of 5')
    assert said['T-9'] == 'Went through all 5 steps.' and behind['T-9'] == '100%'
    assert said['T-10'] == 'Not on its way.' and stones['T-10'] == []
    for key in ('T-4', 'T-5', 'T-6', 'T-7', 'T-8'):
        assert said[key] == on_board[key], key


def test_a_ticket_sent_back_says_so_and_how_many_wait_behind_it(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.flow(store, project)
    _ticket(store, project, 'T-1', 'building', 1)
    _sent_back(store, project, 'T-1', 1)
    _ticket(store, project, 'T-2', 'building', 0)
    _sent_back(store, project, 'T-2', 2)
    for n in range(3, 9):
        board_data.add(store, project, f'T-{n}', 'ready', blocked_by=['T-1'])
    _ticket(store, project, 'T-9', 'building', 0)
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board/T-1', '.line-of')
        once = page.js(SENTENCE)
        label = page.js(LINE)
        back = page.js("""(() => {
          const way = document.querySelector('.line-of .way').getBoundingClientRect();
          return [...document.querySelectorAll('.line-of .back')].map((b) => {
            const r = b.getBoundingClientRect();
            return ((r.left + r.right) / 2 - way.left) / way.width; }); })()""")
        frees = page.js(TEXT)
        page.go('/p/thing/board/T-2', '.line-of')
        page.wait("document.querySelector('.what h1')?.textContent.endsWith('(2)')")
        twice = page.js(SENTENCE)
        page.go('/p/thing/board/T-9', '.line-of')
        page.wait("document.querySelector('.what h1')?.textContent.endsWith('(9)')")
        never = page.js(SENTENCE)
    finally:
        page.close()
    assert once == 'Came back from Reviewer once. Six tickets wait behind it.'
    assert 'Came back from Reviewer.' in label
    assert len(back) == 1 and abs(back[0] - 0.5) < 0.02  # at the middle of the third of five steps
    assert 'Frees\n6 tickets' in frees
    assert twice == 'Came back from Reviewer twice.'
    assert 'Came back' not in never


def test_a_run_that_could_not_run_sent_nothing_back_and_a_dropped_ticket_waits_for_nothing(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.flow(store, project)
    _ticket(store, project, 'T-1', 'building', 0)
    for n, outcome in enumerate(('could not run', 'failed', 'could not run')):
        _check(store, project, 'T-1', n, outcome)
    _ticket(store, project, 'T-2', 'building', 0)
    _check(store, project, 'T-2', 0, 'could not run')
    store.add('results', session='r-2', project=project, ticket='T-2', role='reviewer', state='built',
              outcome='could_not_run', summary='', report='', at=time.time())  # fmt: skip
    board_data.add(store, project, 'T-3', 'ready', blocked_by=['T-1'])
    board_data.add(store, project, 'T-4', 'dropped', blocked_by=['T-1'])
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board/T-1', '.line-of')
        once, label, text = page.js(SENTENCE), page.js(LINE), page.js(TEXT)
        page.go('/p/thing/board/T-2', '.line-of')
        page.wait("document.querySelector('.what h1')?.textContent.endsWith('(2)')")
        never, clean = page.js(SENTENCE), page.js(LINE)
    finally:
        page.close()
    assert once == 'Came back from make check once. One ticket waits behind it.'
    assert 'Came back from make check.' in label
    assert 'Frees\n1 ticket\n' in text
    assert 'Came back' not in never
    assert 'Came back' not in clean


@pytest.mark.parametrize('steps', [2, 8])
def test_a_flow_with_other_steps_has_its_own_line(
    store: Store, project: str, address: str, chromium: Chromium, steps: int
) -> None:
    states, phases = _flow_of(steps)
    board_data.flow(store, project, states, phases)
    state, at, step = (
        ('building', 1, 'At make check, step 2 of 2')
        if steps == 2
        else ('landing', 0, 'At make land, step 6 of 8')
    )
    _ticket(store, project, 'T-1', state, at)
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board/T-1', '.line-of')
        names = page.js(NAMES)
        label = page.js(LINE)
    finally:
        page.close()
    assert len(names) == steps
    assert label.startswith(step), label


def _flow_of(steps: int) -> tuple[list[dict], dict]:
    if steps == 2:
        phases = {
            'building': {'steps': [board_data.AGENT, board_data.command('make check')], 'back': 'building'}
        }
        return [s for s in board_data.STATES if s['id'] not in ('built', 'landing')], phases
    if steps == 5:
        return board_data.STATES, board_data.PHASES
    return board_data.STATES, {
        'building': {'steps': [board_data.AGENT, *map(board_data.command, ('make lint', 'make test'))],
                     'back': 'building'},
        'built': {'steps': [board_data.AGENT, board_data.command('make look')], 'back': 'building'},
        'landing': {'steps': [board_data.command(f'make {w}', 'fresh') for w in ('land', 'go', 'tell')],
                    'back': 'building'},
    }  # fmt: skip


def _rich(store: Store, project: str, events: int = 30) -> None:
    """A ticket with everything a ticket can show: facts, a session at work, a branch, results, and much that
    happened. T-2 and T-3 wait for it; T-4 is what it waits for."""
    board_data.flow(store, project)
    machine(store, 'box', 'Box', 'server', on=True)
    board_data.add(store, project, 'T-4', 'ready')
    _ticket(store, project, 'T-1', 'building', 0, area='web', milestone='M3', priority=1, branch='story/T-1',
            look=1, body='The text of it.', done_when='It works on a phone.')  # fmt: skip
    for key in ('T-2', 'T-3'):
        board_data.add(store, project, key, 'ready', blocked_by=['T-1'])
    tickets_write.edit(store, OWNER, project, 'T-1', blocked_by=['T-4'])
    session(store, project, 's-1', 'T-1', 'box', branch='story/T-1')
    _sent_back(store, project, 'T-1', 1)
    for n in range(events):
        tickets_write.comment(store, OWNER, project, 'T-1', f'Remark number {n}')


def test_everything_the_page_of_a_ticket_showed_is_still_reachable(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    _rich(store, project)
    every = len(tickets.full(store, OWNER, project, 'T-1')['activity'])
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board/T-1', '.line-of')
        first = page.js(TEXT)
        shown = page.js("document.querySelectorAll('.when-what').length")
        earlier = page.js("document.querySelector('.happened .earlier').textContent")
        page.do("document.querySelector('.happened .earlier').click();")
        all_of_it = page.js("document.querySelectorAll('.when-what').length")
        page.do("document.querySelector('.more-word').click();")
        more = page.js(TEXT)
        page_has_phases = page.js("!!document.querySelector('.more-about .phases .round')")
        page.do("button('Edit').click();")
        fields = page.js(
            "[...document.querySelectorAll('.sheet .form .lab > span')].map((s) => s.textContent)"
        )
        has_comment = page.js('!!document.querySelector(\'[aria-label="Comment"]\')')
    finally:
        page.close()
    for word in (
        'The text of it.', 'Done when', 'It works on a phone.', 'What happened', 'Ticket\nT-1',
        'Priority\nFirst', 'Area\nweb', 'Milestone\nM3', 'Frees\n2 tickets', 'Works on it\nBuilder, on Box',
        'Cannot start before these close: T-4', 'More about it',
    ):  # fmt: skip
        assert word in first, word
    assert shown == 4 and earlier == f'{every - 4} earlier' and all_of_it == every
    for word in (
        'State\nBuilding', 'Type\nStory', 'For\n', 'Owner’s look\nNeeded', 'Waits for\nT-4', 'Branch',
        'story/T-1', 'Where the time went', 'Sessions', 'Reviewer',
    ):  # fmt: skip
        assert word in more, word
    assert page_has_phases
    assert fields == [
        'Title', 'Text, in Markdown', 'Done when', 'Type', 'Priority', 'Area', 'Milestone', 'State', 'For',
        'Owner’s look', 'Waits for',
    ]  # fmt: skip
    assert has_comment is False  # while editing, only the edit stands


def test_an_edit_of_every_field_survives_leaving_the_page_and_is_saved_at_once(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.flow(store, project)
    _ticket(store, project, 'T-1', 'ready', 0, body='Old words')
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board/T-1', '.line-of')
        page.do("""button('Edit').click(); await pause();
          type(field('Text, in Markdown'), 'New words'); await pause();
          type(field('Priority'), '1'); await pause();
          type(field('Area'), 'kitchen'); await pause();
          type(field('Owner’s look'), 'yes'); await pause();
          type(field('State'), 'building');""")
        page.go('/p/thing/docs', '.tree')
        page.go('/p/thing/board/T-1', '.sheet .form')
        kept = page.js("""['Text, in Markdown', 'Priority', 'Area', 'Owner’s look', 'State']
          .map((name) => field(name).value)""")
        unsaved = tickets.get(store, project, 'T-1')
        page.do("button('Save').click();")
        page.wait("document.querySelector('.line-of')")
    finally:
        page.close()
    assert kept == ['New words', '1', 'kitchen', 'yes', 'building']
    assert (unsaved['body'], unsaved['priority']) == ('Old words', 3)
    now = tickets.get(store, project, 'T-1')
    assert (now['body'], now['priority'], now['area'], now['look'], now['state']) == (
        'New words', 1, 'kitchen', 1, 'building',
    )  # fmt: skip


def test_the_question_that_waits_stands_under_the_line_and_answer_opens_its_card(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    board_data.flow(store, project)
    board_data.add(store, project, 'T-1', 'ready')
    board_data.add(store, project, 'T-2', 'ready', blocked_by=['T-1'])
    asked = asks.add(store, BUILDER, project, 'May the card look like this?', ticket='T-1')
    page = HubPage(chromium, address, store, 1440, 900)
    try:
        page.open('/p/thing/board/T-1', '.waits-here')
        order = page.js(
            """[...document.querySelector('.what').children].map((c) => c.className.split(' ')[0])"""
        )
        card = page.js("document.querySelector('.waits-here').innerText")
        page.do("button('Answer').click();")
        page.wait(f'document.querySelector(\'article.ask[data-ask="{asked["id"]}"]\')')
        shown = page.js(f"""(() => {{
          const r = document.querySelector('article.ask[data-ask="{asked['id']}"]').getBoundingClientRect();
          return r.top >= 0 && r.top < innerHeight; }})()""")
    finally:
        page.close()
    assert order.index('line-of') + 1 == order.index('waits-here')
    assert 'May the card look like this?' in card and 'One ticket waits for it.' in card
    assert shown


# Each two names that stand side by side, and the room between what can be seen of them: the text, cut where
# its box ends. It is measured in the page, as drawn.
ROOM = """(() => { const out = [];
  for (const names of document.querySelectorAll('.step-names')) {
    if (!names.offsetParent) continue;
    const seen = [...names.children].map((s) => { const r = document.createRange(); r.selectNodeContents(s);
      const text = r.getBoundingClientRect(), box = s.getBoundingClientRect();
      return [Math.max(text.left, box.left), Math.min(text.right, box.right), s.textContent, text.top]; });
    for (let i = 1; i < seen.length; i++) out.push([seen[i - 1][2], seen[i][2], seen[i][0] - seen[i - 1][1],
      Math.abs(seen[i][3] - seen[i - 1][3])]);
  }
  return out; })()"""
CLOSEST = 4  # pixels between two names at the least


@pytest.mark.parametrize('steps', [5, 8])
@pytest.mark.parametrize('width,height', [(1440, 900), (1000, 800), (390, 844)])
def test_no_step_name_touches_the_next_on_the_board_or_on_a_ticket(
    store: Store, project: str, address: str, chromium: Chromium, steps: int, width: int, height: int
) -> None:
    states, phases = _flow_of(steps)
    board_data.flow(store, project, states, phases)
    _ticket(store, project, 'T-1', 'building', 0)
    page = HubPage(chromium, address, store, width, height)
    try:
        page.open('/p/thing/board', '.ways')
        board = page.js(ROOM)
        page.go('/p/thing/board/T-1', '.line-of')
        ticket = page.js(ROOM)
    finally:
        page.close()
    assert len(board) == steps - 1 and len(ticket) == steps - 1
    for one, two, room, _ in board + ticket:
        assert room >= CLOSEST, (one, two, room)


# How far below the top of the panel the first thing on it stands: the stones of the wall on History, the
# first line elsewhere. On a phone the word of the subpages stands above it, and the room is counted from
# there.
FIRST = """((selector) => { const panel = document.querySelector('.main .panel.grow').getBoundingClientRect();
  const head = [...document.querySelectorAll('.main .panel.grow .head.phone-only')]
    .find((e) => e.offsetParent);
  const from = head ? head.getBoundingClientRect().bottom : panel.top;
  const tops = [...document.querySelectorAll(selector)].filter((e) => e.offsetParent)
    .map((e) => e.getBoundingClientRect().top);
  return Math.min(...tops) - from; })"""


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_history_has_no_more_room_above_its_wall_than_other_pages_above_their_first_line(
    store: Store, project: str, address: str, chromium: Chromium, width: int, height: int
) -> None:
    board_data.flow(store, project)
    board_data.finished(store, project, [0, 1, 0, 2, 0, 0, 1])  # a quiet week: low walls
    board_data.add(store, project, 'T-1', 'ready')
    page = HubPage(chromium, address, store, width, height)
    try:
        page.open('/p/thing/history', '.wall-of-days .day')
        history = page.js(f"{FIRST}('.wall-of-days .stone, .wall-of-days .day .name')")
        page.go('/p/thing/board/T-1', '.line-of')
        ticket = page.js(f"{FIRST}('.ticket .back-to')")
        page.go('/p/thing/docs', '.tree')
        docs = page.js(f"{FIRST}('.split > nav a, .split > nav button, .choose')")
    finally:
        page.close()
    assert history <= max(ticket, docs) + 2, (history, ticket, docs)


LOOKS = [(w, h, theme) for w, h in ((1440, 900), (1000, 800), (390, 844)) for theme in ('light', 'dark')]
LONG = [
    f'{board_data.title(n)}. It keeps going, in plain words, about what the member does and sees.'
    for n in range(14)
]


@pytest.mark.parametrize('width,height,theme', LOOKS)
@pytest.mark.parametrize('long', [False, True])
def test_the_pictures_of_a_short_ticket_and_a_very_long_one(
    tmp_path: Path, store: Store, project: str, address: str, chromium: Chromium,
    width: int, height: int, theme: str, long: bool,
) -> None:  # fmt: skip
    board_data.flow(store, project)
    if long:
        _rich(store, project, 40)
        tickets_write.edit(
            store, OWNER, project, 'T-1', title=f'{board_data.title(1)}, and {board_data.title(3).lower()}',
            body='\n\n'.join(' '.join(LONG[i : i + 4]) for i in range(0, len(LONG), 4)),
            done_when=' '.join(LONG[:3]),
        )  # fmt: skip
        for n in range(5, 11):
            board_data.add(store, project, f'T-{n}', 'ready', blocked_by=['T-1'])
        asks.add(store, BUILDER, project, 'May the card look like this, with the photo above the words?',
                 ticket='T-1')  # fmt: skip
    else:
        _ticket(store, project, 'T-1', 'ready', 0, body='A short text.', done_when='It is there.')
    page = HubPage(chromium, address, store, width, height, theme)
    try:
        page.open('/p/thing/board/T-1', '.line-of')
        page.settle(300)
        name = f'ticket-{"long" if long else "short"}-{width}-{theme}'
        _picture(page, name, tmp_path)
        wide = page.js("""(() => { const s = document.querySelector('.ticket > .scroll');
          return s.scrollWidth - s.clientWidth; })()""")
        if long and width == 390:
            page.do("document.querySelector('.ticket > .scroll').scrollTo(0, 99999)")
            _picture(page, f'{name}-end', tmp_path)
    finally:
        page.close()
    assert wide <= 0, f'the ticket is {wide} pixels wider than its panel'
