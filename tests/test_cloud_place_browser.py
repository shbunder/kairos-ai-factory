"""The owner chooses Claude's cloud through a machine that offers it, on the real settings page in Chromium.
The choice is saved as the agent's machine and program. A machine that does not offer it is not offered, and
a choice saved before shows its place and its sentence."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from chrome import Chromium, devtools, needs_chromium
from conftest import listening, until
from test_try_again_page import Page, owner_cookie

from kairos.floor import scene
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store

pytestmark = needs_chromium

PLACE = "Claude's cloud"
BOX = {
    'name': 'Box', 'agents': ['claude-code', 'claude-cloud'], 'room': 5, 'repos': [],
    'where': {'claude-code': {'far': False, 'place': ''}, 'claude-cloud': {'far': True, 'place': PLACE}},
}  # fmt: skip
MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 5, 'repos': []}  # a runner that offers no place


@contextmanager
def settings_page(
    store: Store,
    tmp_path: Path,
    chromium: Chromium,
    path: str = '/p/thing/settings/agents',
    ready: str = '.set',
    width: int = 1440,
    height: int = 900,
) -> Iterator[Page]:
    """The Agents part of the project's settings, as the owner sees it in Chromium, or the page at `path` once
    `ready` (a selector) is there."""
    cookie = owner_cookie(store, tmp_path)
    app = make_hub(Settings(data=tmp_path / 'hub', address='http://testserver'), store, ticks=3600)
    with listening(app) as url:
        address, release = chromium.new_page()
        try:
            with devtools(address) as ws:
                page = Page(ws)
                page.send('Page.enable')
                page.send(
                    'Emulation.setDeviceMetricsOverride',
                    width=width,
                    height=height,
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
                until(lambda: page.js(f'document.querySelector({json.dumps(ready)}) !== null'))
                yield page
        finally:
            release()


def test_the_owner_sets_the_places_in_the_cloud_on_the_settings_page_and_it_is_kept(
    store: Store, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    floor_sessions.hello(store, 'mac', MAC)
    with settings_page(store, tmp_path, chromium, path='/settings', ready='.outside-places') as page:
        page.js('document.querySelector(".outside-places .set-line").click()')
        until(lambda: page.js('document.querySelector("#outside-places") !== null'))
        assert page.js('document.querySelector("#outside-places").value') == '8'
        assert page.shows(f'Sessions at once in {PLACE}')
        page.js(
            'const field = document.querySelector("#outside-places");'
            ' field.value = "3"; field.dispatchEvent(new Event("input", { bubbles: true }));'
            ' field.dispatchEvent(new Event("change", { bubbles: true }));'
        )
        until(lambda: scene.outside_room(store) == 3, 10)
        page.send('Page.captureScreenshot')  # the field draws, at 1440 pixels wide


def test_an_emptied_number_of_places_in_the_cloud_saves_nothing_and_shows_the_kept_number_again(
    store: Store, tmp_path: Path, chromium: Chromium
) -> None:
    """Empty is no number: read as 0 it would send no work there at all."""
    floor_sessions.hello(store, 'box', BOX)
    with settings_page(store, tmp_path, chromium, path='/settings', ready='.outside-places') as page:
        page.js('document.querySelector(".outside-places .set-line").click()')
        until(lambda: page.js('document.querySelector("#outside-places") !== null'))
        page.js(
            'const field = document.querySelector("#outside-places"); field.value = "";'
            ' field.dispatchEvent(new Event("input", { bubbles: true }));'
        )
        page.js(
            'document.querySelector("#outside-places").dispatchEvent(new Event("change", { bubbles: true }))'
        )
        until(lambda: page.js('document.querySelector("#outside-places").value') == '8', 10)
        assert scene.outside_room(store) == 8


def test_without_a_place_outside_the_settings_page_shows_no_number_for_it(
    store: Store, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'mac', MAC)
    with settings_page(store, tmp_path, chromium, path='/settings', ready='.machine') as page:
        assert page.js('document.querySelector(".outside-places")') is None
