"""A question on the page: its card says which number it has and shows, under the answer they belong to, the
steps the owner does by hand. "Ask about this" opens the chat with the orchestrator, where its number
stands ready in the box; the address then no longer names the question. A member has no chat, and so
no such link. The browser tests run the real page in headless Chromium, with what the hub really gives."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import test_asks_stay
from conftest import Hub, People, opts, orchestrator, orchestrator_key
from test_asks_stay import Browser, _ask, _overview, browser, needs_chromium  # noqa: F401 (browser is a fixture)
from test_boundaries import call
from test_orchestrator_on_page import page as in_page

from kairos import asks

STEPS = 'On the server, in a terminal:\ncd ~/thing\nmake clear'
QUESTION = 'One list or two?'

# The whole app, with what the hub gave this viewer. Only the answers are faked.
PAGE = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
localStorage.setItem('kairos.look', JSON.stringify({ theme: 'light', right: false, notify: false }));
history.replaceState({}, '', '/');
const overview = __OVERVIEW__;
const thread = __THREAD__;
window.fetch = async (url) => {
  const at = String(url);
  const body = at.includes('overview') ? overview : at.endsWith('/thread') ? thread : [];
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
};
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""
CARD = 'document.querySelector("article.ask")'
BOX = 'document.querySelector("aside.side textarea")'


def opened(
    monkeypatch: pytest.MonkeyPatch, open_page: Callable[..., Browser], overview: Any, thread: Any = None
) -> Browser:
    """The first page, as whoever got this overview sees it."""
    html = PAGE.replace('__OVERVIEW__', json.dumps(overview)).replace('__THREAD__', json.dumps(thread))
    monkeypatch.setattr(test_asks_stay, 'HARNESS', html)
    page = open_page(1440, 900, 'light')
    page.wait('document.querySelector(".answer")')
    page.js('document.querySelector(".answer").click()')
    page.wait(CARD)
    return page


# What the page's own code makes of the address and of the question


def test_the_address_names_the_question_to_ask_about_and_loses_it_again() -> None:
    assert in_page("aboutIn('?chat=1&about=ask-1')") == 'ask-1'
    assert in_page("aboutIn('?chat=1')") == '' and in_page("aboutIn('')") == ''
    assert in_page("withoutAbout('/p/thing/board?chat=1&about=ask-1')") == '/p/thing/board?chat=1'
    assert in_page("withoutAbout('/p/thing/board/T-1?about=ask-1')") == '/p/thing/board/T-1'
    assert in_page("withoutAbout('/p/thing/board?chat=1')") == '/p/thing/board?chat=1'


def test_what_stands_ready_in_the_box_is_the_number_and_none_of_the_questions_words() -> None:
    """What the owner sends is the owner's: no word an agent wrote stands in it."""
    assert in_page('aboutWords(given[0])', {'number': 12, 'question': QUESTION}) == 'About question 12: '


# The page itself


@needs_chromium
def test_the_card_says_its_number_and_shows_the_steps_under_their_answer(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    hub: Hub,
    project: str,
) -> None:
    clear = {'label': 'Clear it', 'description': 'You clear it by hand.', 'steps': STEPS}
    key = orchestrator_key(hub.store)
    for question in ('Now or later?', QUESTION):  # the second, so that its number is not also its place
        told = {'question': question, 'options': [*opts('Wait'), clear, *opts('Leave it')]}
        went, text = call(hub, 'ask_owner', key, project=project, **told)
        assert went, text
    page = opened(monkeypatch, browser, hub.web.get('/api/overview').json())
    page.js('document.querySelector("[aria-label=\\"The question after\\"]").click()')
    card = CARD
    page.wait(f'{card}.querySelector("h3").textContent === {json.dumps(QUESTION)}')
    assert page.js(f'{card}.querySelector("h3").textContent') == QUESTION
    assert ' · Question 2 · orchestrator · ' in page.js(f'{card}.querySelector(".row .cut").textContent')
    # Each answer, and what stands right under it: the steps under "Clear it" alone.
    under = page.js(
        f'[...{card}.querySelectorAll("button.opt")].map((b) => [b.querySelector("b").textContent,'
        ' b.nextElementSibling.className, b.nextElementSibling.querySelector("pre")?.textContent ?? null])'
    )
    assert under == [['Wait', 'opt', None], ['Clear it', 'steps', STEPS], ['Leave it', 'opt', None]]
    assert page.js(f'{card}.querySelectorAll(".steps").length') == 1
    assert page.js(f'{card}.querySelector(".steps small").textContent') == 'What you do when you pick this'
    assert page.js(f'getComputedStyle({card}.querySelector(".steps pre")).whiteSpace').startswith('pre')


