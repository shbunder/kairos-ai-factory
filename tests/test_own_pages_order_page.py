"""On the page: the owner changes the order of a project's own pages in the menu of the others, with the keys,
by dragging and by touch; pages of finished tickets stand at its end and can be put back (KAI-388)."""

import base64
from pathlib import Path

import pytest
import test_frame
from chrome import needs_chromium
from frame_data import fill
from hub_page import HubPage
from test_frame import CLASH, MENU, READ, Opens
from test_own_pages_order import finished, order_of

from kairos import screens, tickets_move
from kairos.store import Store
from kairos.who import OWNER

PAGE = {'columns': [{'panels': [{'title': 'A', 'parts': [{'part': 'text', 'text': 'Done'}]}]}]}
page = test_frame.page  # the fixture: a page at one width and in one look
ROWS = "[...document.querySelectorAll('.order .page')]"


def _finished_pages(store: Store, project: str) -> None:
    """Two pages made for tickets that are done (T-9 and T-10 in frame_data)."""
    screens.save(store, OWNER, project, 'fee', 'Three ways to show a fee', PAGE, ticket='T-9')
    screens.save(store, OWNER, project, 'welcome', 'The welcome, in four steps', PAGE, ticket='T-10')


def _menu(one: HubPage, change: bool = False) -> None:
    one.do(f'{MENU}.click()')
    if change:
        one.do("document.querySelector('.rest-of .menu .change').click()")


def _key(one: HubPage, key: str) -> None:
    code = {'ArrowDown': 40, 'ArrowUp': 38}[key]
    for kind in ('keyDown', 'keyUp'):
        one.send('Input.dispatchKeyEvent', type=kind, key=key, code=key, windowsVirtualKeyCode=code)
    one.settle()


def _centre(one: HubPage, n: int) -> tuple[float, float, float]:
    return tuple(
        one.js(
            f'((r) => [r.x + r.width / 2, r.y + r.height / 2, r.height])({ROWS}[{n}].getBoundingClientRect())'
        )
    )


@needs_chromium
def test_the_order_changes_with_the_keys_and_by_dragging_and_holds_after_a_reload(
    page: Opens, store: Store, project: str
) -> None:
    looks = fill(store, project)
    _finished_pages(store, project)
    one = page(1440)
    one.open(looks['board'])
    one.settle()
    _menu(one)
    menu = one.js("document.querySelector('.rest-of .menu').innerText").split('\n')
    at = menu.index('Of finished tickets')
    assert menu[at + 1 :] == [
        'Three ways to show a fee',
        'T-9',
        'The welcome, in four steps',
        'T-10',
        'Change the order',
    ]
    one.do("document.querySelector('.rest-of .menu .change').click()")
    assert one.js('document.activeElement.dataset.page') == 'page-1'  # the first page has the focus
    _key(one, 'ArrowDown')
    one.wait(f"{ROWS}[1].dataset.page === 'page-1' && document.activeElement.dataset.page === 'page-1'")
    one.wait('pause(200)')
    assert order_of(store, project)[:2] == ['page-2', 'page-1']

    x, y, high = _centre(one, 7)  # the last one, dragged by the mouse to the third place
    one.send('Input.dispatchMouseEvent', type='mousePressed', x=x, y=y, button='left', clickCount=1)
    for step in range(1, 6):
        one.send(
            'Input.dispatchMouseEvent', type='mouseMoved', x=x, y=y - step * high, button='left', buttons=1
        )
    one.send(
        'Input.dispatchMouseEvent', type='mouseReleased', x=x, y=y - 5 * high, button='left', clickCount=1
    )
    one.settle(200)
    assert order_of(store, project)[:4] == ['page-2', 'page-1', 'page-8', 'page-3']
    assert one.js("!!document.querySelector('.rest-of .menu')")  # still open: the owner may move more

    one.do("[...document.querySelectorAll('.order .put button')][0].click()")
    one.settle(200)
    assert finished(store, project) == ['welcome']

    one.reload()
    one.wait("document.querySelector('.own .words a')")
    one.settle()
    assert one.js("document.querySelector('.own .words a').title") == 'Wireframes'


