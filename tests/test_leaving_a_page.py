"""Many pages loaded one after the other in one tab, and the way back to them. A browser keeps the pages you
left, to show them at once when you go back, and allows six connections to one address: a page that is left
gives its connection for news back, and takes it up again when it is shown again (KAI-412)."""

import json
import time
from collections.abc import Iterator

import pytest
from chrome import CHROME, PATIENT, Chromium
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


def _back(page: HubPage) -> bool:
    """Goes back one page, as the browser's button does: whether the page that was left is shown again, which
    has `window.kept`, or the same address is loaded anew. A question asked while the next page comes is cut
    off: it is asked again."""
    page.js('window.leaving = true; setTimeout(() => history.back())')
    deadline = time.time() + PATIENT
    while True:
        try:
            if page.js('!window.leaving && document.readyState === "complete"'):
                return bool(page.js('window.kept'))
        except AssertionError as error:
            if 'Inspected target navigated or closed' not in str(error):
                raise
        assert time.time() < deadline, 'going back showed no page'
        time.sleep(0.05)


def test_ten_pages_after_each_other_in_one_tab_all_show_what_they_asked_for(
    page: HubPage, store: Store
) -> None:
    # Ready: the board keeps ideas behind one word, with their number.
    tickets_write.add(store, OWNER, 'thing', 'Bread', key='T-1', body='Sourdough', state='ready')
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


# A page that listens by itself, as where a browser has no SharedWorker.
ALONE = 'delete window.SharedWorker;'
# And whose first connection for news the hub has not answered yet.
UNANSWERED = """delete window.SharedWorker; { const real = window.EventSource; let first = true;
  window.EventSource = function (url) {
    if (!first) return new real(url);
    first = false;
    return { readyState: 0, addEventListener() {}, close() { this.readyState = 2; } };
  };
  window.EventSource.CLOSED = 2; }"""


@pytest.mark.parametrize(
    'before', ['', ALONE, UNANSWERED], ids=['shared', 'by itself', 'left before the hub answered']
)
def test_back_to_an_earlier_page_shows_what_changed_and_hears_news_again(
    page: HubPage, store: Store, chromium: Chromium, before: str
) -> None:
    # Chromium keeps a page that shares its connection only while another tab that is open shares it too.
    beside = HubPage(chromium, page.address, store, beside=page)
    beside.open('/settings')
    page.send('Page.bringToFront')  # a tab behind another draws nothing, and waits long for it
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dawn', title='The plan')
    page.send('Page.addScriptToEvaluateOnNewDocument', source=before)
    page.open('/p/thing/docs/plan')
    page.wait(_says('Bake at dawn'))
    page.settle()
    page.js('window.kept = true')
    page.open('/settings')
    assert not page.js('window.kept')
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at noon')
    # The very page that was left, not the same address loaded anew.
    assert _back(page), (
        'Going back loaded the page anew, where the browser shows the page that was left (its back/forward '
        'cache). Either the page keeps the browser from keeping it, or this browser keeps none: '
        'chrome-headless-shell keeps none (KAI-420), and `make browser` puts one that does. '
        f'This browser: {CHROME}'
    )
    page.wait(_says('Bake at noon'))
    page.settle()
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dusk')
    page.wait(_says('Bake at dusk'))
    beside.close()


def test_back_in_the_only_tab_shows_what_changed_and_hears_news_again(page: HubPage, store: Store) -> None:
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dawn', title='The plan')
    page.open('/p/thing/docs/plan')
    page.wait(_says('Bake at dawn'))
    page.open('/settings')
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at noon')
    page.js('setTimeout(() => history.back())')
    page.wait(_says('Bake at noon'))
    page.settle()
    docs.save(store, OWNER, 'thing', 'plan', 'Bake at dusk')
    page.wait(_says('Bake at dusk'))
