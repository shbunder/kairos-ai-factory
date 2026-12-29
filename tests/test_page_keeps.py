"""The page keeps what people wrote, and sends only what they changed: settings, tickets, comments and
documents that somebody else changes meanwhile, a click outside a window, an older answer that comes last. On
a real hub."""

import json
import re
import subprocess
from collections.abc import Callable, Iterator

import pytest
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import docs, projects, tickets, tickets_write
from kairos.hub import WEB
from kairos.store import Store
from kairos.who import OWNER

pytestmark = needs_chromium
OUTSIDE = "document.querySelector('.veil').dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));"
BRANCH = 'document.querySelector(\'[aria-label="Main branch"]\')'
MOST = 'document.querySelector(\'[aria-label="At most in %s"]\')'
TOAST = "document.querySelector('.toast')?.innerText || ''"


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[Callable[..., HubPage]]:
    made: list[HubPage] = []

    def open_page(width: int = 1440, height: int = 900) -> HubPage:
        made.append(HubPage(chromium, address, store, width, height))
        return made[-1]

    yield open_page
    for one in made:
        one.close()


def _settings(store: Store) -> dict[str, object]:
    return projects.get(store, 'thing')['settings']


# --- the settings ---


def test_saving_one_setting_keeps_what_was_changed_elsewhere(
    page: Callable[..., HubPage], store: Store
) -> None:
    one = page()
    one.open('/p/thing/settings', '.set')
    one.do("""window.sent = []; const real = window.fetch;
      window.fetch = (url, how) => { if (how?.method === 'PATCH') sent.push(JSON.parse(how.body));
        return real(url, how); };""")
    one.do(f"await open_row('Main branch'); type({BRANCH}, 'trunk');")
    projects.update(
        store, OWNER, 'thing', about='New words.', settings={'sessions_per_day': 5, 'check': 'make check'}
    )
    one.do("button('Save').click();")
    one.wait(f"({TOAST}).includes('Saved')")
    now = projects.get(store, 'thing')
    assert (now['settings']['branch'], now['settings']['sessions_per_day']) == ('trunk', 5)
    assert (now['settings']['check'], now['about']) == ('make check', 'New words.')
    assert one.js('window.sent') == [{'settings': {'branch': 'trunk'}}]


def test_a_nested_setting_keeps_the_other_entries_that_were_changed_elsewhere(
    page: Callable[..., HubPage], store: Store
) -> None:
    one = page()
    one.open('/p/thing/settings/flow', '.set')
    one.do(f"await open_row('Built'); type({MOST % 'Built'}, '2');")
    projects.update(store, OWNER, 'thing', settings={'at_most': {'building': 7}})
    one.wait("row('Building').innerText.includes('at most 7 tickets')")
    one.do("button('Save').click();")
    one.wait(f"({TOAST}).includes('Saved')")
    assert _settings(store)['at_most'] == {'building': 7, 'built': 2}


def test_a_saved_setting_leaves_nothing_to_save_and_follows_what_is_changed_elsewhere(
    page: Callable[..., HubPage], store: Store
) -> None:
    one = page()
    one.open('/p/thing/settings', '.set')
    one.do(f"await open_row('Main branch'); type({BRANCH}, 'trunk'); await pause(); button('Save').click();")
    one.wait(f"({TOAST}).includes('Saved')")
    one.wait("!button('Save')")
    projects.update(store, OWNER, 'thing', settings={'branch': 'main'})
    one.wait(f"{BRANCH}.value === 'main'")
    assert not one.js("button('Save')")
    assert _settings(store)['branch'] == 'main'


# --- what was typed ---


