"""The card of a question on the real page, with four pictures and the longest words a question takes
(KAI-373): on a phone and a laptop, light and dark, on the home page and in a project. The
pictures of it are saved when KAIROS_SHOTS names a folder."""

import base64
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from chrome import Chromium
from hub_page import HubPage
from test_asks_stay import needs_chromium
from test_question_looks import ONE, TWO, branch_at, builder

from kairos import asks, bring, tickets, tickets_write
from kairos.store import Row, Store
from kairos.who import KAIROS, OWNER, Who

pytestmark = needs_chromium
CARD = 'document.querySelector(".deck > article.ask")'
CALM = 'pause(450)'  # a tap just after a card changed counts for nothing
NAMES = ['Now', 'New', 'Now, dark', 'New, dark and as long as a name can b']
LONG = 'Is the new card for a question to you good, now that it shows its pictures itself, '


def words(text: str, most: int) -> str:
    """This text over and over, up to `most` characters."""
    return (text * (most // len(text) + 1))[: most - 1].rstrip() + '.'


@pytest.fixture
def page(store: Store, address: str, chromium: Chromium) -> Iterator[Callable[..., HubPage]]:
    made: list[HubPage] = []

    def open_page(width: int = 390, height: int = 844, theme: str = 'light') -> HubPage:
        made.append(HubPage(chromium, address, store, width, height, theme))
        return made[-1]

    yield open_page
    for one in made:
        one.close()


def keep(one: HubPage, name: str) -> None:
    if folder := os.environ.get('KAIROS_SHOTS'):
        Path(folder).mkdir(parents=True, exist_ok=True)
        shot = one.send('Page.captureScreenshot', format='png')['data']
        (Path(folder) / f'{name}.png').write_bytes(base64.b64decode(shot))


def drawn(one: HubPage, name: str, dark: bool, wide: bool) -> bytes:
    """A made-up picture of a page, as a session would take one: `name` in it says which it is."""
    w, h = (1440, 900) if wide else (780, 1000)
    ground, ink = ('#16201f', '#e8e4da') if dark else ('#f7f5ef', '#22302f')
    title = 60 if name.startswith('New') else 38
    told = one.js(f"""(() => {{ const c = document.createElementNS('http://www.w3.org/1999/xhtml', 'canvas');
      c.width = {w}; c.height = {h};
      const g = c.getContext('2d'); g.fillStyle = {ground!r}; g.fillRect(0, 0, {w}, {h});
      g.fillStyle = {ink!r}; g.font = '{title}px sans-serif'; g.fillText({name!r}, 60, 120);
      g.globalAlpha = .25; for (let y = 190; y < {h} - 80; y += 90) g.fillRect(60, y, {w} - 120, 56);
      return c.toDataURL('image/png').split(',')[1]; }})()""")
    return base64.b64decode(told)


def longest(store: Store, one: HubPage) -> Row:
    """A question about a look with all it can hold, on a ticket that holds up two others."""
    who = builder(store, 'thing')
    tickets_write.edit(store, OWNER, 'thing', 'T-1', title=words('A question to the owner is one card ', 120))
    for key, before in (('T-2', 'T-1'), ('T-3', 'T-2')):
        tickets_write.add(store, OWNER, 'thing', key, key=key, blocked_by=[before])
    branch_at(store, 'thing', ONE)
    shown = []
    for name in NAMES:
        data = drawn(one, name, 'dark' in name, wide=True)
        id = bring.picture(store, who, 'thing', 'a.png', 'image/png', data)
        told = words(f'{name}: the title, and under it six rows of the board, as wide as the page. ', 200)
        shown.append({'file': id, 'name': name, 'words': told})
    question = LONG + 'w' * (asks.QUESTION - len(LONG) - 1) + '?'
    advice = words('I would take it: you need not open anything else to answer. ', asks.ADVICE)
    return asks.ask(store, who, 'thing', question, advice, None, look=True, shown=shown, commit=ONE, seen=ONE)


def questions(one: HubPage, shows: str) -> None:
    """Loads the home page, opens the questions on it, and waits for what they show."""
    one.open('/', '.answer')
    one.js('document.querySelector(".answer").click()')
    one.wait(f'document.querySelector({json.dumps(shows)})')


def fits(one: HubPage) -> None:
    """Nothing sticks out of the page, nothing on the card is cut off, and what is pressed is large enough."""
    assert one.js('document.documentElement.scrollWidth <= innerWidth')
    out = one.js(f"""(() => {{ const card = {CARD}, edge = card.getBoundingClientRect();
      return [...card.querySelectorAll('*')].filter((e) => {{ const r = e.getBoundingClientRect();
        return r.right > edge.right + 1 || r.left < edge.left - 1; }}).map((e) => e.outerHTML.slice(0, 80));
    }})()""")
    assert out == []
    least = 44 if one.js('innerWidth') <= 760 else 28
    small = one.js(f"""[...document.querySelectorAll('.deck button')].filter((b) =>
      b.getBoundingClientRect().height < {least} - .5).map((b) => b.textContent)""")
    assert small == []


@pytest.mark.parametrize('width,height', [(390, 844), (1000, 800), (1440, 900)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_the_card_with_four_pictures_and_the_longest_words(
    page: Callable[..., HubPage], store: Store, project: str, width: int, height: int, theme: str
) -> None:
    one = page(width, height, theme)
    longest(store, one)
    asks.add(store, KAIROS, project, 'The day is full.', 'Nothing starts until tomorrow.', ['Seen'])
    asks.add(store, Who('agent', 'lead', project), project, 'One list or two?', 'One.', ['One', 'Two'])
    questions(one, '.deck > article.ask .shot img')
    one.wait('[...document.querySelectorAll(".shot img")].every((i) => i.complete && i.naturalWidth > 0)')
    fits(one)
    keep(one, f'home-{width}-{theme}')
    said = one.js(f'{CARD}.innerText')
    assert '3 tickets wait for it' in said and 'T-1' in said and 'I would take it' in said
    assert one.js('document.querySelector(".now h1").textContent') == 'Two questions wait for you'  # no news
    assert one.js('document.querySelector(".apart h2").textContent') == 'News'
    alts = one.js('[...document.querySelectorAll(".shot img")].map((i) => i.alt)')
    assert [alt.split(':')[0] for alt in alts] == NAMES
    # What has to change is asked for only when that is picked.
    one.do(f'{CARD}.querySelectorAll("button.opt")[1].click();')
    one.wait(f'{CARD}.querySelector("textarea")')
    assert one.js(f'{CARD}.querySelector(".why .btn").disabled') is True  # nothing goes back without words
    one.js(f'{CARD}.querySelector(".why").scrollIntoView({{ block: "end" }})')
    fits(one)
    keep(one, f'change-{width}-{theme}')
    # In the project, where the same card opens under the line at the top.
    one.open('/p/thing/board', '.askbar')
    one.do('document.querySelector(".askbar").click();')
    one.wait('[...document.querySelectorAll(".shot img")].every((i) => i.complete && i.naturalWidth > 0)')
    fits(one)
    keep(one, f'project-{width}-{theme}')


@pytest.mark.parametrize('width,height', [(390, 844), (1440, 900)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_a_picture_opens_large_with_now_and_new_at_the_same_place(
    page: Callable[..., HubPage], store: Store, project: str, width: int, height: int, theme: str
) -> None:
    one = page(width, height, theme)
    longest(store, one)
    questions(one, '.deck > article.ask .shot img')
    one.do('document.querySelectorAll(".shot")[0].click();')
    one.wait('document.querySelector("dialog.large[open]")')
    seen = """(() => { const i = [...document.querySelectorAll('.large .stage img')]
      .filter((one) => getComputedStyle(one).visibility === 'visible');
      const r = i[0].getBoundingClientRect();
      return [i.length, i[0].alt.split(':')[0], r.left, r.top, r.width, r.height]; })()"""
    now = one.js(seen)
    keep(one, f'large-now-{width}-{theme}')
    assert now[:2] == [1, 'Now'] and now[4] > width * 0.9
    one.do('document.querySelector(".large .stage").click();')
    new = one.js(seen)
    keep(one, f'large-new-{width}-{theme}')
    assert new[:2] == [1, 'New'] and new[2:] == now[2:]
    assert one.js('document.querySelector(".large").scrollWidth <= innerWidth')
    one.do("""document.querySelector('.large').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }));""")
    assert one.js(seen) == now
    one.do('document.querySelector(".large [aria-label=Close]").click();')
    one.wait('!document.querySelector("dialog.large")')
    assert one.js('document.activeElement === document.querySelectorAll(".shot")[0]')


def test_the_card_says_that_its_pictures_are_old_and_nothing_on_it_moves(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    one = page()
    longest(store, one)
    questions(one, '.deck > article.ask .shot img')
    line = """[...document.querySelectorAll('.ask .of > span')]
      .find((s) => getComputedStyle(s).visibility === 'visible').textContent"""
    top = f'{CARD}.querySelector("button.opt").getBoundingClientRect().top'
    before = one.js(top)
    assert one.js(line) == 'These show the work as it is now.'
    branch_at(store, project, TWO)
    store.tell(project, 'asks')
    one.wait(f'{line}.startsWith("These pictures are old")')
    assert one.js(top) == before
    keep(one, 'old-390-light')


def test_what_has_to_change_goes_back_from_the_page(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    one = page()
    asked = longest(store, one)
    questions(one, '.deck > article.ask')
    one.do(f'{CARD}.querySelectorAll("button.opt")[1].click();')
    one.do(f'type({CARD}.querySelector("textarea"), "The title is too small");')
    one.do(f'{CARD}.querySelector(".why .btn").click();')
    one.wait(f'{CARD}.querySelector(".onway")')
    assert asks.get(store, asked['id'])['answer'] == 'Change something: The title is too small'
    keep(one, 'answered-390-light')


def test_a_question_answered_on_another_device_says_so_and_waits_for_a_tap(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    here, there = page(1440, 900), page()
    longest(store, here)
    for one in (here, there):
        questions(one, '.deck > article.ask')
    there.do(f'{CARD}.querySelector("button.opt").click();')
    here.wait(f'{CARD}.querySelector(".onway")?.textContent.includes("Answered: Looks good.")')
    here.js(CALM)
    assert here.js(f'{CARD} !== null')
    here.do('button("Close").click();')
    here.wait(f'!{CARD}')


def test_put_away_takes_the_card_away_on_every_device(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    from test_question_looks import _kept_for_nobody

    from kairos.floor import orchestrator

    orchestrator.answer_card(store, OWNER, _kept_for_nobody(store, project), 'Yes')
    here, there = page(1440, 900), page()
    for one in (here, there):
        questions(one, '.way')
    keep(there, 'away-390-light')
    here.do('button("Put away").click();')
    for one in (here, there):
        one.wait('!document.querySelector(".way")')
    here.reload()
    here.wait('document.querySelector(".now")')
    assert here.js('document.querySelector(".way")') is None
    here.open('/p/thing/history', '.event')
    answered = here.js('document.querySelector(".event[data-kind=yours]").innerText')
    assert 'Blue? Yes' in answered and 'You' in answered  # what the owner answered stays in History


def test_a_card_put_away_elsewhere_says_so_where_the_answer_was_given(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    from test_question_looks import _kept_for_nobody

    _kept_for_nobody(store, project)
    here, there = page(), page(1440, 900)
    questions(here, '.deck > article.ask')
    here.do(f'{CARD}.querySelector("button.opt").click();')
    here.wait(f'{CARD}.querySelector(".onway")?.textContent.includes("No session waits")')
    assert here.js('!!button("Put away")')
    questions(there, '.way')
    there.do('button("Put away").click();')
    there.wait('!document.querySelector(".way")')
    here.wait(f'{CARD}.querySelector(".onway").textContent.includes("It was put away.")')
    assert 'heard it' not in here.js(f'{CARD}.innerText')
    assert here.js('!button("Put away")')  # the hub would refuse it
    keep(here, 'put-away-elsewhere-390-light')
    here.js(CALM)
    here.do('button("Close").click();')
    here.wait(f'!{CARD}')
    here.reload()
    here.wait('document.querySelector(".now")')
    assert here.js('document.querySelector("article.ask")') is None


def test_pictures_that_cannot_be_compared_are_not_called_the_work_as_it_is_now(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    one = page()
    asked = longest(store, one)
    store.run('DELETE FROM branches')  # no machine names the branch
    questions(one, '.deck > article.ask .shot img')
    told = """[...document.querySelectorAll('.ask .of > span')]
      .filter((s) => getComputedStyle(s).visibility === 'visible').map((s) => s.textContent)"""
    assert one.js(told) == []
    top = f'{CARD}.querySelector("button.opt").getBoundingClientRect().top'
    before = one.js(top)
    branch_at(store, project, ONE)
    store.tell(project, 'asks')
    one.wait(f'{told}[0] === "These show the work as it is now."')
    assert one.js(top) == before
    store.set('asks', {'id': asked['id']}, ticket=None)  # one that belongs to no ticket never can be
    questions(one, '.deck > article.ask .shot img')
    assert one.js('document.querySelector(".ask .of")') is None


def test_the_ticket_says_that_the_owner_will_look_at_it(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    tickets_write.add(store, OWNER, project, 'Bread', key='T-1')
    one = page(1440, 900)
    one.open('/p/thing/board/T-1', '.line-of')
    look = "field('Owner’s look')"
    one.do("button('Edit').click();")  # every field opens at once (KAI-392)
    assert one.js(f'{look}.value') == ''
    one.do(f'type({look}, "yes");')
    assert json.dumps(one.js(f'{look}.selectedOptions[0].textContent')) == '"Needed"'
    one.do("button('Save').click();")
    one.wait("document.querySelector('.line-of')")
    assert tickets.get(store, project, 'T-1')['look'] == 1
    one.do("document.querySelector('.more-word').click();")
    assert 'Owner’s look\nNeeded' in one.js("document.querySelector('.more-about').innerText")
