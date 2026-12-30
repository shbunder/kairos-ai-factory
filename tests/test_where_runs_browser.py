"""Where a session runs, as the owner sees it in Chromium: the settings have no place to choose, not for the
project and not for an agent, and a machine's card says its places and what it offers outside itself. Wide and
narrow; the pictures are saved when KAIROS_SHOTS names a folder."""

import base64
import os
from pathlib import Path

import pytest
from chrome import Chromium, needs_chromium
from conftest import until
from test_cloud_place_browser import BOX, MAC, settings_page

from kairos.floor import sessions as floor_sessions

SIZES = [(1440, 900), (390, 844)]  # wide and narrow


def _save(page, name: str) -> None:
    folder = os.environ.get('KAIROS_SHOTS')
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    shot = page.send('Page.captureScreenshot', format='png')['data']
    (Path(folder) / f'{name}.png').write_bytes(base64.b64decode(shot))


@needs_chromium
@pytest.mark.parametrize('width,height', SIZES)
def test_the_agents_tab_has_no_place_to_choose_and_keeps_the_coding_agent(
    store: object, project: str, tmp_path: Path, chromium: Chromium, width: int, height: int
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    floor_sessions.hello(store, 'mac', MAC)
    with settings_page(store, tmp_path, chromium, width=width, height=height) as page:
        page.js("document.querySelectorAll('.set-line')[0].click()")  # the coding agent of the project
        choice = 'document.querySelector(\'select[aria-label="Coding agent, for the project"]\') !== null'
        until(lambda: page.js(choice))
        page.js(
            "[...document.querySelectorAll('.set-line')].find((r) => r.innerText.startsWith('Builder'))"
            '.click()'
        )
        until(lambda: page.shows('Works with'))
        heads = page.js("[...document.querySelectorAll('.lab > span')].map((t) => t.textContent)")
        assert 'Runs on' not in heads and 'Works with' in heads, heads
        assert not page.shows('Where the project runs') and not page.shows('Runs on')
        assert page.js('document.documentElement.scrollWidth <= innerWidth')
        _save(page, f'settings-agents-{width}')


@needs_chromium
def test_the_project_tab_holds_no_place(
    store: object, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    with settings_page(store, tmp_path, chromium, path='/p/thing/settings', ready='.set') as page:
        assert not page.shows('Where the project runs') and not page.shows('Runs on')


@needs_chromium
def test_a_machine_card_says_its_places_and_what_it_offers_outside_itself(
    store: object, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    with settings_page(store, tmp_path, chromium, path='/settings', ready='.machine') as page:
        page.js('document.querySelector(".machine .set-line").click()')
        until(lambda: page.shows('places for sessions'))
        assert page.shows('5 places for sessions')
        assert page.shows("Also offers Claude's cloud, outside itself")
