"""A job that looks only at new code does not start when nothing landed since its last look (KAI-422)."""

from pathlib import Path

import pytest
from chrome import Chromium, needs_chromium
from conftest import listening
from hub_page import HubPage
from test_catalogue import FULL, turn_on

from kairos import catalogue, projects, schedule
from kairos.floor import jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Row, Store, now
from kairos.who import OWNER

SAID = 'Nothing new landed since 28 December, so it did not start.'
THEN = 1798441200.0  # 28 December 2026 at 07:00 UTC


@pytest.fixture
def box(store: Store, project: str) -> Store:
    floor_sessions.hello(store, 'box', FULL)
    return store


def at(store: Store, commit: str) -> None:
    """The machine tells where the main branch is."""
    store.put(
        'branches', ('project', 'machine', 'name'), project='thing', machine='box', name='main', seen=now(),
        data={'name': 'main', 'commit': commit, 'at': 1},
    )  # fmt: skip


def comes(store: Store, one: Row) -> list[str]:
    """Its time comes: the sessions that start."""
    store.set('schedule', {'id': one['id']}, due=now() - 1)
    return schedule.start(store)


def look(store: Store, one: Row, state: str = 'ended') -> str:
    (id,) = comes(store, one)
    floor_sessions.end(store, id, state)
    return id


def listed(store: Store) -> Row:
    (one,) = schedule.every(store, OWNER, 'thing')['lines']
    return one


def test_only_the_two_jobs_that_look_at_new_code_say_so() -> None:
    assert {id for id, job in catalogue.jobs().items() if job['new']} == {'planted-bugs', 'security'}


@pytest.mark.parametrize('job', ['planted-bugs', 'security'])
def test_it_does_not_start_where_its_last_look_was_and_goes_on_to_its_next_time(box: Store, job: str) -> None:
    at(box, 'aaa')
    one = turn_on(box, job)
    look(box, one)  # the first run always starts
    box.set('sessions', {'schedule': one['id']}, started=THEN)
    assert comes(box, one) == []
    line = listed(box)
    assert line['skipped'] == SAID and line['why'] == ''
    assert line['due'] == schedule.next_time(line, now()) > now()

    at(box, 'bbb')
    assert schedule.start(box) == []  # at its time, not at once when something lands
    assert len(comes(box, one)) == 1
    assert listed(box)['skipped'] == ''


def test_the_day_is_that_of_the_time_zone_of_the_line(box: Store) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'security', zone='Pacific/Kiritimati')
    look(box, one)
    box.set('sessions', {'schedule': one['id']}, started=THEN + 6 * 3600)
    comes(box, one)
    assert 'since 29 December,' in listed(box)['skipped']


@pytest.mark.parametrize('how', ['failed', 'limit', 'stopped'])
def test_a_session_that_did_not_finish_did_not_look(box: Store, how: str) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'security')
    look(box, one)
    box.set('sessions', {'schedule': one['id']}, started=THEN)
    at(box, 'bbb')
    (id,) = comes(box, one)
    jobs.take(box, 'box')
    if how == 'limit':
        box.run('UPDATE sessions SET started = started - 90 * 60 WHERE id = ?', id)
        schedule.hold(box)
    elif how == 'stopped':
        floor_sessions.stop(box, OWNER, id)
    floor_sessions.end(box, id, 'failed' if how == 'failed' else 'ended')

    assert len(comes(box, one)) == 1
    (told,) = [job for job in jobs.take(box, 'box') if job['kind'] == 'start']
    # and what that one left is told to be looked at, else nobody ever does
    assert 'The last one that finished its look started on 28 December 2026 at 07:00 UTC' in told['prompt']


def test_after_a_first_session_that_failed_the_next_works_as_the_first(box: Store) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'security')
    look(box, one, 'failed')
    jobs.take(box, 'box')
    assert len(comes(box, one)) == 1
    (told,) = [job for job in jobs.take(box, 'box') if job['kind'] == 'start']
    assert 'No session of this line has finished its look yet' in told['prompt']


def test_it_starts_when_no_machine_told_the_commit(box: Store) -> None:
    one = turn_on(box, 'security')
    look(box, one)
    look(box, one)  # not known then, nor now
    at(box, 'aaa')
    look(box, one)  # not known at the last look
    box.run('DELETE FROM branches')
    look(box, one)  # not known now


def test_a_job_that_does_not_say_it_starts_as_today(box: Store) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'dead-code')
    look(box, one)
    look(box, one)


def test_a_text_written_by_hand_may_ask_for_more_so_it_starts(box: Store) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'security')
    look(box, one)
    schedule.change(box, OWNER, 'thing', one['id'], {'look': 'Every way in, old or new.'})
    look(box, one)


def test_a_skipped_time_is_no_run_no_failure_and_wakes_nobody(box: Store) -> None:
    projects.update(box, OWNER, 'thing', settings={'coordinator': True})
    at(box, 'aaa')
    one = turn_on(box, 'security')
    look(box, one)
    floor_orchestrator.wake(box)
    before = box.all('SELECT * FROM activity'), box.all('SELECT * FROM sessions'), listed(box)
    for _ in range(4):
        assert comes(box, one) == []
    assert box.all('SELECT * FROM activity') == before[0]
    assert box.all('SELECT * FROM sessions') == before[1]
    assert floor_orchestrator.wake(box) == []
    line = listed(box)
    assert (line['found'], line['last'], line['stuck']) == (before[2]['found'], before[2]['last'], False)
    assert line['found']['runs'] == 1


def test_an_open_list_hears_of_it(box: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'security')
    look(box, one)
    told: list[tuple[str, str]] = []
    monkeypatch.setattr(box, 'tell', lambda project, what: told.append((project, what)))
    comes(box, one)
    assert told == [('thing', 'schedule')]


@needs_chromium
@pytest.mark.parametrize(('width', 'height'), [(1440, 900), (390, 844)])
def test_the_page_of_the_jobs_says_it(
    box: Store, tmp_path: Path, chromium: Chromium, width: int, height: int
) -> None:
    at(box, 'aaa')
    one = turn_on(box, 'security')
    look(box, one)
    left = 'Nothing of it was added: no form.'  # of the last session: it stays in sight beside this
    box.set('sessions', {'schedule': one['id']}, started=THEN, most={'left': left})
    comes(box, one)
    with listening(make_hub(Settings(data=tmp_path / 'data'), box, ticks=3600)) as address:
        page = HubPage(chromium, address, box, width, height, 'light')
        try:
            page.open('/p/thing/settings/jobs', '.add-set')
            row = page.js("row('Security of what changed').innerText")
            assert SAID in row and left in row, row
            assert not page.js("!!row('Security of what changed').querySelector('.c-trouble')")
            assert page.js('document.documentElement.scrollWidth <= innerWidth')
        finally:
            page.close()