def test_a_new_ticket_is_kept_when_it_is_left_and_empty_after_it_is_thrown_away_or_added(
    page: Callable[..., HubPage], store: Store
) -> None:
    one = page()
    one.open('/p/thing/board', '.board-tools')
    begin = "button('New ticket').click(); await pause();"
    title, text = "field('What can somebody do when it is there?')", "field('What it is')"
    typed = f'return [{title}.value, {text}.value];'
    one.do(f"{begin} type({title}, 'Bread'); await pause(); type({text}, 'A long story');")
    one.do("button('Leave it').click();")
    assert one.do(begin + typed) == ['Bread', 'A long story']
    one.go('/p/thing/docs', '.tree')  # a page left another way keeps it too
    one.go('/p/thing/board', '.board-tools')
    assert one.do(begin + typed) == ['Bread', 'A long story']
    one.do("button('Throw it away').click();")
    assert one.do(begin + typed) == ['', '']
    one.do(f"type({title}, 'Cake'); await pause(); button('Add it').click();")
    one.wait("document.querySelector('.what h1')?.innerText === 'Cake'")
    one.go('/p/thing/board', '.board-tools')
    assert one.do(begin + typed) == ['', '']


def test_a_comment_is_kept_until_it_is_sent(page: Callable[..., HubPage], store: Store) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1')
    tickets_write.add(store, OWNER, 'thing', 'Cake', key='T-2')
    one = page()
    box = '[aria-label="Comment"]'
    value = f"document.querySelector('{box}').value"
    one.open('/p/thing/board/T-1', box)
    one.do(f"type(document.querySelector('{box}'), 'half a comment');")
    one.go('/p/thing/docs', '.tree')
    one.go('/p/thing/board/T-2', box)
    assert one.js(value) == ''  # each ticket has its own
    one.go('/p/thing/docs', '.tree')
    one.go('/p/thing/board/T-1', box)
    assert one.js(value) == 'half a comment'
    one.do("button('Comment').click();")
    one.wait("document.querySelector('.ticket .rest').innerText.includes('half a comment')")
    assert one.js(value) == ''


EDIT = """document.querySelector('[aria-label="Edit"]').click(); await pause();"""


def test_a_ticket_edit_is_kept_when_the_page_is_left_and_gone_after_cancel(
    page: Callable[..., HubPage], store: Store
) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Old words')
    one = page()
    one.open('/p/thing/board/T-1', '.what')
    one.do(EDIT + "type(field('Text, in Markdown'), 'my new words');")
    one.go('/p/thing/docs', '.tree')
    one.go('/p/thing/board/T-1', '.sheet .form')
    assert one.js("field('Text, in Markdown').value") == 'my new words'
    one.do("button('Cancel').click();")
    one.go('/p/thing/docs', '.tree')
    one.go('/p/thing/board/T-1', '.what')
    assert one.do(EDIT + "return field('Text, in Markdown').value;") == 'Old words'
    one.go('/p/thing/docs', '.tree')  # nothing was typed: nothing is kept
    one.go('/p/thing/board/T-1', '.what')


def test_a_ticket_changed_elsewhere_shows_it_and_is_saved_on_the_newest_version(
    page: Callable[..., HubPage], store: Store
) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Old words', done_when='Old test')
    one = page()
    one.open('/p/thing/board/T-1', '.what')
    one.do(EDIT + "type(field('Text, in Markdown'), 'my words');")
    tickets_write.edit(store, OWNER, 'thing', 'T-1', body='their words', done_when='Their test')
    one.wait("document.querySelector('.changed')")
    said = one.js("document.querySelector('.changed').innerText")
    assert 'changed' in said and 'their words' in said
    assert one.js("[field('Text, in Markdown').value, field('Done when').value]") == [
        'my words',
        'Their test',
    ]
    assert tickets.get(store, 'thing', 'T-1')['body'] == 'their words'  # not overwritten by itself
    one.do("button('Save mine instead').click();")
    one.wait("document.querySelector('.what')")
    now = tickets.get(store, 'thing', 'T-1')
    assert (now['body'], now['done_when']) == ('my words', 'Their test')


def test_a_ticket_edit_is_not_held_up_by_a_change_of_something_else(
    page: Callable[..., HubPage], store: Store
) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Old words')
    one = page()
    one.open('/p/thing/board/T-1', '.what')
    one.do(EDIT + "type(field('Text, in Markdown'), 'my words');")
    tickets_write.edit(store, OWNER, 'thing', 'T-1', title='White bread', priority=1)
    one.wait("field('Title').value === 'White bread'")
    one.do("button('Save').click();")
    one.wait("document.querySelector('.what')")
    now = tickets.get(store, 'thing', 'T-1')
    assert (now['title'], now['body'], now['priority']) == ('White bread', 'my words', 1)


