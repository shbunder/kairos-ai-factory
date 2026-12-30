"""Kairos's field does what the buttons do (KAI-395): both read the one list of web/js/acts.js, so each act
has the same name, goes to the hub in the same way and is refused in the same cases. What stops or changes
something asks once more, Enter alone never does it, and who may not do a thing does not see it."""

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from chrome import Chromium, needs_chromium
from conftest import until
from frame_data import fill, session
from hub_page import HubPage
from test_page_repairs import _node

from kairos import crew, shares
from kairos.door import Door
from kairos.store import Store
from kairos.who import OWNER, signed_in

WEB = Path(__file__).parents[1] / 'src' / 'kairos' / 'web' / 'js'
SIZES = {1440: 900, 390: 844}
type Opens = Callable[..., HubPage]

# What the page sends to change something is kept, and refused in the hub's place, so that a button and the
# field can both be tried on the same factory. Only once the test sets `refuse`: before that all goes through.
WATCH = """
(() => {
  const real = window.fetch;
  window.wrote = () => JSON.parse(sessionStorage.getItem('wrote') || '[]');
  window.fetch = (to, how = {}) => {
    if (!how.method || how.method === 'GET' || !sessionStorage.getItem('refuse')) return real(to, how);
    const one = [how.method, String(to), how.body ? JSON.parse(how.body) : null];
    sessionStorage.setItem('wrote', JSON.stringify([...wrote(), one]));
    return Promise.resolve(new Response(JSON.stringify({ said: 'The hub says no.' }), { status: 409 }));
  };
  window.confirm = () => true;
})();
"""


@pytest.fixture
def page(chromium: Chromium, address: str, store: Store) -> Iterator[Opens]:
    made: list[HubPage] = []

    def make(width: int = 1440, touch: bool = False) -> HubPage:
        one = HubPage(chromium, address, store, width, SIZES[width], 'dark', first=WATCH)
        made.append(one)
        if touch:
            one.send('Emulation.setTouchEmulationEnabled', enabled=True)
        return one

    yield make
    for one in made:
        one.close()


@pytest.fixture
def looks(store: Store, project: str) -> dict[str, str]:
    """The made-up factory, with a session that failed for a cause that passes."""
    made = fill(store, project)
    session(store, project, 's-9', 'T-8', 'box', state='failed', failed_for='machine', updated=9e9,
            waiting='Its machine lost its notes.')  # fmt: skip
    store.set('tickets', {'project': project, 'key': 'T-8'}, session=None)
    base = f'/p/{project}'
    return {**made, 'failed': f'{base}/sessions/s-9', 'free': f'{base}/board/T-8'}


CODES = {'Tab': 9, 'Enter': 13, 'Escape': 27, 'ArrowDown': 40, 'ArrowUp': 38, 'ArrowLeft': 37}


def press(one: HubPage, key: str, **more: Any) -> None:
    text = '\r' if key == 'Enter' else ''
    for kind in ('keyDown', 'keyUp'):
        one.send('Input.dispatchKeyEvent', type=kind, key=key, code=key, windowsVirtualKeyCode=CODES[key],
                 text=text if kind == 'keyDown' else '', **more)  # fmt: skip


def opened(one: HubPage) -> None:
    if not one.js("!!document.querySelector('.sheet-of')"):
        one.do("document.querySelector('.field-of').click();")
    one.wait("document.querySelector('.asked input')")


def find(one: HubPage, words: str, group: str = 'Do') -> list[str]:
    opened(one)
    one.do(f"type(document.querySelector('.asked input'), {json.dumps(words)});")
    one.settle(200)
    return rows(one, group)


def rows(one: HubPage, group: str = 'Do') -> list[str]:
    of = f'#found [aria-label={json.dumps(group)}] li .title'
    return one.js(f'[...document.querySelectorAll({json.dumps(of)})].map((e) => e.textContent)')


def do_it(one: HubPage, title: str, yes: str = '') -> None:
    """Does this from the field: found by its name, chosen with Enter, and `yes` pressed where it asks."""
    assert find(one, title)[0] == title
    press(one, 'Enter')
    one.settle()
    if yes:
        one.wait("document.querySelector('.sure')")
        one.settle(450)  # a press that comes at once was meant for the row
        one.do(f'button({json.dumps(yes)}).click();')
    one.settle()


