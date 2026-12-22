"""The owner chooses Claude's cloud through a machine that offers it, on the real settings page in Chromium.
The choice is saved as the agent's machine and program. A machine that does not offer it is not offered, and
a choice saved before shows its place and its sentence."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from chrome import Chromium, needs_chromium
from conftest import listening, until
from test_try_again_page import Page, owner_cookie
from websockets.sync.client import connect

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
    ready: str = 'table.table',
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
            with connect(address, max_size=None) as ws:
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
                until(lambda: page.js(f'document.querySelector({json.dumps(ready)}) !== null'), 30)
                yield page
        finally:
            release()
