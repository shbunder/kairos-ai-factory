"""A tap on a notice opens the question it is about: the address names it (push.py), and the page opens the
list of questions of the project and brings that one into view. The browser tests run the real page."""

from collections.abc import Callable, Iterator

import pytest
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium

from kairos import asks
from kairos.store import Store, now
from kairos.who import Who

pytestmark = needs_chromium


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[Callable[[], HubPage]]:
    made: list[HubPage] = []

    def open_page() -> HubPage:
        made.append(HubPage(chromium, address, store, 390, 844))
        return made[-1]

    yield open_page
    for one in made:
        one.close()


def several(store: Store) -> list[str]:
    lead = Who('agent', 'lead', 'thing')
    words = [f'Which way for part {n}?' for n in range(8)]
    return [asks.add(store, lead, 'thing', one, 'The first. ' * 20, ['One', 'Two'])['id'] for one in words]


def test_the_address_of_a_notice_opens_that_question(page: Callable[[], HubPage], store: Store) -> None:
    wanted = several(store)[5]
    one = page()
    one.open(f'/p/thing/board?ask={wanted}', '.wants article.ask')
    one.wait(f'document.activeElement.dataset.ask === "{wanted}"')
    top, bottom, from_, to = one.js("""(() => {
      const card = document.activeElement.getBoundingClientRect();
      const list = document.querySelector('.wants .asks').getBoundingClientRect();
      return [card.top, card.bottom, list.top, list.bottom]; })()""")
    assert from_ - 1 <= top and min(bottom, 844) <= to + 1  # in view, though five go before it
    assert (
        one.js('document.querySelector(".frame").getBoundingClientRect().top') == 0
    )  # the page stands still


def test_a_question_answered_meanwhile_says_so(page: Callable[[], HubPage], store: Store) -> None:
    first, *_ = several(store)
    store.set('asks', {'id': first}, answer='One', answered=now(), told=1)
    one = page()
    one.open(f'/p/thing/board?ask={first}', '.toast')
    assert (
        one.js('document.querySelector(".toast").innerText').strip()
        == 'That question no longer waits for you.'
    )
    assert one.js('document.querySelectorAll(".wants article.ask").length') == 0


def test_a_page_opened_by_hand_keeps_the_list_shut(page: Callable[[], HubPage], store: Store) -> None:
    several(store)
    one = page()
    one.open('/p/thing/board', '.askbar')
    assert one.js('document.querySelectorAll(".wants article.ask").length') == 0


def _shown(one: HubPage) -> str:
    return one.js('document.querySelector(".wants .deck > article.ask")?.dataset.ask')


@pytest.mark.parametrize(
    'go_on',
    [
        'document.querySelector(".wants [aria-label=\\"The question after\\"]").click()',
        '[...document.querySelectorAll(".wants .deck button")]'
        '.find((b) => b.textContent.trim() === "Later").click()',
    ],
    ids=['after', 'later'],
)
def test_going_on_from_the_question_of_the_address_is_not_pulled_back(
    page: Callable[[], HubPage], store: Store, go_on: str
) -> None:
    first, second = several(store)[:2]
    one = page()
    one.open(f'/p/thing/board?ask={first}', '.wants article.ask')
    one.wait(f'document.activeElement.dataset.ask === "{first}"')
    assert _shown(one) == first
    one.do(go_on)
    one.settle(300)
    assert _shown(one) == second
