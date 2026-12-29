"""The page Jobs of the settings (KAI-365, KAI-390) in a browser, on a hub that runs. A job of the catalogue
is turned on with its proposal. It keeps the text of Kairos unless that is changed by hand, says what its
findings came to, and is turned off. Wide and narrow, light and dark; the pictures are kept when KAIROS_SHOTS
names a folder."""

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
        page.settle(250)  # after a scroll the picture still held lines of what stood there before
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
            page.open('/p/thing/settings/jobs', '.add-set')
            page.do("button('Add from the catalogue').click()")
            _save(page, f'empty-{width}-{theme}')
            assert page.js("document.querySelectorAll('.job').length") == len(catalogue.jobs())
            assert not page.js("button('Save')")  # nothing here waits for a Save
            iphone = SWITCH % 'Crash search, iPhone'
            assert page.js(f'{iphone}.disabled')
            assert 'no machine of this project has that' in page.js(f"{iphone}.closest('.job').textContent")

            _ran(store)
            page.reload()
            page.wait("typeof button === 'function' && button('Add from the catalogue')")
            assert '3 findings' in page.js("row('Dead code').innerText")  # of the last one, before it opens
            page.do("await open_row('Dead code'); button('Add from the catalogue').click()")
            assert page.js(f"{SWITCH % 'Dead code'}.getAttribute('aria-checked')") == 'true'
            row = page.js("row('Dead code').textContent")
            assert 'In its last run 3 findings: 1 taken up, 1 dropped, 1 waiting' in row, row
            assert 'Nothing of it was added: no form.' in row, row  # as of one in a place outside
            assert page.js(FITS)
            _save(page, f'on-{width}-{theme}')
            page.js(f"{iphone}.scrollIntoView({{ block: 'center' }})")
            _save(page, f'lacks-{width}-{theme}')
            page.js("document.querySelector('.jobs').scrollIntoView()")
            _save(page, f'catalogue-{width}-{theme}')

            page.do(f'{SWITCH % "Planted bugs"}.click()')  # on at once, with what it proposes
            page.wait(f"{SWITCH % 'Planted bugs'}.getAttribute('aria-checked') === 'true'")
            assert not page.js("button('Save')")
            (_, one) = store.all('SELECT * FROM schedule ORDER BY made')
            assert (one['job'], one['look'], one['own_words']) == ('planted-bugs', '', '')
            assert (one['every'], one['at'], one['minutes'], one['cost']) == ('day', '01:30', 45, 3)
            assert page.js(FITS)

            _change_and_turn_off(page, store, f'{width}-{theme}')
        finally:
            page.close()


def _change_and_turn_off(page: HubPage, store: Store, name: str) -> None:
    text = "document.querySelector('.set.open details textarea')"
    own = 'What only holds for this project. Its session reads this beside the text of the job'
    # Another limit alone leaves the text that of Kairos; the text changed by hand is the job's own.
    page.wait("row('Planted bugs')")
    page.do("await open_row('Planted bugs'); type(field('At most this many minutes'), '20'); await pause();"
            f" type(field('{own}'), 'Not the scripts.')")  # fmt: skip
    assert 'Not saved: Planted bugs.' in page.js("document.querySelector('.unsaved').innerText")
    page.do("button('Save').click()")
    page.wait("!button('Save')")
    one = store.all('SELECT * FROM schedule ORDER BY made')[1]
    assert (one['minutes'], one['look'], one['own_words']) == (20, '', 'Not the scripts.')
    page.do("document.querySelector('.set.open summary').click(); await pause();"
            f" type({text}, 'Mine.'); {text}.scrollIntoView()")  # fmt: skip
    _save(page, f'text-{name}')
    page.do("button('Save').click()")
    page.wait("document.body.textContent.includes('It has a text of your own')")
    assert store.all('SELECT look FROM schedule ORDER BY made')[1]['look'] == 'Mine.'

    page.js('window.confirm = (said) => { window.asked = said; return true; }')
    page.do(f'{SWITCH % "Planted bugs"}.click()')
    page.wait(f"{SWITCH % 'Planted bugs'}.getAttribute('aria-checked') === 'false'")
    assert 'What you wrote for this project goes with it.' in page.js('window.asked')
    assert [one['job'] for one in store.all('SELECT job FROM schedule')] == ['dead-code']
