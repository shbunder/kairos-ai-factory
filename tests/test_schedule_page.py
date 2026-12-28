"""The page Schedule (KAI-365) in a browser, on a hub that runs: a job of the catalogue is turned on with its
proposal, keeps the text of Kairos unless that is changed by hand, says what its findings came to, and is
turned off. Wide and narrow, light and dark; the pictures are kept when KAIROS_SHOTS names a folder."""

import base64
import os
from pathlib import Path

import pytest
from chrome import Chromium, needs_chromium
from conftest import listening
from hub_page import HubPage
from test_schedule import found

from kairos import catalogue, schedule, tickets_move
from kairos.floor import machines
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store, now
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'has': ['chromium'], 'repos': ['github.com/*']}
SWITCH = 'document.querySelector(\'.job [aria-label="%s"]\')'
FITS = 'document.documentElement.scrollWidth <= innerWidth'


def _save(page: HubPage, name: str) -> None:
    if folder := os.environ.get('KAIROS_SHOTS'):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.js('pause(250)')  # after a scroll the picture still held lines of what stood there before
        shot = page.send('Page.captureScreenshot', format='png')['data']
        (Path(folder) / f'{name}.png').write_bytes(base64.b64decode(shot))


def _ran(store: Store) -> None:
    """A job that is on, with three findings of its one run: taken up, dropped and waiting."""
    one = schedule.add(store, OWNER, 'thing', {'job': 'dead-code', 'zone': 'Europe/Brussels'})
    store.set('schedule', {'id': one['id']}, due=now() - 1)
    (id,) = schedule.start(store)
    taken, dropped, _ = found(store, {'id': id}, 'Old route', 'Old style', 'Old setting')
    floor_sessions.end(store, id, 'ended')
    store.set('sessions', {'id': id}, most={'left': 'Nothing of it was added: no form.'})
    tickets_move.move(store, OWNER, 'thing', taken, 'ready')
    tickets_move.move(store, OWNER, 'thing', dropped, 'dropped', 'Not worth it.')


@needs_chromium
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize(('width', 'height'), [(1440, 900), (1000, 800), (390, 844)])
def test_a_job_is_turned_on_changed_and_turned_off(
    store: Store, project: str, tmp_path: Path, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    for _ in range(2):  # it is asked for the words of the catalogue, and then answers for them
        floor_sessions.report(store, 'box', {**BOX, 'sessions': []})
        machines.ask_words(store, 'box')
    app = make_hub(Settings(data=tmp_path / 'data'), store, ticks=3600)
    with listening(app) as address:
        page = HubPage(chromium, address, store, width, height, theme)
        try:
            page.open('/p/thing/settings/schedule', '.job')
            _save(page, f'empty-{width}-{theme}')
            assert page.js("document.querySelectorAll('.job').length") == len(catalogue.jobs())
            assert page.js("!document.querySelector('.head .main-act')")  # nothing here waits for a Save
            iphone = SWITCH % 'Crash search, iPhone'
            assert page.js(f'{iphone}.disabled')
            assert 'no machine of this project has that' in page.js(f"{iphone}.closest('.job').textContent")

            _ran(store)
            page.reload()
            page.wait(f"{SWITCH % 'Dead code'}?.getAttribute('aria-checked') === 'true'")
            row = page.js("document.querySelector('.table tbody tr').textContent")
            assert 'In its last run 3 findings: 1 taken up, 1 dropped, 1 waiting' in row, row
            assert 'Nothing of it was added: no form.' in row, row  # as of one in a place outside
            assert page.js(FITS)
            _save(page, f'on-{width}-{theme}')
            page.js(f"{iphone}.scrollIntoView({{ block: 'center' }})")
            _save(page, f'lacks-{width}-{theme}')
            page.js("document.querySelector('.jobs').scrollIntoView()")
            _save(page, f'catalogue-{width}-{theme}')

            page.do(f'{SWITCH % "Planted bugs"}.click()')
            page.wait("!!button('Turn it on')")
            own = 'What only holds for this project. Its session reads this beside the text of the job'
            proposal = "[field('How often').value, field('At most this many minutes').value]"
            assert page.js(proposal) == ['day', '45']
            page.do(f"type(field('{own}'), 'Not the scripts.')")
            assert page.js(FITS)
            _save(page, f'turn-on-{width}-{theme}')
            page.do("button('Turn it on').click()")
            page.wait(f"{SWITCH % 'Planted bugs'}.getAttribute('aria-checked') === 'true'")
            (_, one) = store.all('SELECT * FROM schedule ORDER BY made')
            assert (one['job'], one['look'], one['own_words']) == ('planted-bugs', '', 'Not the scripts.')
            assert (one['every'], one['at'], one['cost']) == ('day', '01:30', 3)

            _change_and_turn_off(page, store, f'{width}-{theme}')
        finally:
            page.close()


def _change_and_turn_off(page: HubPage, store: Store, name: str) -> None:
    text = "document.querySelector('.dialog details textarea')"
    # Another limit alone leaves the text that of Kairos; the text changed by hand is the line's own.
    change = "[...document.querySelectorAll('tbody tr')][1].querySelector('.btn:nth-of-type(2)').click()"
    page.do(f"{change}; await pause(); type(field('At most this many minutes'), '20'); await pause();"
            " button('Save').click()")  # fmt: skip
    page.wait("!document.querySelector('.dialog')")
    one = store.all('SELECT * FROM schedule ORDER BY made')[1]
    assert (one['minutes'], one['look']) == (20, '')
    page.do(f"{change}; await pause(); document.querySelector('.dialog summary').click(); await pause();"
            f" type({text}, 'Mine.'); {text}.scrollIntoView()")  # fmt: skip
    _save(page, f'text-{name}')
    page.do("button('Save').click()")
    page.wait("document.body.textContent.includes('A job with a text of your own')")
    assert store.all('SELECT look FROM schedule ORDER BY made')[1]['look'] == 'Mine.'

    page.js('window.confirm = (said) => { window.asked = said; return true; }')
    page.do(f'{SWITCH % "Planted bugs"}.click()')
    page.wait(f"{SWITCH % 'Planted bugs'}.getAttribute('aria-checked') === 'false'")
    assert 'What you wrote for this project goes with it.' in page.js('window.asked')
    assert [one['job'] for one in store.all('SELECT job FROM schedule')] == ['dead-code']
