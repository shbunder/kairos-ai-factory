"""After an install the browser gets the new page: its files have addresses that change with them."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urljoin

import httpx
from conftest import Hub

from kairos import page
from kairos.hub import WEB
from kairos.store import Store
from kairos.who import make_key

NAMED = {
    '.js': re.compile(r"""(?:from|import|new URL\()\s*['"]([./][^'"]+)['"]"""),
    '.css': re.compile(r'url\(([^)"]+)\)'),
    '.webmanifest': re.compile(r'"src":\s*"([^"]+)"'),
}


def test_the_version_changes_with_any_file_of_the_page(tmp_path: Path) -> None:
    folder = tmp_path / 'web'
    shutil.copytree(WEB, folder)
    before = page.version(folder)
    assert before == page.version(WEB)
    deep = folder / 'js' / 'talos.js'
    deep.write_text(deep.read_text() + '\n// changed')
    changed = page.version(folder)
    deep.rename(folder / 'js' / 'other.js')
    assert len({before, changed, page.version(folder)}) == 3


def test_everything_the_page_loads_has_the_version_in_its_address(hub: Hub) -> None:
    base = f'/web/at/{page.version(WEB)}/'
    first = hub.web.get('/p/thing/board').text
    todo = re.findall(r'(?:href|src)="([^"]+)"', first)
    seen: set[str] = set()
    while todo:
        address = todo.pop()
        if address in seen:
            continue
        seen.add(address)
        assert address.startswith(base), address
        answer = hub.web.get(address)
        assert answer.status_code == 200, address
        if named := NAMED.get(Path(address).suffix):
            assert answer.headers['cache-control'] == 'no-cache', address
            todo += [urljoin(address, one) for one in named.findall(answer.text)]
    here = {f'{base}{one.relative_to(WEB).as_posix()}' for one in WEB.rglob('*.js')}
    assert here <= seen
    assert f'{base}mark.svg' in seen


def test_no_file_of_the_page_names_another_without_the_version(hub: Hub) -> None:
    said = {'index.html': hub.web.get('/').text}
    for file in WEB.rglob('*'):
        if file.is_file() and file.name != 'index.html' and file.suffix != '.woff2':
            said[file.relative_to(WEB).as_posix()] = file.read_text('utf-8')
    bare = re.compile(r'\bweb/(?!at/)[^\s"\'`)]*')
    assert {name: found for name, text in said.items() if (found := bare.findall(text))} == {}


def test_an_open_page_hears_which_version_is_here(address: str, store: Store) -> None:
    with httpx.Client(base_url=address, headers={'X-Kairos': '1'}) as web:
        web.post('/api/sign-in', json={'key': make_key(store, 'owner', 'owner')}).raise_for_status()
        with web.stream('GET', '/api/news') as news:
            lines = news.iter_lines()
            assert next(lines) == 'event: open'
            assert json.loads(next(lines).removeprefix('data: ')) == {'version': page.version(WEB)}


def test_an_answer_says_how_far_the_news_was_and_only_to_who_may_come_in(address: str, store: Store) -> None:
    """The page compares it with the id of its first news, so it knows what it fetched too early (KAI-416)."""
    with httpx.Client(base_url=address, headers={'X-Kairos': '1'}) as web:
        for path in ('/api/health', '/api/overview'):
            assert 'X-Kairos-News' not in web.get(path).headers
        web.post('/api/sign-in', json={'key': make_key(store, 'owner', 'owner')}).raise_for_status()
        store.tell('', 'tickets')
        for path, status in (('/api/overview', 200), ('/api/projects/none/tickets/T-1', 404)):
            answer = web.get(path)
            assert (answer.status_code, answer.headers['X-Kairos-News']) == (status, str(store.count))
        with web.stream('GET', '/api/news') as news:
            lines = news.iter_lines()
            assert [next(lines) for _ in range(3)][2] == f'id: {store.count}'
            store.tell('', 'tickets')
            told = [line for line in (next(lines) for _ in range(3)) if line]
            assert told == ['data: [["", "tickets"]]', f'id: {store.count}']


def test_a_page_knows_a_newer_version_from_its_own() -> None:
    ask = (WEB / 'js' / 'version.js').read_text() + (
        "const here = 'https://h/web/at/aaa/js/version.js';"
        "console.log(isNewer('bbb', here), isNewer('aaa', here), isNewer(undefined, here))"
    )
    done = subprocess.run(
        ['node', '--input-type=module'], input=ask, capture_output=True, text=True, check=True
    )
    assert done.stdout.split() == ['true', 'false', 'false']


def test_the_helmet_of_the_tab_has_the_outline_of_the_bust() -> None:
    """The bust and the tab icon are one drawing: crest, helmet, eyes and eye holes."""
    bust, tab = ((WEB / name).read_text() for name in ('js/talos.js', 'mark.svg'))
    crest, helmet, eyes = ('M20 34C22 13', 'M58 16c22', 'M35.500 57.500c5')
    for start in (crest, helmet, eyes):
        drawn = [re.findall(rf'd="({re.escape(start)}[^"]*)"', one) for one in (bust, tab)]
        assert len(drawn[0]) == 1
        assert drawn[0] == drawn[1], start
    holes = re.findall(r'd="(M30 55c5[^"]*?z)M52', bust)
    assert len(holes) == 1
    assert f'd="{holes[0]}"' in tab


def test_a_card_warning_at_a_ceiling_has_the_warning_colour_on_its_words() -> None:
    """KAI-44: the sentence takes the warning colour on its own span. The line above it sets the dim colour
    (`.why`); a colour inherited from it would lose to that by order in app.css. Other reasons stay dim."""
    ticket = (WEB / 'js' / 'ticket.js').read_text()
    assert "const CEILINGS = ['ticket_full', 'day_full'];" in ticket
    why = re.search(r'^const Why = .*$', ticket, re.M)
    assert why is not None
    assert "<span class=${CEILINGS.includes(why.rule) ? 'c-trouble' : ''}>${why.text}</span>" in why.group(0)
    assert re.search(r'\.c-trouble \{ color: var\(--trouble\); \}', (WEB / 'sdk.css').read_text())