@needs_chromium
def test_ask_about_this_opens_the_chat_with_the_number_ready_in_the_box(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    hub: Hub,
    project: str,
) -> None:
    told = {'question': QUESTION, 'advice': 'One. It is simpler.', 'options': opts('One', 'Two')}
    went, text = call(hub, 'ask_owner', orchestrator_key(hub.store), project=project, **told)
    assert went, text
    overview = hub.web.get('/api/overview').json()
    (ask,) = overview['asks']
    page = opened(monkeypatch, browser, overview, hub.web.get(f'/api/projects/{project}/thread').json())
    link = f'{CARD}.querySelector("a.about")'
    assert page.js(f'{link}.textContent') == 'Ask about this'
    assert page.js(f'{link}.getAttribute("href")') == f'/p/{project}/board?chat=1&about={ask["id"]}'
    page.tap(link)
    page.wait(BOX)
    page.wait(f'{BOX}.value !== ""')
    assert page.js(f'{BOX}.value') == 'About question 1: '
    page.wait('!location.search.includes("about")')  # the address no longer names it: a reload adds nothing
    assert page.js('location.pathname + location.search') == f'/p/{project}/board?chat=1'
    # And the question stands in that chat, as the orchestrator's words.
    said = page.js('[...document.querySelectorAll("aside.side .msg.them")].map((m) => m.innerText)')
    assert len(said) == 1 and said[0].startswith('Question 1. One list or two?')
    assert 'One: Then it is one.' in said[0] and 'One. It is simpler.' in said[0]
    assert page.js(f'{BOX}.value') == 'About question 1: '  # once, also after that


@needs_chromium
def test_a_member_answers_a_question_and_has_no_link_to_a_chat(
    monkeypatch: pytest.MonkeyPatch,
    browser: Callable[..., Browser],  # noqa: F811
    people: People,
    project: str,
) -> None:
    store = people.store
    asks.ask(store, orchestrator(store), project, QUESTION, '', ['One', 'Two'], members=True)
    bob = people.invite('bob', thing='member')
    for web, has in ((people.web('ada'), True), (bob, False)):
        page = opened(monkeypatch, browser, web.get('/api/overview').json())
        assert page.js(f'{CARD}.querySelectorAll("button.opt").length') == 2  # both may answer it
        assert ' · Question 1 · ' in page.js(f'{CARD}.querySelector(".row .cut").textContent')
        assert page.js(f'{CARD}.querySelectorAll("a.about").length') == int(has)
        assert ('Ask about this' in page.js(f'{CARD}.innerText')) == has


@needs_chromium
def test_what_a_session_may_do_has_no_number_and_nothing_to_ask_about(
    browser: Callable[..., Browser],  # noqa: F811
) -> None:
    may = _ask(1, kind='permission', number=0, chat=True, question='May it use Bash?', advice='ls')
    answered = _ask(2, number=4, chat=True, on_its_way=True, answer='Use one', waits='it waits')
    page = browser(1440, 900)
    page.questions(_overview([may, _ask(3, number=5, chat=True)], [answered]))
    page.wait(page.card())
    head = f'{page.card()}.querySelector(".row .cut").textContent'
    links = f'{page.card()}.querySelectorAll("a.about").length'
    assert 'Question' not in page.js(head) and page.js(links) == 0  # none for what a session may do
    page.js('document.querySelector("[aria-label=\\"The question after\\"]").click()')
    page.wait(f'{head}.includes("Question 5 · ")')
    assert page.js(links) == 1
    way = 'document.querySelector("article.way")'
    assert 'Question 4 · ' in page.js(f'{way}.querySelector(".row .cut").textContent')
    assert page.js(f'{way}.querySelectorAll("a.about").length') == 0  # and none once it is answered
