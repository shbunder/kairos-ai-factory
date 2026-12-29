"""The settings (KAI-390), in a browser on a hub that runs. Every one of them stands in a row, where it can be
read and changed. Save sends only what changed, a row that was opened and closed changes nothing, and leaving
with something not saved asks once. How it looks is measured too: nothing is wider than the screen, all of it
can be read, and few fields stand on a page at once."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from chrome import Chromium
from hub_page import HubPage
from settings_data import settings
from test_asks_stay import needs_chromium
from test_frame import READ, _key

from kairos import crew, projects
from kairos.store import Store
from kairos.who import OWNER

pytestmark = needs_chromium
Opens = Callable[..., HubPage]
RECORD = """window.sent = []; const real = window.fetch; window.fetch = (url, how) => {
  if ((how?.method || 'GET') !== 'GET') sent.push([how.method, String(url).replace(/^.*\\/api\\//, ''),
    how.body ? JSON.parse(how.body) : null]);
  return real(url, how); };"""
NAMED = """window.named = (label) => [
    ...document.querySelectorAll('.set.open [aria-label], .set-add [aria-label]')]
  .find((e) => e.getAttribute('aria-label') === label);"""
SHOWN = """[...document.querySelectorAll('.subs > section :is(button, input, select, textarea, a[href])')]
  .filter((e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden').length"""
UNSAVED = "document.querySelector('.unsaved p')?.innerText || ''"
BASE = '/p/thing/settings'


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[Opens]:
    settings(store, project)
    made: list[HubPage] = []

    def open_page(path: str, width: int = 1440, height: int = 900, theme: str = 'light') -> HubPage:
        made.append(HubPage(chromium, address, store, width, height, theme))
        made[-1].open(path, '.set')
        made[-1].do(RECORD + NAMED)
        return made[-1]

    yield open_page
    for one in made:
        one.close()


def _hub(store: Store) -> dict[str, Any]:
    one = projects.get(store, 'thing')
    return {'about': one['about'], 'repo': one['repo'], **one['settings']}


def _at(where: Any, path: str) -> Any:
    for part in path.split('.'):
        where = where[int(part)] if isinstance(where, list) else where[part]
    return where


# Of each setting of a project: its page, its row, its field, what stands there, what it becomes, and what the
# hub then has where. Of a list of agents, the number is the place in it.
FLOW, AGENTS, JOBS = 'flow', 'agents', 'jobs'
EACH: list[tuple[str, str, str, Any, Any, str]] = [
    ('', 'What it is', 'What it is', 'Bread to order, from three shops.', 'Bread.', 'about'),
    ('', 'Repository', 'Repository', None, 'https://github.com/someone/other.git', 'repo'),
    ('', 'Main branch', 'Main branch', 'main', 'trunk', 'branch'),
    ('', 'Getting a fresh copy ready', 'Getting a fresh copy ready', 'uv sync', 'make setup', 'setup'),
    ('', "The project's check", "The project's check", 'make check', 'make test', 'check'),
    ('', 'How finished work reaches the main branch', 'How finished work reaches the main branch', None,
     'By hand.', 'land'),
    ('', 'What a session may do without asking', 'What a session may do without asking', 'auto', 'plan',
     'permission_mode'),
    (FLOW, 'Kairos hands out the work', 'Kairos hands out the work', 'true', False, 'coordinator'),
    (FLOW, 'Ready', 'Who works on Ready', 'builder', 'reviewer', 'workers.ready'),
    (FLOW, 'Idea', 'At most in Idea', '', 7, 'at_most.idea'),
    (FLOW, 'Built', 'At most in Built', '', 2, 'at_most.built'),
    (FLOW, 'Built', 'Where a failure in Built goes', 'building', 'built', 'phases.built.back'),
    (FLOW, 'Reviewer', 'Agent of Built', 'reviewer', 'builder', 'workers.built'),
    (FLOW, 'make check', 'Command of Building', 'make check', 'make test', 'phases.building.steps.1.command'),
    (FLOW, 'make check', 'Minutes of Building', '60', 50, 'phases.building.steps.1.minutes'),
    (FLOW, 'make check', 'Where the command of Building runs', 'ticket', 'fresh',
     'phases.building.steps.1.where'),
    (FLOW, 'make land', 'Branch of Landing', 'main', 'next', 'phases.landing.steps.0.branch'),
    (FLOW, 'make land', 'Tickets together in Landing', '5', 3, 'phases.landing.steps.0.together'),
    (FLOW, 'make land', 'Branch that the command of Landing moves', 'main', 'live',
     'phases.landing.steps.0.to'),
    (FLOW, 'make land', 'One at a time for Landing', 'true', False, 'phases.landing.steps.0.one_at_a_time'),
    (FLOW, 'Builder starts on one ticket', 'Builder starts on one ticket', '6', 4,
     'builder_starts_per_ticket'),
    (FLOW, 'Sessions in 24 hours', 'Sessions in 24 hours', '20', 9, 'sessions_per_day'),
    (FLOW, 'Reserve on the Claude plan', 'Reserve on the Claude plan', '10', 20, 'reserve'),
    (AGENTS, 'Coding agent', 'Coding agent, for the project', 'claude-code', 'claude-cloud', 'agent'),
    (AGENTS, 'Builder', 'Name of builder', 'Builder', 'Baker', 'agents.1.name'),
    (AGENTS, 'Builder', 'Coding agent of Builder', '', 'claude-cloud', 'agents.1.runs'),
    (AGENTS, 'Builder', 'How many Builder does at once', '3', 5, 'agents.1.at_once'),
    (AGENTS, 'Builder', 'Model of Builder', 'opus', 'sonnet', 'agents.1.model'),
    (AGENTS, 'Builder', 'Effort of Builder', 'high', 'low', 'agents.1.effort'),
    (AGENTS, 'Builder', 'Builder may also work outside its machine', 'true', False, 'agents.1.cloud'),
    (JOBS, 'Jobs that agents may keep', 'Jobs that agents may keep', '25', 12, 'schedule_lines'),
    (JOBS, 'Jobs that agents may keep', 'Cost of those jobs', '15', 8, 'schedule_dollars'),
]  # fmt: skip


@pytest.mark.parametrize('part', ['', FLOW, AGENTS, JOBS])
def test_every_setting_of_a_project_is_read_and_changed_and_only_what_changed_is_sent(
    page: Opens, store: Store, part: str
) -> None:
    one = page(f'{BASE}/{part}'.rstrip('/'))
    first = _hub(store)
    for _, row, label, stands, becomes, where in [each for each in EACH if each[0] == part]:
        name = json.dumps(label)
        one.wait(f'row({json.dumps(row)})')  # what the hub was given back came in
        shows = one.do(f"""if (!row({json.dumps(row)}).matches('.open')) await open_row({json.dumps(row)});
          const it = named({name});
          return it.getAttribute('role') === 'switch' ? it.getAttribute('aria-checked')
            : it.type === 'checkbox' ? String(it.checked) : it.value;""")
        assert shows == (_hub(store)[where] if stands is None else stands), label
        if isinstance(becomes, bool):
            one.do(f'named({name}).click();')
        else:
            one.do(f'type(named({name}), {json.dumps(str(becomes))});')
        if becomes == 'fresh':  # such a copy is of a branch, so the hub takes it with one only
            one.do("type(named('Branch of Building'), 'main');")
        assert one.js(UNSAVED).startswith('Not saved: '), label
        before = _hub(store)
        one.do("sent.length = 0; button('Save').click();")
        one.wait("!button('Save')")
        now = _hub(store)
        got = {**now, 'at_most': {'idea': 0, 'built': 0} | now['at_most']}
        assert _at(got, where) == becomes, label
        ((how, to, body),) = one.js('sent')
        top = where.split('.')[0]
        assert (how, to) == ('PATCH', 'projects/thing'), label
        assert list(body.get('settings', body)) == [top], label
        assert {name for name in now if now[name] != before[name]} == {top}, label
        projects.update(store, OWNER, 'thing', about=first['about'], repo=first['repo'],
                        settings={top: first[top]} if top not in ('about', 'repo') else {})  # fmt: skip
        one.settle(100)


def test_a_row_that_was_opened_and_closed_changes_nothing(page: Opens, store: Store) -> None:
    one = page(BASE)
    before = _hub(store)
    for part in ('', '/flow', '/agents', '/jobs'):
        one.go(BASE + part, '.set')
        one.settle(100)
        n = one.js("document.querySelectorAll('.set-line').length")
        assert n >= 5
        for k in range(n):
            line = f"document.querySelectorAll('.set-line')[{k}]"
            one.do(f'{line}.click();')
            assert one.js(f"{line}.getAttribute('aria-expanded')") == 'true'
            assert one.js("document.querySelectorAll('.set.open').length") == 1  # one at a time
            one.do(f'{line}.click();')
            assert not one.js("document.querySelector('.set.open')")
    assert not one.js("document.querySelector('.unsaved')")
    assert one.js('sent') == [] and _hub(store) == before


def test_what_is_put_back_as_it_was_leaves_nothing_to_save(page: Opens, store: Store) -> None:
    one = page(f'{BASE}/agents')
    one.do("await open_row('Sweeper'); type(named('Model of Sweeper'), 'opus');")
    assert one.js(UNSAVED) == 'Not saved: Sweeper.'
    one.do("type(named('Model of Sweeper'), '');")
    assert not one.js(UNSAVED)  # chosen by hand again as it was
    one.do("button('What it is told').click(); await pause(200);")
    one.do("type(named('What Sweeper is told'), 'Look well.');")
    one.do("type(named('How many Sweeper does at once'), '4');")
    assert one.js(UNSAVED) == 'Not saved: Sweeper, What Sweeper is told.'
    one.do("button('Put back').click();")
    assert not one.js(UNSAVED) and one.js("named('How many Sweeper does at once').value") == '1'
    assert one.js("named('What Sweeper is told').value") != 'Look well.'
    assert one.js('sent') == []


def test_what_an_agent_is_told_is_saved_with_the_rest(page: Opens, store: Store) -> None:
    one = page(f'{BASE}/agents')
    one.do("await open_row('Reviewer'); button('What it is told').click(); await pause(200);")
    assert one.js("named('What Reviewer is told').value.length") > 100
    one.do("type(named('What Reviewer is told'), '# Reviewer\\n\\nBe kind.');")
    one.do("type(named('Effort of Reviewer'), 'low'); await pause(); button('Save').click();")
    one.wait("!button('Save')")
    text = store.one("SELECT body FROM docs WHERE project = 'thing' AND path = 'roles/reviewer'")
    assert text and text['body'].strip() == '# Reviewer\n\nBe kind.'
    assert _hub(store)['agents'][2]['effort'] == 'low'


def test_an_agent_is_added_and_removed(page: Opens, store: Store) -> None:
    one = page(f'{BASE}/agents')
    one.do("button('Add an agent').click();")
    one.do("type(named('Name of a new agent'), 'Our Baker');")
    one.do("button('Add an agent').click();")
    assert one.js("row('Our Baker').matches('.open')")  # to go on with it
    one.do("button('Save').click();")
    one.wait("!button('Save')")
    assert [who['id'] for who in _hub(store)['agents']][-1] == 'our-baker'
    one.do("button('Remove').click(); await pause(); button('Save').click();")
    one.wait("!button('Save')")
    assert 'our-baker' not in [who['id'] for who in _hub(store)['agents']]


# --- leaving ---

ASKED = "document.querySelector('.dialog')?.innerText || ''"


def _dirty(one: HubPage) -> None:
    one.do("await open_row('Main branch'); type(named('Main branch'), 'trunk');")
    one.do("await open_row('What it is'); type(named('What it is'), 'Cake.');")


def test_leaving_with_changes_asks_once_and_says_what_is_not_saved(page: Opens, store: Store) -> None:
    one = page(BASE)
    board = 'document.querySelector(\'.top a[href="/p/thing/board"]\').click();'
    _dirty(one)
    assert one.js(UNSAVED) == 'Not saved: What it is, Main branch.'

    # Another page of this project's settings is no leaving: what is not saved goes along.
    one.do('document.querySelector(\'.subs nav a[href="/p/thing/settings/flow"]\').click();')
    assert one.js('location.pathname') == f'{BASE}/flow' and not one.js(ASKED)
    assert one.js(UNSAVED) == 'Not saved: What it is, Main branch.'

    one.do(board)
    asked = one.js(ASKED)
    assert 'What it is' in asked and 'Main branch' in asked and one.js('location.pathname') == f'{BASE}/flow'
    _key(one, 'Escape')  # stays, with everything as it was
    one.settle()
    assert not one.js(ASKED) and one.js(UNSAVED) and one.js('location.pathname') == f'{BASE}/flow'

    one.do(board)
    one.do("button('Leave without saving').click();")
    assert one.js('location.pathname') == '/p/thing/board' and not one.js(ASKED)
    assert _hub(store)['branch'] == 'main' and one.js('sent') == []
    one.go(BASE, '.set')
    assert not one.js(UNSAVED)
    one.do(board)
    assert not one.js(ASKED)  # nothing to save: nothing is asked


def test_going_back_asks_too_and_save_and_leave_saves(page: Opens, store: Store) -> None:
    one = page('/settings')
    one.do('document.querySelector(\'.subs nav a[href="/p/thing/settings"]\').click();')
    _dirty(one)
    one.do('history.back(); await pause(200);')
    assert 'Save before you go?' in one.js(ASKED) and one.js('location.pathname') == BASE
    assert one.js('document.activeElement.textContent') == 'Save and leave'  # Enter keeps the work
    _key(one, 'Enter', '\r')
    one.wait("location.pathname === '/settings'")
    assert not one.js(ASKED)
    assert (_hub(store)['branch'], _hub(store)['about']) == ('trunk', 'Cake.')
    assert one.js('sent.length') == 1


def test_what_the_hub_refuses_keeps_the_page_and_the_change(page: Opens, store: Store) -> None:
    one = page(f'{BASE}/flow')
    one.do("await open_row('Sessions in 24 hours'); type(named('Sessions in 24 hours'), '');")
    one.do('document.querySelector(\'.top a[href="/p/thing/board"]\').click();')
    one.do("button('Save and leave').click(); await pause(200);")
    assert one.js('location.pathname') == f'{BASE}/flow' and not one.js(ASKED)
    assert one.js(UNSAVED) == 'Not saved: Sessions in 24 hours.'
    assert _hub(store)['sessions_per_day'] == 20


# --- the flow, by the keyboard alone ---


def _focus(one: HubPage, script: str) -> None:
    """Puts the keyboard on what `script` finds: it must be able to stand there."""
    one.do(f'({script}).focus();')
    assert one.js(f'document.activeElement === ({script})'), script


def _enter(one: HubPage) -> None:
    _key(one, 'Enter', '\r')
    one.settle()


def _titles(one: HubPage, state: str) -> list[str]:
    rows = f'[aria-label="State {state}"] .set:not(.state) .set-name > span'
    return one.js(f'[...document.querySelectorAll({json.dumps(rows)})].map((e) => e.textContent.trim())')


def test_steps_and_states_are_moved_added_and_removed_by_the_keyboard(page: Opens, store: Store) -> None:
    one = page(f'{BASE}/flow')

    def line(title: str) -> str:
        return f"row({json.dumps(title)}).querySelector('.set-line')"

    _focus(one, line('Building'))
    _enter(one)
    _focus(one, "button('A person')")
    _enter(one)
    assert _titles(one, 'Building') == ['Builder', 'make check', 'The owner']
    _focus(one, "named('Move step 3 of Building up')")
    _enter(one)
    assert _titles(one, 'Building') == ['Builder', 'The owner', 'make check']
    # The keyboard stays with the step that moves, so pressing on goes on.
    assert one.js("document.activeElement.getAttribute('aria-label')") == 'Move step 2 of Building up'
    _enter(one)
    assert _titles(one, 'Building') == ['The owner', 'Builder', 'make check']
    assert one.js("document.activeElement.getAttribute('aria-label')") == 'Move step 1 of Building down'
    _focus(one, "named('Remove step 1 of Building')")
    _enter(one)
    assert _titles(one, 'Building') == ['Builder', 'make check']
    assert not one.js(UNSAVED)  # all as it was

    _focus(one, "button('Add a state')")
    _enter(one)
    one.wait("document.activeElement.getAttribute('aria-label') === 'Name of a new state'")
    one.send('Input.insertText', text='Tasted')
    _enter(one)
    states = """[...document.querySelectorAll('[aria-label^="State "]')]
      .map((e) => e.getAttribute('aria-label').slice(6))"""
    assert one.js(states) == ['Building', 'Built', 'Landing', 'On dev', 'Tasted']
    _focus(one, "named('Earlier: Tasted')")
    _enter(one)
    _enter(one)
    assert one.js(states) == ['Building', 'Built', 'Tasted', 'Landing', 'On dev']
    _focus(one, line('On dev'))
    _enter(one)
    _focus(one, "button('Remove the state')")
    _enter(one)
    assert one.js(states) == ['Building', 'Built', 'Tasted', 'Landing']
    one.do("button('Save').click();")
    one.wait("!button('Save')")
    now = _hub(store)
    assert [s['id'] for s in now['states']] == ['idea', 'ready', 'building', 'built', 'tasted', 'landing',
                                               'done', 'dropped']  # fmt: skip
    assert now['phases']['tasted'] == {'steps': [{'kind': 'agent'}], 'back': 'built'}  # before it now
    assert 'ondev' not in now['phases'] and 'ondev' not in now['workers']


# --- what belongs to no project ---


def test_the_look_and_the_side_of_the_talk_are_chosen_and_hold_at_once(page: Opens) -> None:
    one = page('/settings')
    theme = 'document.documentElement.dataset.theme'
    dark = "matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'"
    for word, is_now in (('Dark', "'dark'"), ('Light', "'light'"), ('As the device', dark)):
        one.do(f'button({json.dumps(word)}).click();')
        assert one.js(f'{theme} === ({is_now})'), word
        assert one.js(f"button({json.dumps(word)}).getAttribute('aria-pressed')") == 'true'
    one.do("button('Left').click();")
    assert one.js("JSON.parse(localStorage.getItem('kairos.look'))") == {
        'theme': 'device', 'right': True, 'notify': False}  # fmt: skip
    one.reload()
    one.wait("document.querySelector('.picks')")
    assert one.js("button('Left').getAttribute('aria-pressed')") == 'true'


def test_the_look_of_the_device_is_followed_while_the_page_is_open(page: Opens) -> None:
    one = page('/settings')
    one.do("button('As the device').click();")
    for value in ('dark', 'light'):
        one.send('Emulation.setEmulatedMedia', features=[{'name': 'prefers-color-scheme', 'value': value}])
        one.wait(f"document.documentElement.dataset.theme === '{value}'")


def test_people_are_invited_let_in_and_taken_out(page: Opens, store: Store) -> None:
    one = page('/settings/people')
    one.wait("row('Ada')")
    assert 'Member of Thing' in one.js("row('Ada').innerText")
    one.do("await open_row('Ada'); type(named('Ada in Orchard'), 'guest');")
    one.wait("row('Ada').innerText.includes('Member of Thing, guest of Orchard')")
    one.do("type(named('Ada in Thing'), '');")
    one.wait("row('Ada').innerText.includes('Guest of Orchard')")
    one.do("button('Invite somebody').click();")
    one.do("type(field('The address they sign in with'), 'bo@example.com');")
    one.do("type(field('Their name. It stands under everything they do.'), 'Bo'); await pause();"
           " button('Invite').click();")  # fmt: skip
    one.wait("row('Bo')")
    one.do("window.confirm = () => true; button('End the invitation').click();")
    one.wait("!row('Ada')")
    assert [who['name'] for who in crew.invited(store, OWNER)] == ['Bo']


# --- how it looks ---

PAGES = ['/settings', '/settings/people', '/settings/claude-code', BASE, f'{BASE}/flow', f'{BASE}/agents',
         f'{BASE}/jobs']  # fmt: skip


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize(('width', 'height'), [(1440, 900), (1000, 800), (390, 844)])
def test_each_page_fits_and_can_be_read_closed_open_and_not_saved(
    page: Opens, width: int, height: int, theme: str
) -> None:
    one = page('/settings', width, height, theme)
    wrong: dict[str, Any] = {}

    def look(name: str) -> None:
        said = one.js(READ)
        if not one.js('document.documentElement.scrollWidth <= innerWidth'):
            said = [*said, 'wider than the screen']
        low = """[...document.querySelectorAll(
          '.subs > section :is(.set-line, .btn, .field:not(textarea), .picks button)')]
          .filter((e) => e.getClientRects().length && e.getBoundingClientRect().height < 40)
          .map((e) => `low: ${e.textContent.slice(0, 30)}`)"""
        if width == 390:
            said = [*said, *one.js(low)]
        if said:
            wrong[name] = said

    for path in PAGES:
        one.go(path, '.set')
        one.settle(100)
        look(path)
        for k in range(min(one.js("document.querySelectorAll('.set-line').length"), 8)):
            one.do(f"document.querySelectorAll('.set-line')[{k}].click();")
            look(f'{path} row {k}')
    one.go(BASE, '.set')
    one.settle(100)
    _dirty(one)
    look('not saved')
    one.do('document.querySelector(\'a[href="/p/thing/board"]\').click();')
    look('asked')
    assert not wrong


def test_flow_and_agents_show_few_fields_until_a_row_is_opened(page: Opens) -> None:
    """They showed 89 and 33 fields and buttons, with this project, before KAI-390."""
    one = page(f'{BASE}/flow')
    assert one.js(SHOWN) <= 18
    one.go(f'{BASE}/agents', '.set')
    one.settle()
    assert one.js(SHOWN) <= 6
    fields = "document.querySelectorAll('.subs > section :is(input, select, textarea)').length"
    assert one.js(fields) == 0


def test_jobs_stand_by_day_week_and_month_with_what_each_found_last(page: Opens) -> None:
    one = page(f'{BASE}/jobs')
    heads = one.js("[...document.querySelectorAll('.set-of h3')].map((e) => e.firstChild.textContent)")
    assert heads[:3] == ['Every day', 'Every week', 'Every month']
    said = {title: one.js(f"row('{title}').innerText") for title in ('Planted bugs', 'Flaky tests')}
    assert '2 findings' in said['Planted bugs'] and 'nothing found' in said['Flaky tests'], said
    words = one.js("document.querySelector('.subs > section').innerText").lower()
    assert 'schedule' not in words and 'horae' not in words