def start(one: HubPage, path: str, refuse: bool = True) -> None:
    one.open(path, '.panel')
    one.do(f"sessionStorage.clear(); if ({json.dumps(refuse)}) sessionStorage.setItem('refuse', '1');")
    one.settle(150)


# --- each does the same as its button ---

ROW = "document.querySelector('.proj[aria-label=Thing] .who-is').click(); await pause();"
# Where the button is, what is done there before it is pressed, its `data-does`, the name in the field, the
# word that does it, and what the hub is asked.
SENDS = [
    ('session', '', 'stop', 'Stop the builder on T-6', 'Stop it', ['POST', '/api/sessions/s-1/stop', None]),
    ('failed', '', 'again', 'Try the builder on T-8 again', 'Try again',
     ['POST', '/api/sessions/s-9/retry', None]),
    ('home', ROW, 'pause', 'Pause Thing', 'Pause it',
     ['PUT', '/api/shares', {'shares': {'orchard': 100, 'thing': 0}}]),
    ('home', ROW, 'resume', 'Resume Thing', 'Resume it',
     ['PUT', '/api/shares', {'shares': {'orchard': 50, 'thing': 50}}]),
    ('own-page', '', 'remove_page', 'Remove the page Before and after', 'Remove it',
     ['DELETE', '/api/projects/thing/screens/page-1', None]),
    ('settings', '', 'out', 'Sign out on this device', 'Sign out', ['POST', '/api/sign-out', None]),
]  # fmt: skip


@needs_chromium
@pytest.mark.parametrize(('where', 'before', 'id', 'title', 'yes', 'asks'), SENDS, ids=[s[2] for s in SENDS])
def test_what_asks_the_hub_asks_it_the_same_as_its_button_and_says_the_same_when_refused(
    page: Opens, store: Store, looks: dict[str, str], where: str, before: str, id: str, title: str, yes: str,
    asks: list[Any],
) -> None:  # fmt: skip
    if id == 'resume':
        shares.give(store, 'thing', 0)
    one = page()
    start(one, looks[where])
    one.js(f"setTimeout(async () => {{ {before} document.querySelector('[data-does={id}]').click(); }}); 0")
    wrote = f'JSON.stringify(wrote()) === JSON.stringify({json.dumps([asks])})'
    one.wait(wrote)
    said = "document.querySelector('.toast')?.textContent"
    if id != 'out':  # signing out loads the page again
        one.wait(f"{said} === 'The hub says no.'")
    start(one, looks[where])
    do_it(one, title)
    one.settle(450)
    one.js(f'setTimeout(() => button({json.dumps(yes)}).click()); 0')
    one.wait(wrote)
    if id != 'out':
        one.wait(f"{said} === 'The hub says no.'")


@needs_chromium
def test_do_first_is_the_priority_of_the_ticket(page: Opens, looks: dict[str, str]) -> None:
    one = page()
    start(one, looks['ticket'])
    one.do("document.querySelector('[data-does=edit]').click();")
    one.do("type(field('Priority'), '1');")
    one.do("button('Save').click();")
    until(lambda: one.js('wrote()'))
    by_hand = one.js('wrote()')
    assert by_hand[0][:2] == ['PATCH', '/api/projects/thing/tickets/T-6'] and by_hand[0][2]['priority'] == 1
    start(one, looks['ticket'])
    do_it(one, 'Do T-6 first', 'Do it first')
    until(lambda: one.js('wrote()') == by_hand)


