"""At work on the page (KAI-393): the time line of a full and a quiet day, and one session that reads as what
Claude said, with its steps folded into one line between two sentences. And the pictures of both days."""

import base64
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import at_work_data
import pytest
from chrome import Chromium, needs_chromium
from hub_page import HubPage

from kairos.floor import sessions as floor_sessions
from kairos.store import Store

TEXT = 'document.querySelector(".main").innerText'


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[Callable[..., HubPage]]:
    made: list[HubPage] = []

    def open_page(width: int = 1440, height: int = 900, theme: str = 'light') -> HubPage:
        made.append(HubPage(chromium, address, store, width, height, theme))
        return made[-1]

    yield open_page
    for one in made:
        one.close()


def _rows(one: HubPage) -> list[str]:
    return one.js(
        '[...document.querySelectorAll(".tl-grid .tl-row, .tl-grid .tl-head")]'
        '.map((r) => r.innerText.replace(/\\s+/g, " ").trim())'
    )


@needs_chromium
def test_a_full_day_stands_on_one_time_line(page: Callable[..., HubPage], store: Store, project: str) -> None:
    at_work_data.full(store, project)
    one = page()
    one.open('/p/thing/sessions', '.tl-row')
    text = one.js(TEXT)
    assert '8 of 10 places in use' in text and '5 for Bakery, 3 for others' in text and '10 places' in text
    rows = _rows(one)
    # What waits for you comes first, then each machine with its tickets, then the other projects on it.
    assert rows[0] == 'Waits for you 1'
    assert rows[1].startswith('The baker answers in the conversation with a card Your answer 1 h 18')
    assert rows[2] == 'MacBook 5 of 5'
    assert [r.split(' Builder')[0].split(' Reviewer')[0].split(' make land')[0] for r in rows[3:6]] == [
        'The phone keeps a copy of the orders', 'A customer adds a photo, a file or a scan',
        'The till keeps its link to the server',
    ]  # fmt: skip
    assert rows[6] == 'Orchard: Harvest report per field, and 1 more Builders 1 h 54'
    assert rows[7] == 'Server 3 of 5'
    assert rows[-2] == 'Finished 9' and rows[-1].startswith(
        'Last: What is said on one phone shows on the other'
    )
    assert 'make land 3 min' in rows[3]
    waits = '.tl-grid a.tl-row'
    assert one.js(f'document.querySelector("{waits}").querySelectorAll(".bar.you").length') == 1
    assert (
        one.js(f'document.querySelector("{waits}").querySelectorAll(".wave").length') == 0
    )  # bronze, no wave
    assert one.js('document.querySelectorAll(".tl-grid .back").length') == 4  # came back
    assert one.js('document.querySelectorAll(".tl-grid .stone").length') == 9
    assert (
        ('Tonight' in text or 'Coming' in text)
        and 'Flaky tests' in text
        and 'Planted bugs' in text
        and 'Orchestrator’s log' in text
    )
    # Every row says in words what its bars show.
    said = one.js(
        '[...document.querySelectorAll(".tl-grid a.tl-row .tl")].map((t) => t.getAttribute("aria-label"))'
    )
    assert said[0].startswith('At work for') and 'waited 1 h 18 for you' in said[0]
    assert 'came back once' in said[1] and said[1].endswith('at work now')