@needs_chromium
def test_the_order_changes_by_touch_on_a_phone(page: Opens, store: Store, project: str) -> None:
    looks = fill(store, project)
    one = page(390, touch=True)
    one.open(looks['board'])
    one.settle()
    _menu(one, change=True)
    x, y, high = _centre(one, 0)
    assert high >= 44
    one.send('Input.dispatchTouchEvent', type='touchStart', touchPoints=[{'x': x, 'y': y}])
    for step in range(1, 5):
        one.send(
            'Input.dispatchTouchEvent', type='touchMove', touchPoints=[{'x': x, 'y': y + step * high / 2}]
        )
    one.send('Input.dispatchTouchEvent', type='touchEnd', touchPoints=[])
    one.settle(200)
    assert order_of(store, project)[:3] == ['page-2', 'page-3', 'page-1']


@needs_chromium
def test_the_open_page_of_a_finished_ticket_stays_in_the_bar(page: Opens, store: Store, project: str) -> None:
    looks = fill(store, project)
    _finished_pages(store, project)
    one = page(1440)
    one.open(f'/p/{project}/screens/fee', '.panel')
    one.settle()
    assert (
        one.js("[...document.querySelectorAll('.own .words a')].at(-1).title") == 'Three ways to show a fee'
    )
    one.go(looks['board'], '.panel')
    one.settle()
    assert 'Three ways to show a fee' not in one.js(
        "[...document.querySelectorAll('.own .words a')].map((a) => a.title)"
    )


@needs_chromium
def test_when_every_page_stepped_back_the_word_says_how_many_are_finished(
    page: Opens, store: Store, project: str
) -> None:
    looks = fill(store, project, own=[])
    _finished_pages(store, project)
    one = page(1440)
    one.open(looks['board'])
    one.settle()
    assert one.js(f'{MENU}.innerText').strip() == '2 finished'


@needs_chromium
def test_one_page_of_a_finished_ticket_is_named_as_one(page: Opens, store: Store, project: str) -> None:
    looks = fill(store, project, own=[])
    screens.save(store, OWNER, project, 'fee', 'Three ways to show a fee', PAGE, ticket='T-9')
    one = page(1440)
    one.open(looks['board'])
    one.settle()
    assert one.js(f'{MENU}.innerText').strip() == '1 finished'
    assert '1 page of finished tickets' in one.js("document.querySelector('.rest-of').outerHTML")


@needs_chromium
def test_the_pages_in_the_settings_follow_a_ticket_that_is_done_and_one_that_opens_again(
    page: Opens, store: Store, project: str
) -> None:
    fill(store, project)
    screens.save(store, OWNER, project, 'form', 'The order form', PAGE, ticket='T-4')
    one = page(1440)
    one.open(f'/p/{project}/settings/pages', '.set-of')
    one.settle()
    one.do("[...document.querySelectorAll('button')].find((b) => b.innerText === 'Change the order').click()")
    one.wait(f"{ROWS}.some((row) => row.dataset.page === 'form')")
    tickets_move.move(store, OWNER, project, 'T-4', 'done')
    one.wait(
        "[...document.querySelectorAll('.order .put')].some((row) => row.innerText.includes('order form'))"
    )
    assert not one.js(f"{ROWS}.some((row) => row.dataset.page === 'form')")
    tickets_move.move(store, OWNER, project, 'T-4', 'ready')
    one.wait(f"{ROWS}.some((row) => row.dataset.page === 'form')")
    assert not one.js("!!document.querySelector('.order .put')")


@needs_chromium
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('width', [1440, 390])
def test_pictures_of_the_menu_and_its_order_can_be_read(
    page: Opens, store: Store, project: str, width: int, theme: str, tmp_path: Path
) -> None:
    looks = fill(store, project)
    _finished_pages(store, project)
    one = page(width, theme)
    one.open(looks['board'])
    one.settle()
    for change in (False, True):
        _menu(one, change)
        one.settle(300)
        assert one.js(READ) == [] and one.js(CLASH) == []
        box = "document.querySelector('.rest-of .menu').getBoundingClientRect()"
        assert one.js(f'((r) => r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight)({box})')
        shot = one.send('Page.captureScreenshot', format='png')['data']
        (tmp_path / f'own-pages-{"order" if change else "menu"}-{width}-{theme}.png').write_bytes(
            base64.b64decode(shot)
        )
        one.do("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
        assert not one.js("!!document.querySelector('.rest-of .menu')")