# Where the button is, what it opens as the page shows it, and its name in the field on another page.
SHOWN = "document.querySelector('.dialog')?.getAttribute('aria-label') || document.querySelector('{}')"
OPENS = [
    ('free', 'start', 'Start an agent on T-8', '', "document.querySelector('.dialog')?.ariaLabel"),
    ('free', 'edit', 'Edit T-8', '', "document.querySelector('.ticket .form input')?.value"),
    ('board', 'ticket', 'New ticket', 'history', "document.querySelector('.new-ticket h1')?.textContent"),
    ('links', 'link', 'Add a link', 'history', "document.querySelector('.dialog')?.ariaLabel"),
    ('home', 'project', 'Add a project', 'board', "document.querySelector('.dialog')?.ariaLabel"),
    ('settings', 'computer', 'Connect a computer', 'board', "document.querySelector('.dialog')?.ariaLabel"),
    ('people', 'invite', 'Invite somebody', 'home', "document.querySelector('.dialog')?.ariaLabel"),
    ('claude-code', 'key', 'Make a key', 'home', "document.querySelector('.dialog')?.ariaLabel"),
]


@needs_chromium
@pytest.mark.parametrize(('where', 'id', 'title', 'away', 'shows'), OPENS, ids=[o[1] for o in OPENS])
def test_what_opens_something_opens_the_same_as_its_button_from_any_page(
    page: Opens, looks: dict[str, str], where: str, id: str, title: str, away: str, shows: str
) -> None:
    one = page()
    start(one, looks[where])
    assert not one.js(shows)
    one.do(f"document.querySelector('[data-does={id}]').click();")
    one.wait(shows)
    there = [one.js(shows), one.js('location.pathname')]
    start(one, looks[away or where])
    do_it(one, title)
    one.wait(shows)
    assert [one.js(shows), one.js('location.pathname')] == there
    assert one.js("document.querySelector('.sheet-of')") is None
    one.wait("document.activeElement.closest('.dialog, .new-ticket, .ticket')")  # the keyboard goes along
    assert one.js('wrote()') == []


@needs_chromium
def test_the_questions_the_flow_and_the_talk_open_from_the_field(page: Opens, looks: dict[str, str]) -> None:
    one = page()
    start(one, looks['board'])
    assert find(one, '')[0] == 'Answer the two questions'  # the first row, on every page
    assert one.js("document.querySelector('#found li .title').classList.contains('c-bronze')")
    press(one, 'Enter')
    one.wait("location.pathname === '/' && document.activeElement.matches('article.ask')")
    start(one, looks['history'])
    do_it(one, 'Open the flow')
    assert one.js('location.pathname') == looks['project-flow']
    do_it(one, 'Talk with the orchestrator')
    one.wait("document.querySelector('.side')")
    assert find(one, 'talk') == []  # it is open already


@needs_chromium
def test_questions_of_one_project_open_on_the_page_you_are_on(
    page: Opens, store: Store, looks: dict[str, str]
) -> None:
    store.run("UPDATE asks SET answered = 1, answer = 'Yes', told = 1 WHERE project = 'orchard'")
    one = page()
    start(one, looks['history'])
    do_it(one, 'Answer the question')
    one.wait("document.activeElement.matches('article.ask')")
    assert one.js('location.pathname') == looks['history']


@pytest.mark.parametrize(
    ('kinds', 'words'),
    [
        (['question'], 'Answer the question'),
        (['question'] * 3, 'Answer the three questions'),
        (['permission'], 'Answer the permission'),
        (['question', 'permission'], 'Answer the two things that wait for you'),
    ],
)
def test_the_first_row_says_how_many_questions_wait(kinds: list[str], words: str) -> None:
    asks = json.dumps([{'kind': kind} for kind in kinds])
    assert _node('face.js', f'm.answerWords({asks})') == words


# --- the hub takes it ---


@needs_chromium
def test_from_the_field_a_session_stops_and_a_project_pauses_with_no_machine_on(
    page: Opens, store: Store, project: str, looks: dict[str, str]
) -> None:
    store.run('UPDATE machines SET seen = 1')
    one = page()
    start(one, looks['board'], refuse=False)
    assert find(one, 'oven', 'Found') == ['Oven plan', 'The oven', 'T-3 Show the oven on the map']
    do_it(one, 'Stop the builder on T-6', 'Stop it')
    until(lambda: store.one("SELECT 1 FROM jobs WHERE session = 's-1' AND kind = 'stop'"))
    one.wait("document.querySelector('.toast')?.textContent === 'Stopping the builder on T-6'")
    do_it(one, 'Pause Thing', 'Pause it')
    until(lambda: shares.of(store)[project] == 0)
    one.wait("document.querySelector('.toast')?.textContent === 'Thing is paused'")
    assert find(one, 'pause') == []  # the only other one keeps working
    do_it(one, 'Resume Thing', 'Resume it')
    until(lambda: shares.of(store)[project] == 50)
    do_it(one, 'New ticket')
    one.do("type(document.querySelector('.new-ticket input'), 'From the field');")
    one.do("button('Add it').click();")
    until(lambda: store.one("SELECT 1 FROM tickets WHERE title = 'From the field'"))


