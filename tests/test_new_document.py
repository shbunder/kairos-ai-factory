"""A new document gets its name before its text: a name the hub refuses is said in the dialog, which stays
open with the name in it (KAI-440)."""

import json
from collections.abc import Iterator

import pytest
from chrome import Chromium
from conftest import People
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import docs
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER

RULE = 'A document path is like design/how-it-looks: letters, digits, dashes and slashes.'
REFUSED = ['why?', 'a#b', '../x', 'a..b', '.', '100%', 'é-ü/ß']


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[HubPage]:
    one = HubPage(chromium, address, store)
    one.open('/p/thing/docs')
    one.wait('document.querySelector(\'[aria-label="New document"]\')')
    one.settle()
    yield one
    one.close()


def _write_it(page: HubPage, name: str) -> None:
    """Types the name in the dialog, which it opens when it is not there, and presses "Write it"."""
    page.do(f"""const plus = document.querySelector('[aria-label="New document"]');
      if (!document.querySelector('.dialog')) plus.click();
      await pause(); type(field('Where it goes'), {json.dumps(name)}); await pause();
      window.asked = []; window.sent ||= window.fetch;
      window.fetch = (url, how) => {{ asked.push(String(url)); return sent(url, how); }};
      button('Write it').click();""")


@needs_chromium
@pytest.mark.parametrize('name', REFUSED)
def test_a_name_the_hub_refuses_stays_in_the_dialog_with_the_reason(page: HubPage, name: str) -> None:
    _write_it(page, name)
    assert page.js("document.querySelector('.dialog [role=alert]')?.textContent") == RULE
    assert page.js("field('Where it goes').value") == name
    assert page.js('location.pathname + location.search + location.hash') == '/p/thing/docs'
    assert [url for url in page.js('asked') if '/docs/' in url] == []
    # What is typed next is a new name: the reason goes, and a good one opens the editor.
    page.do("type(field('Where it goes'), 'better')")
    assert not page.js("document.querySelector('.dialog [role=alert]')")
    _write_it(page, 'better')
    page.wait("document.querySelector('textarea.code')")


@needs_chromium
@pytest.mark.parametrize('name', ['design/how it looks', 'größe'])
def test_a_name_the_hub_takes_opens_the_editor_and_is_saved(page: HubPage, store: Store, name: str) -> None:
    _write_it(page, name)
    path = name.replace(' ', '-')
    page.wait("document.querySelector('textarea.code')")
    assert not page.js("document.querySelector('.dialog')")
    assert page.js('decodeURIComponent(location.pathname) + location.search') == f'/p/thing/docs/{path}?new'
    page.do("button('Save').click()")
    page.wait("!document.querySelector('textarea.code')")
    assert docs.get(store, OWNER, 'thing', path)['version'] == 1


@needs_chromium
def test_a_dialog_closed_before_the_hub_answers_leads_nowhere(page: HubPage) -> None:
    page.do("""document.querySelector('[aria-label="New document"]').click(); await pause();
      type(field('Where it goes'), 'plan'); await pause();
      const sent = window.fetch;
      window.fetch = async (url, how) => { await after(300); return sent(url, how); };
      button('Write it').click(); await after(50); button('Cancel').click(); await pause(600);""")
    assert page.js('location.pathname') == '/p/thing/docs'


@pytest.mark.parametrize('name', REFUSED)
def test_the_name_is_refused_as_the_document_is(store: Store, project: str, name: str) -> None:
    with pytest.raises(Refused, match='A document path is like'):
        docs.may_save(store, OWNER, project, name)
    with pytest.raises(Refused, match='A document path is like'):
        docs.save(store, OWNER, project, name, 'text')


def test_a_question_without_a_name_is_refused_as_an_empty_name(people: People, project: str) -> None:
    answer = people.invite('bob', thing='member').get('/api/projects/thing/doc-name')
    assert (answer.status_code, answer.json()['said']) == (400, RULE)


def test_a_document_in_a_project_that_does_not_exist_is_refused_and_leaves_nothing(
    people: People, store: Store
) -> None:
    owner = people.web('ada')
    for answer in (
        owner.get('/api/projects/nowhere/doc-name', params={'path': 'notes'}),
        owner.put('/api/projects/nowhere/docs/notes', json={'body': 'text'}),
    ):
        assert (answer.status_code, answer.json()['said']) == (404, 'The project nowhere does not exist.')
    assert store.all('SELECT * FROM docs') == []


def test_two_dots_inside_a_name_are_refused_by_the_hub(people: People, store: Store, project: str) -> None:
    owner = people.web('ada')
    for answer in (
        owner.get(f'/api/projects/{project}/doc-name', params={'path': 'a..b'}),
        owner.put(f'/api/projects/{project}/docs/a..b', json={'body': 'text'}),
    ):
        assert (answer.status_code, answer.json()['said']) == (400, RULE)
    assert store.all('SELECT * FROM docs') == []
