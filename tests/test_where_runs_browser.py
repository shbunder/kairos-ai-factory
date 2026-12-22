"""Where work runs, as the owner sees it in Chromium: the project's place is on the Agents tab and not on the
Project tab, an agent's empty choice says what it comes to, and a machine's card says its places and what it
offers outside itself."""

import json
from pathlib import Path

from chrome import Chromium, needs_chromium
from test_cloud_place_browser import BOX, MAC, WORKER, settings_page

from kairos.floor import sessions as floor_sessions

PROJECT_PLACE = 'select[aria-label="Where the project runs"]'


@needs_chromium
def test_the_agents_tab_holds_the_projects_place_and_each_default_says_what_it_comes_to(
    store: object, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    floor_sessions.hello(store, 'mac', MAC)
    with settings_page(store, tmp_path, chromium) as page:
        assert page.js(f'document.querySelector({json.dumps(PROJECT_PLACE)}) !== null')
        assert page.shows('Where the project runs')
        first = page.js(f'document.querySelector({json.dumps(WORKER)}).options[0].textContent')
        assert first == 'As the project: Any that is on', first


@needs_chromium
def test_the_project_tab_no_longer_holds_its_place(
    store: object, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    with settings_page(store, tmp_path, chromium, path='/p/thing/settings', ready='input.mono') as page:
        assert page.js(f'document.querySelector({json.dumps(PROJECT_PLACE)}) === null')
        assert not page.shows('Runs on, also for the orchestrator')


@needs_chromium
def test_a_machine_card_says_its_places_and_what_it_offers_outside_itself(
    store: object, project: str, tmp_path: Path, chromium: Chromium
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    with settings_page(store, tmp_path, chromium, path='/', ready='.machines') as page:
        assert page.shows('5 places for sessions')
        assert page.shows("Also offers Claude's cloud, outside itself")