def test_a_save_the_hub_refuses_keeps_the_text_and_can_be_done_again(
    page: Callable[..., HubPage], store: Store
) -> None:
    """The news of the change comes after the save: the hub refuses the save, and the next one works."""
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Old words')
    one = page()
    one.open('/p/thing/board/T-1', '.what')
    one.do(EDIT + "type(field('Text, in Markdown'), 'my words');")
    store.run(
        "UPDATE tickets SET body = 'their words', version = version + 1 WHERE key = 'T-1'"
    )  # no news of it
    one.do("button('Save').click();")
    one.wait("document.querySelector('.changed')")
    assert one.js("field('Text, in Markdown').value") == 'my words'
    one.do("button('Save mine instead').click();")
    one.wait("document.querySelector('.what')")
    assert tickets.get(store, 'thing', 'T-1')['body'] == 'my words'


TEXT = """document.querySelector('[aria-label="The document, in Markdown"]')"""


def test_a_document_edit_is_kept_and_saved_on_the_newest_version(
    page: Callable[..., HubPage], store: Store
) -> None:
    docs.save(store, OWNER, 'thing', 'design/basket', '# Basket\n\nOld.')
    one = page()
    one.open('/p/thing/docs/design/basket', 'article.doc')
    one.do(f"button('Edit').click(); await pause(); type({TEXT}, '# Basket\\n\\nMine.');")
    one.go('/p/thing/board', '.board-tools')
    one.go('/p/thing/docs/design/basket', 'textarea')
    assert one.js(f'{TEXT}.value') == '# Basket\n\nMine.'
    assert not one.js("document.querySelector('.changed')")
    docs.save(store, OWNER, 'thing', 'design/basket', '# Basket\n\nTheirs.')
    one.wait("document.querySelector('.changed')")
    assert 'Theirs.' in one.js("document.querySelector('.changed').innerText")
    one.do("button('Save mine instead').click();")
    one.wait("document.querySelector('article.doc')?.innerText.includes('Mine.')")
    assert docs.get(store, OWNER, 'thing', 'design/basket')['body'] == '# Basket\n\nMine.'
    one.go('/p/thing/board', '.board-tools')
    one.go('/p/thing/docs/design/basket', 'article.doc')  # saved, so nothing is kept
    one.do(
        f"button('Edit').click(); await pause(); type({TEXT}, 'Never mind');"
        "await pause(); button('Cancel').click();"
    )
    one.go('/p/thing/board', '.board-tools')
    one.go('/p/thing/docs/design/basket', 'article.doc')


# --- the flow ---


def test_a_state_in_progress_gets_its_steps_back(page: Callable[..., HubPage], store: Store) -> None:
    one = page()
    one.open('/p/thing/settings/flow', '.set')
    one.do("await open_row('Building'); button('An agent').click();")
    one.do("button('Save').click();")
    one.wait("!button('Save')")
    assert one.js(TOAST).strip() == 'Saved'
    first = _settings(store)
    assert first['phases'] == {'building': {'steps': [{'kind': 'agent'}], 'back': 'building'}}
    assert first['states'] == projects.DEFAULTS['states']
    one.do("await open_row('Built'); button('An agent').click();")  # its agent stays the one it has
    one.do("await open_row('Building'); button('Remove its steps').click(); await pause();"
           " button('An agent').click();")  # fmt: skip
    one.do("button('Save').click();")
    one.wait("!button('Save')")
    again = _settings(store)
    assert set(again['phases']) == {'building', 'built'}  # type: ignore[call-overload]
    assert again['phases']['built']['back'] == 'building'  # type: ignore[index]
    assert (again['states'], again['workers']) == (first['states'], first['workers'])


