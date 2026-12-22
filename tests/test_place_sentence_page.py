"""A ticket says in one sentence where its work runs, or why it waits, in Chromium: wide and narrow, light and
dark, with the words whole on the screen. The pictures are saved when KAIROS_SHOTS names a folder."""

import base64
import json
import os
from pathlib import Path

import pytest
import test_asks_stay
from chrome import Chromium
from test_asks_stay import Browser, needs_chromium
from test_time_page import APP

RUNS = 'Runs on the Mac: it needs xcodebuild.'
WAITS = 'Waits for the Mac: it needs xcodebuild, and both places there are taken.'
STARTED = [
    {
        'id': 1, 'project': 'thing', 'ticket': 'T-1', 'kind': 'start', 'by': 'Kairos', 'at': 1797943599,
        'speaker': 'kairos', 'names': {}, 'words': '', 'ask': None, 'invited': '',
        'text': f'A builder starts. {RUNS}',
    }
]  # fmt: skip
WAITING = {'rule': 'room', 'text': WAITS, 'starts': False}


def page(path: str, why: dict | None, activity: list, theme: str = 'light') -> str:
    """The whole app with the hub's answers faked: the ticket T-1, with its activity and why it waits.
    The look is saved before the app starts, so that the theme it draws is the one asked for."""
    text = APP.replace('activity: []', f'activity: {json.dumps(activity)}')
    look = json.dumps({'theme': theme, 'right': False, 'notify': False})
    text = text.replace(
        '<head>', f'<head><script>localStorage.setItem("kairos.look", {json.dumps(look)});</script>', 1
    )
    return (
        text.replace('why: null', f'why: {json.dumps(why)}')
        .replace('__PATH__', json.dumps(path))
        .replace(
            '__TIME__', '{working: 0, checks: 0, waiting: 0, held: 0, gap: 0, running: false, unmeasured: 0}'
        )
    )


def _save(one: Browser, name: str) -> None:
    folder = os.environ.get('KAIROS_SHOTS')
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    shot = one.send('Page.captureScreenshot', format='png')['data']
    (Path(folder) / f'{name}.png').write_bytes(base64.b64decode(shot))


@needs_chromium
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_a_started_ticket_says_where_it_runs_in_one_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int, theme: str
) -> None:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page('/p/thing/board/T-1', None, STARTED, theme))
    one = Browser(tmp_path / 'started', width, height, theme, chromium)
    try:
        one.wait("document.body.innerText.includes('Runs on the Mac')")
        fits = one.js('document.documentElement.scrollWidth <= innerWidth')
        _save(one, f'ticket-runs-{width}-{theme}')
    finally:
        one.close()
    assert fits, (width, theme)


@needs_chromium
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_a_waiting_ticket_says_why_in_one_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium, width: int, height: int
) -> None:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', page('/p/thing/board/T-1', WAITING, []))
    one = Browser(tmp_path / 'waiting', width, height, 'light', chromium)
    try:
        one.wait(f'document.body.innerText.includes({json.dumps(WAITS)})')
        fits = one.js('document.documentElement.scrollWidth <= innerWidth')
        _save(one, f'ticket-waits-{width}')
    finally:
        one.close()
    assert fits, (width,)
