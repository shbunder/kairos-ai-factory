"""The home page: the headline says what matters most, each project has one row that says how it stands, and
what the day before brought is a press away. Made-up overviews (home_data.py), in the real page."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from home_data import LONG, STILL, ask, day, factory, overview, project, session
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

pytestmark = needs_chromium
Opens = Callable[..., Browser]

TEXT = "document.querySelector('.home').innerText"
SIZES = [(1440, 900), (1000, 800), (390, 844)]


def show(page: Browser, given: dict[str, Any]) -> None:
    page.js(f'window.load({json.dumps(given)})')
    page.wait('document.querySelector(".home h1")')
    page.js('new Promise((done) => setTimeout(done, 60))')


def head(page: Browser) -> str:
    return page.js('document.querySelector("h1").textContent')


def press(page: Browser, selector: str) -> None:
    page.js(f'document.querySelector({json.dumps(selector)}).click()')
    page.js('new Promise((done) => setTimeout(done, 60))')


def cells(page: Browser, name: str) -> list[str]:
    return page.js(
        f"[...document.querySelector('.proj[aria-label={json.dumps(name)}] .cells').children]"
        '.slice(1).map((one) => one.textContent)'
    )


def test_the_headline_is_what_matters_most(browser: Opens) -> None:  # noqa: F811
    """What waits for the owner, then what stands still, then what moves: the first that holds."""
    page = browser(1440, 900)
    atlas = project('Atlas', 0, {'ready': 3}, standstill={'since': 1, 'text': STILL})
    bakery = project('Bakery', 1, {'ready': 3})
    busy, waits = [session('bakery', 'Work')], [ask('bakery', 'Yes?')]
    show(page, overview([atlas, bakery], sessions=busy, asks=waits))
    assert head(page) == 'One question waits for you'
    assert page.js('document.querySelector(".answer").textContent') == 'Answer'
    show(
        page,
        overview([atlas, bakery], sessions=busy, asks=[*waits, ask('bakery', 'ls', 2, kind='permission')]),
    )
    assert head(page) == 'Two things wait for you'
    show(page, overview([atlas, bakery], sessions=busy))
    assert head(page) == 'Atlas stands still'
    assert page.js('document.querySelector(".answer")') is None
    show(page, overview([{**atlas, 'standstill': None}, bakery], sessions=busy))
    assert head(page) == 'One session is at work'
    show(page, overview([{**atlas, 'standstill': None}, bakery]))
    assert head(page) == 'Nothing waits for you'


def test_a_ticket_given_to_you_waits_as_a_question_does(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    given = [{'ticket': 'T-8', 'what': 'Buy the domain'}, {'ticket': 'T-9', 'what': 'Sign the contract'}]
    bakery = project('Bakery', 0, {'ready': 3}, given=given)
    show(page, overview([bakery], sessions=[session('bakery', 'Work')]))
    assert head(page) == 'Two tickets wait for you'
    assert page.js('document.querySelector(".answer")') is None  # there is no question to answer
    assert cells(page, 'Bakery')[2] == '2 for youBuy the domainand 1 more'
    show(page, overview([bakery], asks=[ask('bakery', 'May it?')]))
    assert head(page) == 'Three things wait for you'
    assert cells(page, 'Bakery')[2] == '3 for youMay it?and 2 more'
    press(page, '.answer')  # all three are there, as the headline says
    assert page.js("document.querySelectorAll('article.ask').length") == 1
    assert page.js("[...document.querySelectorAll('.news-of a')].map((a) => a.textContent)") == [
        'Bakery Buy the domain',
        'Bakery Sign the contract',
    ]
    press(page, '.answer')
    press(page, '.who-is')
    told = page.js(
        "[...document.querySelectorAll('.rest .question')]"
        ".map((a) => [a.getAttribute('href'), a.textContent])"
    )
    assert told == [
        [None, 'May it?'],
        ['/p/bakery/board/T-8', 'Buy the domain'],
        ['/p/bakery/board/T-9', 'Sign the contract'],
    ]


def test_the_line_under_the_headline_goes_with_it_during_the_first_steps(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    steps = 'Each one opens when the one before it is done'
    show(page, overview([]))
    assert head(page) == 'Three first steps' and steps in page.js(TEXT)
    show(page, overview([], sessions=[session(None, 'Work')]))
    assert head(page) == 'One session is at work' and steps not in page.js(TEXT)


@pytest.mark.parametrize('width,height', SIZES)
def test_the_cause_of_a_standstill_is_whole_in_a_closed_row(browser: Opens, width: int, height: int) -> None:  # noqa: F811
    page = browser(width, height)
    show(page, factory(5))
    says = "document.querySelector('.proj[aria-label=Atlas] .says')"
    assert page.js(
        f'{says}.scrollHeight <= {says}.clientHeight + 1 || getComputedStyle({says}).display === "inline"'
    )


def test_a_question_that_is_not_for_this_person_is_not_counted(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    show(page, overview([project('Bakery', 0, {'ready': 1})], asks=[ask('bakery', 'Yes?', yours=False)]))
    assert head(page) == 'Nothing waits for you'
    assert cells(page, 'Bakery')[2] == ''


def test_a_row_says_why_it_moves_or_stands_still(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    rows = [
        project('Atlas', 0, {'ready': 3}, standstill={'since': 1, 'text': STILL}),
        project('Bakery', 1, {'ready': 3}, change=-6),
        project('Kairos', 2, {'ready': 3}),
        project('Ledger', 3, {'done': 3}),
        project('Orchard', 4),
    ]
    show(page, overview(rows, sessions=[session('bakery', 'Work')]))
    said = page.js('[...document.querySelectorAll(".says")].map((one) => one.textContent)')
    assert said == [
        STILL.replace('Atlas has stood still', 'Stands still'),
        'Moving. The backlog shrank by 6 in 7 days.',
        'Nobody is at work on it now.',
        'Everything is finished.',
        'No tickets yet.',
    ]


def test_a_cell_is_one_number_one_drawing_and_one_line_or_empty(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    bakery = project('Bakery', 0, {'ready': 4, 'building': 1, 'done': 9}, days=[0, 0, 2, 0, 0, 0, 4])
    given = overview(
        [bakery, project('Atlas', 1, {'done': 2})],
        sessions=[session('bakery', 'One paste', 1), session('bakery', 'A report', 2)],
        asks=[ask('bakery', 'May it?', 1), ask('bakery', 'And this?', 2)],
    )
    show(page, given)
    assert cells(page, 'Bakery') == [
        '5 open6 finished in 7 days', '2 at workOne pasteand 1 more', '2 for youMay it?and 1 more'
    ]  # fmt: skip
    assert cells(page, 'Atlas') == ['', '', '']  # no 0 and no dash
    assert page.js("[...document.querySelectorAll('.days i')].map((i) => i.offsetHeight)") == [
        2, 2, 10, 2, 2, 2, 20
    ]  # fmt: skip


def test_a_machine_that_is_off_has_nobody_at_work(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    given = overview([project('Bakery', 0, {'building': 1})], sessions=[session('bakery', 'Work')])
    given['machines'] = [{**given['machines'][0], 'on': False}]
    show(page, given)
    assert head(page) == 'Nothing waits for you' and cells(page, 'Bakery')[1] == ''
    press(page, '.who-is')
    assert 'Machine off since' in page.js("document.querySelector('.rest .work').textContent")


def test_a_row_opens_in_its_place_and_shows_the_rest(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    show(page, factory(5))
    assert page.js("document.querySelector('.rest')") is None
    press(page, '.proj[aria-label=Bakery] .who-is')
    rest = page.js("document.querySelector('.proj[aria-label=Bakery] .rest').innerText")
    for words in (
        'What it is, in one sentence', 'Idea 48', 'Ready 45', 'Building 3', 'Built 2', '90 finished in all',
        '7 dropped', 'A harvest report', 'May the drawing wait', '4 decided without you', 'Got 20%',
    ):  # fmt: skip
        assert words in rest, rest
    press(page, '.proj[aria-label=Bakery] .who-is')
    assert page.js("document.querySelector('.rest')") is None


NEWS = {'news': True, 'options': ['Seen'], 'by': 'Kairos', 'ticket': None}


def test_news_does_not_wait_for_you_and_still_has_a_place(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    bakery, news = project('Bakery', 0, {'ready': 1}), ask('bakery', 'The day is full.', 1, **NEWS)
    show(page, overview([bakery], asks=[news]))
    assert head(page) == 'Nothing waits for you' and cells(page, 'Bakery')[2] == ''
    assert page.js("document.querySelector('.answer').textContent") == 'News'
    press(page, '.answer')
    assert 'The day is full.' in page.js("document.querySelector('.apart').innerText")
    show(page, overview([bakery]))  # it was seen: nothing is left to open
    assert page.js("document.querySelector('.answer, .yours')") is None
    show(page, overview([bakery], asks=[ask('bakery', 'May it?', 2), news]))
    assert head(page) == 'One question waits for you' and cells(page, 'Bakery')[2] == '1 for youMay it?'
    assert page.js("document.querySelector('.yours')") is None  # and no question opens by itself
    press(page, '.answer')
    assert page.js("document.querySelector('.deck > article.ask h3').textContent") == 'May it?'
    given = {**bakery, 'given': [{'ticket': 'T-8', 'what': 'Buy the domain'}]}
    show(page, overview([given], asks=[ask('bakery', 'May it?', 2), news]))
    parts = page.js("[...document.querySelectorAll('.apart h2')].map((one) => one.textContent)")
    assert parts == ['Given to you', 'News']  # what waits for you stands before what is only to be seen
    assert 'The day is full.' in page.js("document.querySelector('.deck').innerText")


@pytest.mark.parametrize('width,height', SIZES)
def test_a_question_pressed_in_a_row_is_the_card_that_comes_up(
    browser: Opens,  # noqa: F811
    width: int,
    height: int,
) -> None:
    """Also the second one of a project, also after another card, and also while the list of all is open."""
    page = browser(width, height)
    show(page, factory(5))
    press(page, '.proj[aria-label=Bakery] .who-is')
    pressed = "document.querySelectorAll('.proj[aria-label=Bakery] .question')"
    for n, before in ((1, ''), (0, ''), (1, '.deckbar [aria-expanded=false]')):
        if before:
            press(page, before)
            assert page.js("document.querySelectorAll('.ask-line').length") == 3
        page.js(f'{pressed}[{n}].click()')
        page.wait(f"document.activeElement.dataset.ask === 'ask-bakery-{n + 1}'")
        assert page.js("document.querySelectorAll('.deck > article.ask').length") == 1
        top = page.js('document.activeElement.getBoundingClientRect().top')
        assert -1 <= top < height


@pytest.mark.parametrize('width,height', SIZES)
def test_answer_and_for_you_open_the_questions(browser: Opens, width: int, height: int) -> None:  # noqa: F811
    page = browser(width, height)
    show(page, factory(5))
    assert page.js("document.querySelectorAll('article.ask').length") == 0
    press(page, '.answer')
    assert page.js("document.querySelectorAll('article.ask').length") == 1  # one at a time
    assert page.js("document.querySelector('.deckbar .count').textContent") == '1 of 3'
    press(page, '.answer')
    assert page.js("document.querySelectorAll('article.ask').length") == 0
    press(page, '.proj[aria-label=Orchard] .for-you')
    page.wait("document.activeElement.dataset.ask === 'ask-orchard-3'")
    top, bottom = page.js(
        '(() => { const r = document.activeElement.getBoundingClientRect(); return [r.top, r.bottom]; })()'
    )
    assert top >= 0 and bottom <= height + 1


def test_yesterday_is_one_line_that_opens_to_each_project(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    rows = [
        project('Bakery', 0, yesterday=day(9, 4, 1)),
        project('Kairos', 1, yesterday=day(1)),
        project('Atlas', 2),
    ]
    show(page, overview(rows))
    assert (
        page.js("document.querySelector('.news').textContent")
        == '10 tickets finished yesterday, and 1 failed.'
    )
    press(page, '.news')
    told = page.js(
        "[...document.querySelectorAll('.news-of a')].map((a) => [a.getAttribute('href'), a.textContent])"
    )
    assert told == [
        ['/p/bakery/history', 'Bakery 9 tickets finished, 1 failed, 4 decided without you'],
        ['/p/kairos/history', 'Kairos 1 ticket finished'],
    ]


def test_a_day_with_only_a_decision_still_opens(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    show(page, overview([project('Bakery', 0, yesterday=day(decided=1))]))
    assert page.js("document.querySelector('.news').textContent") == 'Nothing finished yesterday.'
    show(page, overview([project('Bakery', 0)]))
    assert page.js("document.querySelector('.news')") is None  # nothing to open
    assert 'Nothing finished yesterday.' in page.js(TEXT)


def test_who_is_not_the_owner_sees_no_yesterday_no_pillar_and_no_way_to_add(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    rows = [
        project(name, n, {'ready': 1}, yesterday=None, role='member') for n, name in enumerate(('A', 'B'))
    ]
    show(page, overview(rows) | {'me': {'owner': False}, 'shares': []})
    assert page.js("document.querySelector('.news, .pillar, .add')") is None
    assert '1 of 1 machine on.' in page.js(TEXT)
    press(page, '.who-is')
    assert page.js("document.querySelector('[aria-label^=Pause]')") is None


CALM = """(() => {
  const seen = [...document.querySelectorAll('.home *')].filter((one) => one.checkVisibility()
    && [...one.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
    && getComputedStyle(one).clip === 'auto');
  const scroll = document.querySelector('.scroll');
  return {
    sizes: [...new Set(seen.map((one) => getComputedStyle(one).fontSize))].sort(),
    fits: scroll.scrollWidth <= scroll.clientWidth,
    moving: document.getAnimations().map((a) => a.effect.target.className),
  };
})()"""

# Every project is open, and what ends by itself is over. What goes on without an end is not waited for: the
# test says which that may be. A fixed moment was too short for the opening on a busy machine (KAI-431).
OPENED = """document.querySelectorAll('.proj').length === document.querySelectorAll('.proj.open .rest').length
  && document.getAnimations().every((a) => a.effect.getComputedTiming().endTime === Infinity)"""


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('width,height', SIZES)
@pytest.mark.parametrize(
    'count,more', [(1, {}), (2, {}), (5, {}), (5, {'long': True}), (12, {'quiet': True})]
)
def test_it_fits_with_three_sizes_of_text_and_only_the_wave_moves(
    browser: Opens,  # noqa: F811
    count: int,
    more: dict[str, bool],
    width: int,
    height: int,
    theme: str,
) -> None:
    page = browser(width, height, theme)
    show(page, factory(count, **more))
    page.js("document.querySelectorAll('.who-is').forEach((one) => one.click())")
    page.wait(OPENED)
    calm = page.js(CALM)
    assert calm['fits']
    assert set(calm['sizes']) <= {'14px', '16px', '24px'}, calm['sizes']
    assert set(calm['moving']) <= {'meander'}, calm['moving']


def test_with_reduced_motion_nothing_moves(browser: Opens) -> None:  # noqa: F811
    page = browser(1440, 900)
    show(page, factory(5))
    assert page.js('document.getAnimations().length') > 0
    page.send('Emulation.setEmulatedMedia', features=[{'name': 'prefers-reduced-motion', 'value': 'reduce'}])
    page.wait('document.getAnimations().length === 0')
    slow = (
        '[...document.querySelectorAll(".home *")].filter((one) => getComputedStyle(one).transitionDuration'
    )
    assert page.js(f'{slow} !== "0s").length') == 0


# The colours as the screen has them: drawn on a canvas, as the page gives them in oklch.
CONTRAST = """(() => {
  const pen = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const root = getComputedStyle(document.documentElement);
  const light = (colour, over) => {
    for (const one of [over, colour]) { pen.fillStyle = one; pen.fillRect(0, 0, 1, 1); }
    return [...pen.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => v / 255)
      .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
      .reduce((all, v, i) => all + v * [0.2126, 0.7152, 0.0722][i], 0);
  };
  const ratio = (text, back) => { const [a, b] = [light(text, back), light(back, back)].sort((x, y) => y - x); return (a + 0.05) / (b + 0.05); };
  const of = (name) => root.getPropertyValue(name);
  const out = {};
  for (const one of ['--text', '--dim', '--bronze', '--trouble']) out[one] = ratio(of(one), of('--surface'));
  document.querySelectorAll('.drum').forEach((one) => {
    const style = getComputedStyle(one);
    out[one.className] = ratio(style.color, style.backgroundColor);
  });
  return out;
})()"""  # noqa: E501


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_every_text_stands_out_from_what_it_stands_on(browser: Opens, theme: str) -> None:  # noqa: F811
    page = browser(1440, 900, theme)
    given = factory(12)
    for one in given['shares']:
        one['given'] = 100 / 12  # none is paused: every colour is on the pillar
    show(page, given)
    found = page.js(CONTRAST)
    assert len(found) == 10 and all(ratio >= 4.5 for ratio in found.values()), found


def test_the_longest_name_is_whole_in_its_row(browser: Opens) -> None:  # noqa: F811
    page = browser(390, 844)
    show(page, factory(5, long=True))
    name = "document.querySelector('.who-is .name')"
    assert page.js(f'{name}.textContent') == f'{LONG} 1'
    assert page.js(
        f'{name}.scrollWidth <= {name}.clientWidth + 1 || getComputedStyle({name}).display === "inline"'
    )