# --- Enter alone, and what it says first ---


@needs_chromium
@pytest.mark.parametrize('where', ['session', 'failed', 'ticket', 'own-page', 'settings', 'board', 'home'])
def test_enter_alone_never_stops_or_changes_anything(page: Opens, looks: dict[str, str], where: str) -> None:
    one = page()
    start(one, looks[where])
    asked = 0
    for title in find(one, '>'):
        find(one, title)
        press(one, 'Enter')
        if not one.js("!!document.querySelector('.sure')"):  # it opens something, which changes nothing
            start(one, looks[where])
            continue
        asked += 1
        assert one.js("document.querySelector('.sure h2').textContent") == title
        assert len(one.js("document.querySelector('.sure p').textContent")) > 20
        assert one.js("document.activeElement.textContent === 'Leave it'"), title
        press(one, 'Enter', autoRepeat=True)
        press(one, 'Enter')
        one.settle()
        assert not one.js("!!document.querySelector('.sure:focus-within .main-act:focus')")
        press(one, 'Escape')
        one.settle()
        assert one.js('wrote()') == [], title
    assert asked


@needs_chromium
def test_what_it_asks_says_what_happens_to_the_work_and_leaving_it_brings_the_words_back(
    page: Opens, looks: dict[str, str]
) -> None:
    one = page()
    start(one, looks['ticket'])
    assert find(one, 'stop')[0] == 'Stop the builder on T-6'
    assert one.js("document.querySelector('#found li .what').textContent") == '50 min at work'
    press(one, 'Enter')
    said = one.js("document.querySelector('.sure p').textContent")
    assert said.startswith('What it committed stays on its branch. T-6 stays where it is')
    assert 'you or the orchestrator start the next one' in said
    assert one.js("document.querySelector('.sure').getAttribute('aria-describedby')") == 'sure-says'
    press(one, 'Enter')  # Leave it
    one.wait("document.activeElement.matches('.asked input')")
    assert one.js("document.querySelector('.asked input').value") == 'stop'
    press(one, 'Enter')
    one.settle(450)
    press(one, 'ArrowLeft')  # to Stop it, by keyboard
    assert one.js("document.activeElement.textContent === 'Stop it'")
    press(one, 'Enter')
    until(lambda: one.js('wrote()') == [['POST', '/api/sessions/s-1/stop', None]])


# --- finding it ---


@needs_chromium
def test_what_you_look_at_comes_first_and_a_key_alone_only_finds(page: Opens, looks: dict[str, str]) -> None:
    one = page()
    start(one, looks['ticket'].replace('T-6', 'T-7'))
    assert find(one, 'stop')[:2] == ['Stop the builder on T-7', 'Stop the builder on T-6']
    assert find(one, '')[1:4] == ['Edit T-7', 'Do T-7 first', 'Stop the builder on T-7']
    assert find(one, 'T-6') == [] and rows(one, 'Found')[0].startswith('T-6 ')
    assert find(one, 'stop t-6') == ['Stop the builder on T-6']
    both = find(one, 'stop')
    assert both and one.js("[...document.querySelectorAll('#found [role=group]')].map((g) => g.ariaLabel)")[
        0] == 'Do'  # fmt: skip
    find(one, 'oven')
    assert rows(one) == [] and rows(one, 'Found')
    assert 'New ticket' in find(one, '> new') and rows(one, 'Found') == []
    assert len(find(one, '>')) > 5  # all of it, and nothing that is only found
    assert one.js("document.querySelectorAll('#found [role=group]').length") == 1
    assert 'Ask' not in one.js("document.querySelector('.sheet-of').innerText")
    one.do("document.querySelector('.scope').click();")  # no longer about what you look at
    assert 'Edit T-7' not in find(one, '>') and 'New ticket in Orchard' in rows(one)


