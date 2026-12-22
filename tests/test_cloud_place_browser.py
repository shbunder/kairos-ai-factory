"""The owner chooses Claude's cloud through a machine that offers it, on the real settings page in Chromium.
The choice is saved as the agent's machine and program. A machine that does not offer it is not offered, and
a choice saved before shows its place and its sentence."""

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from chrome import Chromium, needs_chromium
from conftest import listening, until
from test_try_again_page import Page, owner_cookie
from websockets.sync.client import connect

from kairos import projects
from kairos.floor import sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store
from kairos.who import OWNER

pytestmark = needs_chromium

PLACE = "Claude's cloud"
BOX = {
    'name': 'Box', 'agents': ['claude-code', 'claude-cloud'], 'room': 5, 'repos': [],
    'where': {'claude-code': {'far': False, 'place': ''}, 'claude-cloud': {'far': True, 'place': PLACE}},
}  # fmt: skip
MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 5, 'repos': []}  # a runner that offers no place


WORKER = 'select[aria-label="Where Builder runs"]'  # the place of the builder, on the Agents tab


@contextmanager
def settings_page(
    store: Store,
    tmp_path: Path,
    chromium: Chromium,
    path: str = '/p/thing/settings/agents',
    ready: str = WORKER,
) -> Iterator[Page]:
    """The Agents part of the project's settings, as the owner sees it in Chromium, or the page at `path` once
    `ready` (a selector) is there."""
    cookie = owner_cookie(store, tmp_path)
    app = make_hub(Settings(data=tmp_path / 'hub', address='http://testserver'), store, ticks=3600)
    with listening(app) as url:
        address, release = chromium.new_page()
        try:
            with connect(address, max_size=None) as ws:
                page = Page(ws)
                page.send('Page.enable')
                page.send(
                    'Emulation.setDeviceMetricsOverride',
                    width=1440,
                    height=900,
                    deviceScaleFactor=1,
                    mobile=False,
                )
                page.send(
                    'Network.setCookie',
                    name='kairos',
                    value=cookie,
                    url=url,
                    httpOnly=True,
                    sameSite='Strict',
                )
                page.send('Page.navigate', url=f'{url}{path}')
                until(lambda: page.js(f'document.querySelector({json.dumps(ready)}) !== null'), 30)
                yield page
        finally:
            release()


def builder(store: Store) -> dict:
    return next(one for one in projects.get(store, 'thing')['settings']['agents'] if one['id'] == 'builder')


def options(page: Page) -> list[str]:
    return page.js(
        '[...document.querySelector(\'select[aria-label="Where Builder runs"]\').options]'
        '.map((o) => o.textContent)'
    )


def choose(page: Page, value: str) -> None:
    page.js(
        '(() => { const s = document.querySelector(\'select[aria-label="Where Builder runs"]\');'
        f" s.value = {json.dumps(value)}; s.dispatchEvent(new Event('change', {{bubbles: true}})); }})()"
    )


@needs_chromium
def test_the_owner_chooses_claude_s_cloud_through_a_machine_that_offers_it(
    store: Store, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    sessions.hello(store, 'box', BOX)
    sessions.hello(store, 'mac', MAC)
    with settings_page(store, tmp_path, chromium) as page:
        listed = options(page)
        assert f'{PLACE}, through Box' in listed, listed
        assert not any('through Mac' in one for one in listed), listed  # Mac offers no place
        choose(page, 'box|claude-cloud')
        page.press('Save')
        until(lambda: builder(store).get('runs') == 'claude-cloud', 30)
        assert (builder(store)['machine'], builder(store)['runs']) == ('box', 'claude-cloud')
        # The same page again: the saved choice shows as it is, with its sentence.
        page.send('Page.reload')
        until(lambda: options(page), 30)
        shown = page.js('document.querySelector(\'select[aria-label="Where Builder runs"]\').value')
        assert shown == 'box|claude-cloud', shown
        assert page.shows("has none of the factory's tools")


@needs_chromium
def test_saving_a_choice_made_before_unchanged_changes_nothing(
    store: Store, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    sessions.hello(store, 'box', BOX)
    agents = [
        {**one, 'machine': 'box', 'runs': 'claude-cloud'} if one['id'] == 'builder' else one
        for one in projects.get(store, 'thing')['settings']['agents']
    ]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})
    before = projects.get(store, 'thing')
    with settings_page(store, tmp_path, chromium) as page:
        shown = page.js('document.querySelector(\'select[aria-label="Where Builder runs"]\').value')
        assert shown == 'box|claude-cloud', shown
        page.press('Save')
        time.sleep(2)  # a save that changed nothing has nothing to wait for
    after = projects.get(store, 'thing')
    assert after['settings'] == before['settings']