def test_a_name_that_no_state_can_take_is_refused_in_words(
    page: Callable[..., HubPage], store: Store
) -> None:
    one = page()
    one.open('/p/thing/settings/flow', '.set')
    one.do("button('Add a state').click();")
    one.do("""type(document.querySelector('[aria-label="Name of a new state"]'), 'done');""")
    assert one.js("button('Add a state').disabled")
    assert 'Done is there already.' in one.js("document.querySelector('.set-add').innerText")


# --- the small ones ---


def test_an_older_answer_does_not_overwrite_a_newer_one(page: Callable[..., HubPage], store: Store) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Title', key='T-1')
    one = page()
    one.open('/p/thing/board/T-1', '.what')
    one.do("""const real = window.fetch; window.asked = 0;
      window.fetch = async (url, how) => { const answer = await real(url, how);
        const read = (how?.method || 'GET') === 'GET' && String(url).endsWith('/tickets/T-1');
        if (read && ++window.asked === 1) await pause(1200);
        return answer; };""")
    tickets_write.edit(store, OWNER, 'thing', 'T-1', title='Title ONE')
    one.wait('window.asked === 1')
    tickets_write.edit(store, OWNER, 'thing', 'T-1', title='Title TWO')
    title = "document.querySelector('.what h1').innerText"
    one.wait(f"{title} === 'Title TWO'")
    one.settle(1500)
    assert one.js(title) == 'Title TWO'


@pytest.mark.parametrize('path', ['/p/%E0%A4%A', '/p/thing/docs/100%', '//'])
def test_a_malformed_address_still_shows_the_page(page: Callable[..., HubPage], path: str) -> None:
    one = page()
    one.open('/')
    one.js(
        f"history.replaceState(null, '', location.origin + {json.dumps(path)});"
        "dispatchEvent(new PopStateEvent('popstate'))"
    )
    one.wait("document.querySelector('#app .panel')?.innerText.length > 0")  # and not blank
    one.reload()
    one.wait("document.querySelector('#app .panel')?.innerText.length > 0")


def test_a_job_of_your_own_asks_each_thing_once(page: Callable[..., HubPage]) -> None:
    one = page()
    one.open('/p/thing/settings/jobs', '.add-set')
    one.do("button('Make a job of your own').click();")
    asked = one.js("[...document.querySelectorAll('.set.open .lab > span')].map((e) => e.textContent)")
    assert len(asked) == len(set(asked)), asked
    assert {'How often', 'On'} <= set(asked) and any(a.startswith('At, by the clock') for a in asked)


def test_every_icon_the_page_names_is_in_its_set() -> None:
    """One that is not is drawn as a window."""
    # The file's own text, not an import of it: see test_mine_and_theirs.
    icons = (WEB / 'vendor' / 'icons.js').read_text()
    program = f"{icons}\nconsole.log(Object.keys(ICONS).join(' '))"
    known = subprocess.run(
        ['node', '--input-type=module'], input=program, capture_output=True, text=True, check=True
    )
    named = set()
    for file in (WEB / 'js').glob('*.js'):
        text = file.read_text()
        named |= {(name, file.name) for name in re.findall(r'\{Icon\} name="([a-z0-9-]+)"', text)}
        named |= {
            (name, file.name) for name in re.findall(r"\['[\w ]+', '([a-z0-9-]+)', '(?:c-\w+|faint)'\]", text)
        }
    assert len(named) > 40
    assert not {one for one in named if one[0] not in known.stdout.split()}


def test_stop_is_whole_on_the_screen_of_a_phone(page: Callable[..., HubPage], store: Store) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1000', state='building')
    store.add('sessions', id='s-1', project='thing', ticket='T-1000', machine='box', role='builder',
              name='A builder with a name that is quite long', state='working', ours=1, started=1, updated=1,
              address='https://claude.ai/code/session_1')  # fmt: skip
    one = page(390, 844)
    one.open('/p/thing/sessions/s-1', '.head .stop')
    for name in ('.stop', 'a.chip', 'h1'):
        left, right, high = one.js(f"""(() => {{ const r = document.querySelector('.split .head {name}')
          .getBoundingClientRect(); return [r.left, r.right, r.height]; }})()""")
        assert left >= 0 and right <= 390, f'{name} is from {left} to {right}'
        assert name != '.stop' or high >= 44