# --- who may do what ---


@needs_chromium
@pytest.mark.parametrize('role', ['owner', 'member', 'guest'])
def test_everybody_sees_only_what_they_may_do_and_the_field_has_every_button(
    page: Opens, store: Store, project: str, looks: dict[str, str], role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    if role != 'owner':
        ada = store.one('SELECT id FROM people')
        assert ada
        crew.let_into(store, OWNER, ada['id'], project, role)
        monkeypatch.setattr(Door, '_browser', lambda *_: signed_in(store, 'ada@example.com'))
    session(store, project, 's-lead', None, 'box', role='orchestrator', lead_of='', name='Orchestrator')
    one = page()
    seen: dict[str, list[str]] = {}
    for where in ('board', 'ticket', 'free', 'session', 'failed', 'links', 'own-page', 'settings',
                  'claude-code'):  # fmt: skip
        start(one, looks[where])
        buttons = one.js("""[...document.querySelectorAll('[data-does]')].map((b) =>
          [b.dataset.does, b.ariaLabel || b.textContent.trim()])""")
        seen[where] = find(one, '>')
        for id, name in buttons:  # a button that is on the page is in the field, by its name
            assert any(name in title for title in seen[where]), (where, id, name, seen[where])
    every = {title for titles in seen.values() for title in titles}
    stops = {t for t in every if t.startswith('Stop')}
    if role == 'guest':
        assert every == set()  # they read, and comment on a ticket
    if role == 'member':
        assert stops == {'Stop the builder on T-6', 'Stop the builder on T-7'}  # not the orchestrator
        assert {'New ticket', 'Edit T-6', 'Do T-6 first', 'Add a link', 'Make a key'} <= every
        assert not [
            t for t in every if re.match('Pause|Resume|Start|Try|Open the flow|Talk|Remove|Invite', t)
        ]
    if role == 'owner':
        assert 'Stop the orchestrator' in stops
        assert {'Start an agent on T-8', 'Pause Thing', 'Remove the page Before and after',
                'Try the builder on T-8 again', 'Invite somebody'} <= every  # fmt: skip
        assert 'Start an agent on T-6' not in every  # somebody works on it: its button is not there either


# --- by touch, and heard ---


def tap(one: HubPage, what: str) -> None:
    x, y, high = one.js(f"""((el) => {{ el.scrollIntoView({{ block: 'nearest' }});
      const r = el.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.height];
    }})({what})""")
    assert high >= 44, what
    one.send('Input.dispatchTouchEvent', type='touchStart', touchPoints=[{'x': x, 'y': y}])
    one.send('Input.dispatchTouchEvent', type='touchEnd', touchPoints=[])


@needs_chromium
def test_everything_goes_by_touch_and_a_double_tap_does_nothing(page: Opens, looks: dict[str, str]) -> None:
    one = page(390, touch=True)
    start(one, looks['board'])
    tap(one, "document.querySelector('.field-of')")
    one.wait("document.querySelector('.sheet-of')")
    find(one, 'stop')
    tap(one, "document.querySelector('#found li')")
    one.wait("document.querySelector('.sure')")
    one.do("button('Stop it').click();")  # the second tap of a double one
    assert one.js('wrote()') == []
    one.settle(450)
    title = one.js("document.querySelector('.sure h2').textContent")
    tap(one, "button('Stop it')")
    until(lambda: one.js('wrote()'))
    assert title.startswith('Stop the builder on') and one.js('wrote()')[0][1].endswith('/stop')


@needs_chromium
def test_a_screen_reader_hears_the_row_that_is_lit(page: Opens, looks: dict[str, str]) -> None:
    one = page()
    start(one, looks['board'])
    heard = """((i) => { const row = document.getElementById(i.getAttribute('aria-activedescendant'));
      return [i.role, row.role, row.ariaSelected, row.closest('[role=group]').ariaLabel,
              row.querySelector('.title').textContent]; })(document.activeElement)"""
    find(one, 'stop')
    first = rows(one)
    for title in first:
        assert one.js(heard) == ['combobox', 'option', 'true', 'Do', title]
        assert one.js("document.querySelectorAll('#found [aria-selected=true]').length") == 1
        press(one, 'ArrowDown')
        one.settle()
    press(one, 'ArrowUp')
    one.settle()
    assert one.js(heard)[2] == 'true'
    tree = one.send('Accessibility.getFullAXTree')['nodes']  # what the browser itself tells a screen reader
    assert [n for n in tree if n['role']['value'] == 'option' and first[0] in n['name']['value']]


# --- one list ---

# What the page asks the hub outside the list, by file and way, and why it is not in Kairos's field.
WORDS = 'it needs words that are typed beside it'
ROWS = 'it is one of many rows, in the list where you see which one'
FORM = 'the form or the dialog that the field opens sends it'
SETS = 'a setting, changed in its own row, which the field finds by its page'
NOT_IN_THE_LIST = {
    'add.js POST projects': FORM,
    'agents.js PUT projects/$/docs/roles/$': SETS,
    'app.js POST sign-in': 'nobody is in yet',
    'asks.js POST asks/$': 'the answer is one of the options on its card, which the field opens',
    'asks.js POST asks/$/away': 'it stands on the card of its question',
    'ticket.js PATCH $': 'the fields of the ticket and its edit, which the field opens',
    'ticket.js POST projects/$/tickets/$/comment': WORDS,
    'ticket.js POST $/move': 'which state is chosen from a list on the ticket',
    'board.js POST projects/$/tickets': FORM,
    'board.js POST projects/$/tickets/$/move': 'dragging, or the arrow keys',
    'ticket.js POST projects/$/tickets/$/start': FORM,
    'chat.js POST $': WORDS,
    'connect.js POST keys': FORM,
    'docs.js PUT $': WORDS,
    'history.js POST decisions/$/overturn': WORDS,
    'jobs.js DELETE $/$': ROWS,
    'jobs.js PATCH $': 'Save, which stands there only while something is not saved',
    'jobs.js POST $': SETS,
    'jobs.js POST $/$/again': ROWS,
    'order.js POST projects/$/screens/$/move': 'dragging, or the arrow keys',
    'order.js POST projects/$/screens/$/stays': ROWS,
    'phases.js POST projects/$/commands': 'it tries the command that is typed beside it',
    'pillar.js PUT shares': 'pause and resume of the list; the other shares are dragged',
    'push.js POST push/devices': SETS,
    'push.js POST push/devices/off': SETS,
    'screens.js DELETE projects/$/screens/$/entries/$': ROWS,
    'screens.js POST $/entries': FORM,
    'screens.js POST projects/$/removed-screens/$': ROWS,
    'sessions.js POST sessions/$/say': WORDS,
    'settings.js PATCH projects/$': 'Save, which stands there only while something is not saved',
    'you.js DELETE keys/$': ROWS,
    'you.js DELETE people/$': ROWS,
    'you.js POST people': FORM,
    'you.js PUT outside-places': SETS,
    'you.js PUT people/$/projects/$': SETS,
}


# How the page asks the hub to change something: the way, and the path when it stands there in words.
ASKS = (
    r"\b(?:act|call)\([^`(]{0,25}?'(POST|PUT|PATCH|DELETE)'(?: : '\w+')?, "
    r"(?:`([^`]*)`|'([^']*)')?"
)


def test_a_button_that_asks_the_hub_is_in_the_list_or_says_here_why_not() -> None:
    found = set()
    for file in sorted(WEB.glob('*.js')):
        if file.name in ('acts.js', 'lib.js'):
            continue
        for way, long, short in re.findall(ASKS, file.read_text()):
            found.add(f'{file.name} {way} {re.sub(r"[$][{][^}]*[}]", "$", long) or short or "$"}')
    assert found - set(NOT_IN_THE_LIST) == set(), 'put it in acts.js, or say here why not'
    assert set(NOT_IN_THE_LIST) - found == set(), 'gone from the page: take it out here'