@needs_chromium
def test_a_quiet_day_says_why_in_one_sentence(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    at_work_data.quiet(store, project)
    one = page()
    one.open('/p/thing/sessions', '.tl-quiet')
    assert (
        one.js('document.querySelector(".tl-quiet").innerText')
        == 'Nothing is at work now, though 1 ticket waits.'
    )
    assert '0 of 10 places in use' in one.js(TEXT)
    assert one.js('document.querySelectorAll(".tl-grid .stone").length') == 9


def _parts(one: HubPage) -> list[str]:
    return one.js(
        '[...document.querySelectorAll(".log > *")]'
        '.map((p) => p.querySelector("summary")?.innerText ?? p.innerText)'
    )


@needs_chromium
def test_a_session_reads_as_what_claude_said_with_its_steps_in_one_line(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    at_work_data.full(store, project)
    one = page()
    one.open('/p/thing/sessions/e1', '.log details.steps')
    assert _parts(one)[:5] == [
        'I read the ticket and how the last version went out. The calendars need a new field in the kit, so '
        'this is '
        'version 0.5.0.',
        'Looked in 9 files ›',
        'The template still names 0.4.0 in two places. I change both and run its tests.',
        'Changed 2 files, ran the tests: 212 passed ›',
        'Now the text of the release.',
    ]
    # It opens to all of it.
    one.do('document.querySelector(".log details.steps summary").click()')
    steps = one.js(
        '[...document.querySelector(".log details.steps[open]").querySelectorAll("li")]'
        '.map((l) => l.innerText)'
    )
    assert len(steps) == 9 and steps[0] == 'Read CHANGES.md'
    # The list at the left is the shared one, with the sessions at work now.
    assert one.js('document.querySelector(".subs.wide nav .item.on").innerText').startswith(
        'Release the next kit version'
    )


@needs_chromium
def test_lines_that_come_in_are_added_without_the_page_jumping_and_what_failed_is_said(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    at_work_data.full(store, project)
    one = page(1440, 600)
    one.open('/p/thing/sessions/e1', '.log details.steps')
    one.do('document.querySelector(".log").scrollTop = 0')
    where = (
        'JSON.stringify([document.querySelector(".log").scrollTop,'
        ' ...[...document.querySelectorAll(".log > *")].slice(0, 4)'
        '.map((p) => Math.round(p.getBoundingClientRect().top))])'
    )
    before = one.js(where)
    news = {
        'lines': [
            {'kind': 'tool', 'step': 'run', 'text': 'Bash git tag v0.5.0', 'mark': 'm1'},
            {'kind': 'tool', 'step': 'failed', 'text': 'fatal: tag v0.5.0 already exists', 'mark': 'm2'},
            *({'kind': 'tool', 'step': 'dance', 'text': f'Dance {n}', 'mark': f'm{n + 3}'} for n in range(2)),
            {'kind': 'tool', 'text': 'Older a runner that names no step', 'mark': 'm9'},
        ]
    }
    floor_sessions.heard(store, 'srv', 'e1', news)
    one.wait('document.querySelectorAll(".log details.steps").length === 3')
    assert one.js(where) == before  # nothing above moved
    last = one.js(
        '[...document.querySelectorAll(".log details.steps")].at(-1).querySelector("summary").innerText'
    )
    assert last == 'Ran 1 command, 1 step failed, 3 other steps ›'
    assert one.js('[...document.querySelectorAll(".log details.steps")].at(-1).classList.contains("failed")')
    one.do('[...document.querySelectorAll(".log details.steps summary")].at(-1).click()')
    shown = one.js('[...document.querySelectorAll(".log details.steps")].at(-1).innerText')
    assert 'fatal: tag v0.5.0 already exists' in shown and 'Dance 1' in shown and 'Older a runner' in shown
    # More comes in the same fold: it grows, and stays one line, in its place, for who reads further up. (Who
    # reads at the end goes on with it, as before.)
    one.do('document.querySelector(".log").scrollTop = 0')
    one.settle()
    before = one.js(where)
    floor_sessions.heard(
        store, 'srv', 'e1', {'lines': [{'kind': 'tool', 'step': 'read', 'text': 'Read a.txt', 'mark': 'm10'}]}
    )
    one.wait(
        '[...document.querySelectorAll(".log details.steps summary")].at(-1)'
        '.innerText.startsWith("Looked in 1 file")'
    )
    assert one.js(where) == before
    assert one.js(
        '[...document.querySelectorAll(".log details.steps")].at(-1).open'
    )  # what was open stays open


@needs_chromium
def test_on_a_phone_the_bars_stand_under_their_hours_and_a_session_has_the_whole_width(
    page: Callable[..., HubPage], store: Store, project: str
) -> None:
    at_work_data.full(store, project)
    one = page(390, 844)
    one.open('/p/thing/sessions', '.tl-row')
    edges = (
        '(() => {{ const at = document.querySelector("{0}").getBoundingClientRect();'
        ' return [Math.round(at.left), Math.round(at.right)]; }})()'
    )
    lines = (
        '[...new Set([...document.querySelectorAll(".tl-row .tl")]'
        '.map((t) => t.getBoundingClientRect())'
        '.map((at) => `${Math.round(at.left)} ${Math.round(at.right)}`))]'
    )
    left, right = one.js(edges.format('.fill'))
    assert one.js(lines) == [f'{left} {right}']  # every row, and the stones of what was finished
    # The first hour is whole, also when it is the first moment of the line.
    hours = '[...document.querySelectorAll(".tl-hours .on span")].map((h) => h.getBoundingClientRect().left)'
    assert min(one.js(hours)) >= one.js(edges.format('.fill'))[0] - 2
    one.open('/p/thing/sessions/e1', '.log details.steps')
    left, right = one.js(edges.format('.split > section'))
    assert right - left > 360


@needs_chromium
def test_no_hour_runs_into_the_time_of_now(page: Callable[..., HubPage], store: Store, project: str) -> None:
    at_work_data.full(store, project)
    one = page(1000, 900)
    one.open('/p/thing/sessions', '.tl-row')
    ends = '[...document.querySelectorAll(".tl-hours .on span")].map((h) => h.getBoundingClientRect().right)'
    assert max(one.js(ends)) < one.js(
        'document.querySelector(".tl-hours .tl-now").getBoundingClientRect().left'
    )


# The pictures, for the page "The new look": made when KAIROS_PICTURES names a folder.

SIZES = [(1440, 900), (1000, 900), (390, 844)]


@needs_chromium
@pytest.mark.skipif(not os.environ.get('KAIROS_PICTURES'), reason='pictures are made on request')
@pytest.mark.parametrize('day', ['full', 'quiet', 'session'])
def test_pictures(store: Store, project: str, address: str, chromium: Chromium, day: str) -> None:
    folder = Path(os.environ['KAIROS_PICTURES'])
    folder.mkdir(parents=True, exist_ok=True)
    getattr(at_work_data, 'quiet' if day == 'quiet' else 'full')(store, project)
    path = '/p/thing/sessions/e1' if day == 'session' else '/p/thing/sessions'
    for width, height in SIZES:
        for theme in ('light', 'dark'):
            one = HubPage(chromium, address, store, width, height, theme)
            one.open(path, '.log' if day == 'session' else '.tl-grid')
            one.settle(300)
            one.js('document.querySelectorAll(".wave").forEach((w) => { w.style.animation = "none"; })')
            shot = one.send('Page.captureScreenshot', format='png')
            (folder / f'{day}-{width}-{theme}.png').write_bytes(base64.b64decode(shot['data']))
            words = one.js('document.querySelector(".split > section, .at-work")?.innerText ?? ""')
            (folder / f'{day}-{width}-{theme}.json').write_text(json.dumps({'words': len(words.split())}))
            one.close()  # one browser page at a time
