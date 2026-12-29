"""Many pages loaded one after the other in one tab, and the way back to them. A browser keeps the pages you
left, to show them at once when you go back, and allows six connections to one address: a page that is left
gives its connection for news back, and takes it up again when it is shown again (KAI-412)."""

import json
from collections.abc import Iterator

import pytest
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import docs, tickets_write
from kairos.store import Store
from kairos.who import OWNER

pytestmark = needs_chromium


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[HubPage]:
    one = HubPage(chromium, address, store)
    yield one
    one.close()


def _says(words: str) -> str:
    return f'document.body.innerText.includes({json.dumps(words)})'


def test_ten_pages_after_each_other_in_one_tab_all_show_what_they_asked_for(
    page: HubPage, store: Store
) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Sourdough')
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dawn', title='The plan')
    docs.save(store, OWNER, 'thing', 'oven', 'Hot stones', title='The oven')
    pages = {
        '/': 'Add a project',
        '/p/thing': 'Bread',
        '/p/thing/sessions': 'Nobody is at work now',
        '/p/thing/docs/plan': 'Bake at dawn',
        '/p/thing/docs/oven': 'Hot stones',
        '/p/thing/history': 'nothing finished',
        '/p/thing/settings': 'Main branch',
        '/p/thing/settings/flow': 'Kairos hands out the work',
        '/settings': 'Connect a computer',
        '/p/thing/board/T-1': 'Sourdough',
    }
    assert len(pages) == 10
    for path, shows in pages.items():
        page.open(path)
        page.wait(_says(shows))
        page.settle()  # nothing the page asked for is left without an answer


# A connection for news that the hub has not answered yet: the first one of a page.
UNANSWERED = """{ const real = window.EventSource; let first = true;
  window.EventSource = function (url) {
    if (!first) return new real(url);
    first = false;
    return { readyState: 0, addEventListener() {}, close() { this.readyState = 2; } };
  };
  window.EventSource.CLOSED = 2; }"""


@pytest.mark.parametrize('answered', [True, False], ids=['listening', 'left before the hub answered'])
def test_back_to_an_earlier_page_shows_what_changed_and_hears_news_again(
    page: HubPage, store: Store, answered: bool
) -> None:
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dawn', title='The plan')
    if not answered:
        page.send('Page.addScriptToEvaluateOnNewDocument', source=UNANSWERED)
    page.open('/p/thing/docs/plan')
    page.wait(_says('Bake at dawn'))
    page.settle()
    page.js('window.kept = true')
    page.open('/settings')
    assert not page.js('window.kept')
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at noon')
    page.js('history.back()')
    page.wait('window.kept')  # the very page that was left, not the same address loaded anew
    page.wait(_says('Bake at noon'))
    page.settle()
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dusk')
    page.wait(_says('Bake at dusk'))
