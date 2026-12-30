"""The bar that every page has, and Kairos's field in it (KAI-389, docs/page-design.md): every page is
reached by the keyboard and by touch, the field stands at the same pixels whatever stands beside it, it finds
what there is, and his face and line say what the hub knows. All text can be read in both looks, in one of
three sizes."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from chrome import Chromium, needs_chromium
from conftest import Hub
from frame_data import OWN, fill, pages
from hub_page import HubPage
from test_hands_out import add
from test_page_repairs import _node
from test_standstill import mac_off, working

from kairos import projects, screens, shares
from kairos.floor import machines as floor_machines
from kairos.floor import standstill
from kairos.store import Store
from kairos.who import OWNER, Who

WIDTHS = {1440: 900, 1000: 800, 390: 844}
LONG = 'Averyveryverylongnameforapagewithoutasinglespace'
type Opens = Callable[..., HubPage]

# --- his face and his line, from what the hub knows ---

ON = [{'on': True, 'refused': ''}]
ASK = {'kind': 'question'}
HELD = {'name': 'Thing', 'held_by_off': [{'machines': ['Laptop'], 'tickets': 3}]}
STANDS = {'name': 'Orchard', 'standstill': {'since': 0}}


@pytest.mark.parametrize(
    ('knows', 'face', 'line'),
    [
        ({}, 'still', 'Everything goes well'),
        ({'home': True}, 'still', 'Find or do anything'),
        ({'asks': [ASK]}, 'waits', 'One question waits for you'),
        ({'asks': [ASK, {'kind': 'permission'}]}, 'waits', 'Two things wait for you'),
        ({'asks': [ASK], 'home': True}, 'waits', 'Find or do anything'),
        ({'projects': [{'given': [{'ticket': 'T-1'}]}]}, 'waits', 'One ticket waits for you'),
        ({'projects': [HELD]}, 'worried', 'Laptop is off and holds up 3 tickets'),
        (
            {'projects': [{'held_by_off': [{'machines': ['Box', 'Laptop'], 'tickets': 1}]}]},
            'worried', 'Box and Laptop are off and hold up 1 ticket',
        ),
        ({'projects': [HELD], 'asks': [ASK]}, 'waits', 'One question waits, and Laptop is off'),
        ({'projects': [STANDS], 'now': 7300}, 'worried', 'Orchard stands still for 2 hours'),
        ({'projects': [STANDS, STANDS]}, 'worried', 'Two projects stand still'),
        ({'projects': [STANDS, HELD]}, 'worried', 'Laptop is off and holds up 3 tickets'),
        ({'machines': []}, 'asleep', 'Find or do anything. Kairos sleeps until a machine is on'),
        (
            {'machines': [{'on': True, 'refused': 'an old one'}], 'asks': [ASK]},
            'asleep', 'One question waits, and no machine is on',
        ),
        ({'live': False, 'asks': [ASK], 'home': True}, 'worried', 'Not connected, trying again'),
    ],
)  # fmt: skip
def test_his_face_and_line_follow_from_what_the_hub_knows(
    knows: dict[str, Any], face: str, line: str
) -> None:
    given = {'live': True, 'home': False, 'asks': [], 'projects': [], 'machines': ON, **knows}
    assert _node('face.js', f'm.faceOf({json.dumps(given)})') == {'face': face, 'line': line}


def test_a_machine_that_is_off_is_named_with_the_tickets_it_holds_up(store: Store, project: str) -> None:
    def held() -> list[dict[str, Any]]:
        return standstill.held_by_off(store, project, floor_machines.machines(store))

    mac_off(store)
    add(store, 'T-1')
    assert held() == []  # another machine can take it
    add(store, 'T-2', needs=['macos'])
    assert held() == [{'machines': ['MacBook'], 'tickets': 1}]
    working(store, 'T-1', 'mac')  # its session is on the machine that went off
    assert held() == [{'machines': ['MacBook'], 'tickets': 2}]
    shares.give(store, project, 0)
    assert held() == []  # it waits by the owner's own choice


# --- what the search finds ---


def test_the_search_finds_a_projects_own_pages_too(hub: Hub, project: str) -> None:
    fill(hub.store, project)
    pages(hub.store, 'orchard', ['Oven of the neighbours'])

    def found(words: str, of: str = '') -> list[tuple[str, str, str]]:
        rows = hub.web.get('/api/search', params={'words': words, 'project': of}).json()
        return [(r['kind'], r['project'], r['ref']) for r in rows]

    of_thing = [('page', 'page-3'), ('doc', 'design/the-oven'), ('ticket', 'T-3')]
    assert found('oven', project) == [(kind, 'thing', ref) for kind, ref in of_thing]
    assert ('page', 'orchard', 'page-1') in found('NEIGHBOURS oven')
    assert found('') == [] and found('no such words') == []
    screens.remove(hub.store, OWNER, project, 'page-3')
    assert ('page', 'thing', 'page-3') not in found('oven')


def test_nobody_finds_the_pages_of_a_project_they_are_not_in(store: Store, project: str) -> None:
    fill(store, project)
    assert screens.find(store, Who('agent', 'x', 'orchard'), 'oven') == []


def test_a_page_says_when_something_was_added_to_it(store: Store, project: str) -> None:
    pages(store, project, ['One'])
    before = screens.every(store, OWNER, project)[1]['updated']
    store.add('screen_entries', project=project, screen='page-1', id='x', at=before + 60, data={})
    assert screens.every(store, OWNER, project)[1]['updated'] == before + 60


# --- the bar ---


@pytest.mark.parametrize(
    ('open', 'room', 'shown', 'rest'),
    [
        ('', 500, 'abcdef', ''),  # all fit
        ('', 292, 'abcd', 'ef'),  # 50 for each and 2 between; 80 for the word of the rest
        ('e', 292, 'abce', 'df'),  # the one that is open takes the last place
        ('b', 292, 'abcd', 'ef'),
        ('e', 135, 'e', 'abcdf'),
        ('e', 100, '', 'abcdef'),  # no room for one and for the word: all stand under one word
    ],
)
def test_own_pages_stand_in_the_bar_as_many_as_fit_and_the_open_one_always(
    open: str, room: int, shown: str, rest: str
) -> None:
    items = [{'id': id, 'on': id == open} for id in 'abcdef']
    got = _node('fold.js', f'm.fold({json.dumps(items)}, Array(6).fill(50), {room}, 80)')
    assert [''.join(one['id'] for one in part) for part in got] == [shown, rest]


@pytest.fixture
def page(chromium: Chromium, address: str, store: Store) -> Iterator[Opens]:
    made: list[HubPage] = []

    def make(width: int, theme: str = 'dark', touch: bool = False) -> HubPage:
        one = HubPage(chromium, address, store, width, WIDTHS[width], theme)
        made.append(one)
        if touch:
            one.send('Emulation.setTouchEmulationEnabled', enabled=True)
        return one

    yield make
    for one in made:
        one.close()


BOX = '((r) => [r.x, r.y, r.width, r.height])(document.querySelector(".field-of").getBoundingClientRect())'

# The text on the screen that is not in one of the three sizes, or lies too little apart from what is behind
# it. A button that cannot be pressed is left out, as its words say nothing yet. Colours are read back from a
# pixel, as the page gives them in oklch.
READ = """(() => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 1, height: 1 });
  const pen = canvas.getContext('2d', { willReadFrequently: true });
  const known = {};
  const read = (colour) => {
    pen.clearRect(0, 0, 1, 1);
    pen.fillStyle = colour;
    pen.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  };
  const rgba = (colour) => known[colour] ||= read(colour);
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const part = (v) => (v / 255 <= .04045 ? v / 255 / 12.92 : ((v / 255 + .055) / 1.055) ** 2.4);
  const light = ([r, g, b]) => .2126 * part(r) + .7152 * part(g) + .0722 * part(b);
  const SKIP = ':disabled, svg, [aria-hidden=true], .only-sr';
  const wrong = [];
  const look = (el, words, pseudo) => {
    const style = getComputedStyle(el, pseudo), box = el.getBoundingClientRect();
    if (box.width <= 1 || !box.height || style.visibility === 'hidden' || el.closest(SKIP)) return;
    if (!['14px', '16px', '24px'].includes(style.fontSize)) wrong.push(`${style.fontSize}: ${words}`);
    const line = [];
    for (let e = el; e; e = e.parentElement) line.unshift(getComputedStyle(e));
    let behind = [0, 0, 0, 1], seen = pseudo ? Number(style.opacity) : 1;
    for (const one of line) {
      seen *= Number(one.opacity);
      behind = over(rgba(one.backgroundColor), behind);
    }
    if (!seen) return; // not shown at all, as what is under the open field
    const [r, g, b, a] = rgba(style.color);
    const both = [light(over([r, g, b, a * seen], behind)), light(behind)];
    const apart = (Math.max(...both) + .05) / (Math.min(...both) + .05);
    if (apart < 4.5) wrong.push(`${apart.toFixed(2)}: ${words}`);
  };
  const walk = document.createTreeWalker(document.getElementById('app'), NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const words = walk.currentNode.textContent.trim();
    if (words) look(walk.currentNode.parentElement, words.slice(0, 40));
  }
  for (const el of document.querySelectorAll('[placeholder]')) {
    if (!el.value) look(el, el.placeholder, '::placeholder');
  }
  return [...new Set(wrong)];
})()"""


@needs_chromium
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('width', WIDTHS)
def test_the_field_stands_at_the_same_pixels_on_every_page_and_all_text_can_be_read(
    page: Opens, store: Store, width: int, theme: str
) -> None:
    one = page(width, theme)
    one.open('/')  # the first day: no project, no machine
    where = {'the first day': one.js(BOX)}
    about = ('thing', 'Thing', 'Does things.', 'https://github.com/someone/thing.git')
    projects.create(store, OWNER, *about, {'prefix': 'T', 'phases': {}})
    looks = fill(store, 'thing')
    one.open('/')
    wrong: dict[str, list[str]] = {}
    for name, path in {**looks, 'a talk': f'{looks["board"]}?chat=1'}.items():
        one.go(path, '.panel')
        one.settle()
        where[name] = one.js(BOX)
        wrong[name] = one.js(READ)
        assert one.js("document.querySelectorAll('.top [aria-current=page]').length") >= (name != 'home'), (
            name
        )
    one.js("document.querySelector('.field-of').click()")
    one.settle()
    wrong['the field, open'] = one.js(READ)
    assert len({tuple(place) for place in where.values()}) == 1, where
    assert not {name: said for name, said in wrong.items() if said}


# In a row of the bar, no two words lie over each other or over the field, and none is off the screen.
CLASH = """(() => {
  const shown = [...document.querySelectorAll('.top .word, .field-of')].filter((e) => !e.closest('.ruler'));
  const boxes = shown.map((e) => [e.textContent, e.getBoundingClientRect()]);
  const bad = boxes.filter(([, r]) => r.left < 0 || r.right > innerWidth).map(([words]) => words);
  const meet = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1
    && b.top < a.bottom - 1;
  boxes.forEach(([one, a], i) => boxes.slice(i + 1).forEach(([other, b]) => {
    if (meet(a, b)) bad.push(`${one} over ${other}`);
  }));
  return bad;
})()"""
OWN_PAGES = {
    '0': [],
    '2': OWN[:2],
    '8': OWN,
    '25': [f'Page {n + 1}' for n in range(25)],
    'long': [LONG, f'{LONG} two', f'{LONG} three'],
}
MENU = "document.querySelector('.rest-of > button')"


@needs_chromium
@pytest.mark.parametrize('names', OWN_PAGES.values(), ids=OWN_PAGES)
@pytest.mark.parametrize('width', WIDTHS)
def test_the_bar_holds_any_number_of_own_pages_and_the_open_one(
    page: Opens, store: Store, project: str, width: int, names: list[str]
) -> None:
    looks = fill(store, project, names)
    one = page(width)
    one.open(looks['board'])
    one.settle()
    place = one.js(BOX)
    assert one.js(CLASH) == []
    # His whole line can be read, at every width.
    assert one.js('((e) => e.scrollWidth <= e.clientWidth)(document.querySelector(".field-of .line"))')
    if not names:
        assert one.js("document.querySelector('.own')") is None  # and no word Pages that leads to nothing
        return
    in_bar = one.js("[...document.querySelectorAll('.own .words a')].map((a) => a.title)")
    under = []
    if one.js(f'!!{MENU}'):
        assert not one.js(f"{MENU}.classList.contains('on')")
        one.do(f'{MENU}.click()')
        under = one.js(
            "[...document.querySelectorAll('.rest-of .menu a')].map((a) => a.firstElementChild.title)"
        )
        assert one.js(
            "[...document.querySelectorAll('.rest-of .menu a')].every((a) => a.lastElementChild.textContent)"
        )
        box = "document.querySelector('.rest-of .menu').getBoundingClientRect()"
        fits = 'r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight'
        assert one.js(f'((r) => {fits})({box})')
    assert in_bar + under == names  # each once, in their order
    if width == 1440 and names == OWN:
        assert len(in_bar) >= 2 and one.js(f'{MENU}.textContent') == f'{len(under)} more'
    if under:  # one from the menu
        one.do("[...document.querySelectorAll('.rest-of .menu a')].at(-1).click()")
        one.wait(f'document.body.innerText.includes({json.dumps(f"What stands on {names[-1]}")})')
        assert one.js(BOX) == place and one.js(CLASH) == []
        stands = one.js("[...document.querySelectorAll('.own .words a')].map((a) => a.title)")
        if stands:
            assert stands[-1] == names[-1]
            assert not one.js(f"{MENU}.classList.contains('on')")
        elif width > 960:  # all under one word: it has the name of the page that is open
            assert one.js(f'{MENU}.textContent') == names[-1]
        else:
            assert one.js(f'{MENU}.textContent') == 'Pages' and one.js(f"{MENU}.classList.contains('on')")


PATH = 'location.pathname'


def _key(one: HubPage, key: str, text: str = '', **more: Any) -> None:
    code = {'Tab': 9, 'Enter': 13, 'Escape': 27, 'ArrowDown': 40, 'k': 75}[key]
    for kind in ('keyDown', 'keyUp'):
        one.send('Input.dispatchKeyEvent', type=kind, key=key, code=key, windowsVirtualKeyCode=code,
                 text=text if kind == 'keyDown' else '', **more)  # fmt: skip


TOP = (
    '((e) => { e.tabIndex = -1; document.body.prepend(e); e.focus(); e.remove(); })'
    "(document.createElement('span'))"
)


def _tab_to(one: HubPage, is_it: str) -> None:
    for _ in range(40):
        _key(one, 'Tab')
        if one.js(f'((e) => {is_it})(document.activeElement)'):
            return
    raise AssertionError(f'the keyboard never came to {is_it}')


@needs_chromium
def test_every_page_is_reached_by_the_keyboard(page: Opens, store: Store, project: str) -> None:
    looks = fill(store, project)
    one = page(1440)

    def reach(start: str, *stops: str) -> str:
        one.go(start, '.panel')
        # Blur alone leaves the browser's next Tab after the link followed last, which can stand past the
        # one sought: the walk then went round the whole page. Each walk starts at the top of the page.
        one.do(TOP)
        for stop in stops:  # a menu puts the keyboard on its first link by itself
            if not one.js(f'((e) => {stop})(document.activeElement)'):
                _tab_to(one, stop)
            _key(one, 'Enter', '\r')
            one.settle()
        return one.js(PATH)

    def link(to: str) -> str:
        return f'e.matches("a") && e.getAttribute("href") === {json.dumps(to)}'

    one.open('/')
    which, more = 'e.matches(".which > button")', 'e.matches(".rest-of > button")'
    board = looks['board']
    assert reach('/', which, f'{link(board)}') == board
    assert reach(looks['history'], which, link('/p/orchard/board')) == '/p/orchard/board'
    for name in ('at-work', 'documents', 'history', 'own-page', 'project-settings'):
        assert reach(board, link(looks[name])) == looks[name]
    assert reach(board, more, link(looks['own-page-of-menu'])) == looks['own-page-of-menu']
    assert reach(looks['documents'], link(looks['links'])) == looks['links']
    for name in ('project-agents', 'project-flow', 'project-jobs', 'people', 'claude-code', 'settings'):
        assert reach(looks['project-settings'], link(looks[name])) == looks[name]
    assert reach(looks['settings'], link(looks['project-settings'])) == looks['project-settings']
    assert reach(looks['history'], link(looks['decisions'])) == looks['decisions']
    assert reach(looks['own-page-of-parts'], "e.textContent === 'Last run'") == looks['own-page-of-parts']
    assert 'Passed' in one.js("document.querySelector('.main').innerText")


@needs_chromium
def test_every_page_is_reached_by_touch(page: Opens, store: Store, project: str) -> None:
    looks = fill(store, project)
    one = page(390, touch=True)

    def touch(selector: str) -> None:
        it = f'document.querySelector({json.dumps(selector)})'
        one.do(f"{it}.scrollIntoView({{ block: 'nearest', inline: 'nearest' }})")
        x, y, wide, high, mine = one.js(f"""((el) => {{
          const r = el.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2;
          return [x, y, r.width, r.height, el.contains(document.elementFromPoint(x, y))];
        }})({it})""")
        assert mine, f'something lies over {selector}'
        assert high >= 44 and wide >= 40, (selector, wide, high)
        one.send('Input.dispatchTouchEvent', type='touchStart', touchPoints=[{'x': x, 'y': y}])
        one.send('Input.dispatchTouchEvent', type='touchEnd', touchPoints=[])
        one.settle()

    def reach(start: str, *stops: str) -> str:
        one.go(start, '.panel')
        one.settle()
        for stop in stops:
            touch(stop)
        return one.js(PATH)

    def link(to: str, within: str = '') -> str:
        return f'{within} a[href="{to}"]'

    one.open('/')
    board = looks['board']
    assert reach('/', '.which > button', link(board, '.menu')) == board
    assert reach(board, '.which > button', link('/', '.menu')) == '/'
    for name in ('at-work', 'documents', 'history', 'project-settings'):
        assert reach(board, link(looks[name], '.top')) == looks[name]
    for name in ('own-page', 'own-page-of-menu'):
        assert reach(board, '.rest-of > button', link(looks[name], '.menu')) == looks[name]
    assert reach(looks['documents'], link(looks['links'], '.main')) == looks['links']
    word = '.main .choose > button'  # the subpages stand under one word there
    for name in ('project-agents', 'project-flow', 'project-jobs', 'people', 'claude-code', 'settings'):
        assert reach(looks['project-settings'], word, link(looks[name], '.menu')) == looks[name]
    assert reach(looks['history'], word, link(looks['decisions'], '.menu')) == looks['decisions']
    assert reach(looks['own-page-of-parts'], word, '.menu button:nth-child(2)') == looks['own-page-of-parts']
    assert 'Passed' in one.js("document.querySelector('.main').innerText")
    assert reach(board, '.field-of', '#found [aria-label=Pages] li:nth-child(4)') == looks['history']


@needs_chromium
def test_subpages_stand_in_a_list_at_the_left_as_in_documents(
    page: Opens, store: Store, project: str
) -> None:
    looks = fill(store, project)
    one = page(1440)
    one.open('/')
    listed = "[...document.querySelectorAll('.split.subs > nav .item')].map((e) => e.textContent)"
    own = ['Project', 'Flow', 'Agents', 'Jobs']  # of each project, under its name
    parts = ['You and your devices', 'People', 'Claude Code', *own, *own]
    for name, items, on in (
        ('history', ['Everything', 'Decisions', 'Finished', 'Went wrong'], 'Everything'),
        ('decisions', ['Everything', 'Decisions', 'Finished', 'Went wrong'], 'Decisions'),
        ('project-flow', parts, 'Flow'),
        ('settings', parts, 'You and your devices'),
        ('own-page-of-parts', ['Open now', 'Last run'], 'Open now'),
    ):
        one.go(looks[name], '.split.subs')
        one.settle()
        assert one.js(listed) == items, name
        assert one.js("document.querySelector('.split.subs > nav .on').textContent") == on
        assert one.js("""(() => {
          const both = [...document.querySelector('.split.subs').children];
          const [list, page] = both.map((e) => e.getBoundingClientRect());
          return list.right <= page.left && list.top === page.top;
        })()"""), name


@needs_chromium
def test_old_addresses_arrive(page: Opens, store: Store, project: str) -> None:
    fill(store, project)
    one = page(1440)
    for old, now, says in (
        ('/p/thing/branches', '/p/thing/settings/branches', 'try/another-oven'),
        ('/p/thing/activity', '/p/thing/history', 'Everything'),
        ('/p/thing/decisions', '/p/thing/history/decisions', 'The button says Send'),
        ('/p/thing/screens/links', '/p/thing/screens/links', 'The till'),
        ('/p/thing', '/p/thing', 'New ticket'),
    ):
        one.open(old)
        one.wait(f'document.querySelector("main").innerText.includes({json.dumps(says)})')
        assert one.js(PATH) == now


# --- the field ---


@needs_chromium
@pytest.mark.parametrize('width', [1440, 390])
def test_the_field_finds_tickets_documents_and_pages(
    page: Opens, store: Store, project: str, width: int
) -> None:
    looks = fill(store, project)
    pages(store, 'orchard', ['Trees by row'])
    one = page(width)
    one.open(looks['history'])
    one.settle(400)
    assert one.js("document.querySelector('.sheet-of')") is None  # it never opens by itself
    line = "document.querySelector('.field-of .line').textContent"
    # Laptop holds the ticket up whose session was on it.
    assert one.js(line) == 'Two questions wait, and Laptop is off'

    def find(words: str) -> list[str]:
        one.do(f"type(document.querySelector('.asked input'), {json.dumps(words)});")
        one.settle(200)
        return one.js("[...document.querySelectorAll('#found li .title')].map((e) => e.textContent)")

    one.do("document.querySelector('.which > button').focus();")
    _key(one, 'k', modifiers=2)
    one.wait("document.activeElement.matches('.asked input')")
    listed = find('')  # a few things to do, and then the pages
    assert listed[listed.index('Board') :][:5] == ['Board', 'At work', 'Documents', 'History', 'Links']
    assert find('oven') == ['Oven plan', 'The oven', 'T-3 Show the oven on the map']
    assert find('T-8') == ['T-8 Pairing the till takes one paste']
    assert find('nothing has this') == [] and one.js(
        "document.querySelector('.sheet-of').innerText"
    ).endswith('Nothing found')
    _key(one, 'Escape')
    one.wait("!document.querySelector('.sheet-of')")
    assert one.js("document.activeElement.matches('.which > button')")  # back where it was
    one.do("document.querySelector('.field-of').click();")
    assert find('trees') == []  # this project only
    one.do("document.querySelector('.scope').click();")
    one.settle(200)
    words = "(e) => e.innerText.replace(/\\s+/g, ' ').trim()"
    rows = one.js(f"[...document.querySelectorAll('#found li')].map({words})")
    assert rows == ['Trees by row Page of Orchard']
    _key(one, 'Enter', '\r')
    one.wait(f"{PATH} === '/p/orchard/screens/page-1'")
    one.go('/', '.home')
    assert one.js(line) == 'Find or do anything'  # the home page says itself what waits, and what is off
    assert 'Laptop is off and holds up 1 ticket' in one.js("document.querySelector('.home').innerText")
    one.do("document.querySelector('.field-of').click();")
    assert 'T-3 Show the oven on the map' in find('oven')  # from the home page it looks everywhere
    one.do("type(document.querySelector('.asked input'), 'the oven');")
    one.settle(200)
    _key(one, 'Enter', '\r')
    one.wait(f'{PATH} === {json.dumps("/p/thing/docs/design/the-oven")}')


@needs_chromium
@pytest.mark.parametrize(
    ('to', 'chat', 'ends'),
    [
        ('/', False, '/'),
        ('/p/thing/board', True, '/p/thing/board?chat=1'),  # the chat opens by itself beside the page
        ('/p/thing/decisions', False, '/p/thing/history/decisions'),  # an old address goes on to the new one
    ],
)
def test_the_field_stays_open_when_opened_as_soon_as_a_page_is_drawn(
    page: Opens, store: Store, project: str, to: str, chat: bool, ends: str
) -> None:
    looks = fill(store, project)
    one = page(1440)
    one.js(f"localStorage.setItem('kairos.chat', '{json.dumps(chat)}')")
    one.open('/settings')
    one.settle()
    # The press comes in the same task that draws the page, before any frame: as one does that waited
    # while a busy page was drawn.
    drawn = one.js(f"""(async () => {{
      const was = document.querySelector('main .panel').firstElementChild;
      history.pushState(null, '', {json.dumps(to)});
      dispatchEvent(new PopStateEvent('popstate'));
      for (let i = 0; i < 100; i++) await null;
      document.querySelector('.field-of').click();
      return !was.isConnected;
    }})()""")
    assert drawn
    one.settle(200)
    assert one.js('location.pathname + location.search') == ends
    assert one.js("document.activeElement.matches('.asked input')")
    one.go(looks['documents'], '.split')  # going to another page closes it, and so does Back
    one.wait("!document.querySelector('.sheet-of')")
    one.do("document.querySelector('.field-of').click();")
    one.wait("document.querySelector('.sheet-of')")
    one.js('history.back()')
    one.wait("!document.querySelector('.sheet-of')")


@needs_chromium
def test_what_the_bottom_line_said_stands_at_work_and_in_the_settings(
    page: Opens, store: Store, project: str
) -> None:
    looks = fill(store, project)
    one = page(1440)
    for name in ('at-work', 'settings'):
        one.open(looks[name])
        one.settle()
        said = one.js("document.querySelector('main').innerText")
        assert 'Box' in said and '61%' in said, name
    one.open(looks['at-work'])
    one.wait("/Laptop\\s+Off since/.test(document.querySelector('main').innerText)")
    one.go(looks['ticket'], '.more-word')
    one.do("document.querySelector('.more-word').click();")  # the branch stands under More about it (KAI-392)
    one.wait("document.querySelector('.branch')")
    assert 'story/T-6' in one.js("document.querySelector('.branch').innerText")
