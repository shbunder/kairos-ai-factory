"""Lists are short (KAI-293). The overview, the tool `sessions` and a document stay under 100 KB however many
sessions and versions there are; an old version of a document comes when it is opened; what a machine takes
has an index; and what finished thirty days ago goes, while what a ticket shows stays."""

import json
import time
from pathlib import Path

import pytest
from chrome import Chromium, needs_chromium
from conftest import Hub, listening, until
from test_try_again_page import Page, owner_cookie
from test_why_not import tool
from websockets.sync.client import connect

from kairos import docs, hearing, tickets_write
from kairos.floor import jobs as floor_jobs
from kairos.floor import sessions as floor_sessions
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store, now
from kairos.who import OWNER

KB = 100_000
DAY = 86400.0
LONG = 'a word of a long answer that goes on and on, ' * 600  # about 27,000 signs, on one line


def seed_sessions(store: Store, project: str, count: int = 400, open_ones: int = 5) -> None:
    """`count` sessions of long words: the first `open_ones` at work, the rest finished, newest first."""
    at = now()
    with store.change():
        for n in range(count):
            state = 'working' if n < open_ones else 'ended'
            store.add(
                'sessions', id=f's-{n}', project=project, machine='box', role='builder', name='Builder',
                state=state, ours=1, said=f'{LONG}\nlast line {n}', started=at - 1000, updated=at - n,
                waiting='', folder='', branch=f'story/T-{n}', ticket=None,
            )  # fmt: skip


def test_the_overview_stays_under_100_kb_with_400_sessions_of_long_words(hub: Hub, project: str) -> None:
    seed_sessions(hub.store, project)
    answer = hub.web.get('/api/overview')
    assert answer.status_code == 200
    assert len(answer.content) < KB
    listed = answer.json()['sessions']
    assert len(listed) == 5 + floor_sessions.LISTED_ENDED  # what is open, and the last that finished
    assert all(len(one['said']) <= floor_sessions.SAID_LINE for one in listed)
    assert {one['said'] for one in listed if one['state'] == 'ended'} == {
        f'last line {n}' for n in range(5, 5 + floor_sessions.LISTED_ENDED)
    }  # what they said last, not what came before it


def test_the_overview_drops_what_finished_more_than_three_days_ago(hub: Hub, project: str) -> None:
    hub.store.add(
        'sessions', id='old', project=project, machine='box', role='builder', name='Builder', state='ended',
        ours=1, said='x', started=now() - 9 * DAY, updated=now() - 4 * DAY, folder='', branch='', waiting='',
    )  # fmt: skip
    assert [one['id'] for one in hub.web.get('/api/overview').json()['sessions']] == []


def test_the_tool_sessions_gives_what_is_open_and_only_asked_for_the_rest(hub: Hub, project: str) -> None:
    seed_sessions(hub.store, project)
    plain = tool(hub, 'sessions')
    assert [one['id'] for one in plain['sessions']] == [f's-{n}' for n in range(5)]
    assert 'branches' not in plain
    assert len(json.dumps(plain)) < KB
    asked = tool(hub, 'sessions', ended=True)
    assert len(asked['sessions']) == 5 + floor_sessions.LISTED_ENDED
    assert len(json.dumps(asked)) < KB
    assert all(len(one.get('said', '')) <= floor_sessions.SAID_LINE for one in asked['sessions'])


def test_the_tool_sessions_gives_only_the_branches_not_on_main_when_asked(hub: Hub, project: str) -> None:
    for name, ahead in (('story/on-main', 0), ('story/T-1', 2)):
        hub.store.add(
            'branches', project=project, machine='box', name=name,
            data={'ahead': ahead, 'behind': 0, 'at': now(), 'subject': 'work', 'files': []}, seen=now(),
        )  # fmt: skip
    assert 'branches' not in tool(hub, 'sessions')
    found = tool(hub, 'sessions', branches=True)
    assert [line['name'] for line in found['branches']] == ['story/T-1']


def test_a_document_of_100_versions_stays_under_100_kb(hub: Hub, project: str) -> None:
    bodies = {}
    for number in range(1, 101):
        bodies[number] = f'# Big\n\nversion {number}\n' + 'x' * 20_000
        docs.save(hub.store, OWNER, project, 'design/big', bodies[number])
    api = f'/api/projects/{project}/docs/design/big'

    shown = hub.web.get(api)
    assert shown.status_code == 200
    assert len(shown.content) < KB
    history = shown.json()['history']
    assert len(history) == 100 and all('body' not in one for one in history)  # the list, not the texts
    assert shown.json()['body'] == bodies[100]

    opened = hub.web.get(f'/api/projects/{project}/doc-versions/37/design/big')
    assert opened.status_code == 200
    assert opened.json()['body'] == bodies[37]
    assert len(opened.content) < KB
    assert hub.web.get(f'/api/projects/{project}/doc-versions/101/design/big').status_code == 404

    told = tool(hub, 'document', path='design/big')
    assert len(json.dumps(told)) < KB


def test_what_a_machine_takes_is_found_by_an_index(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[str, tuple]] = []
    real = store.all

    def watched(sql: str, *values: object) -> list:
        if 'FROM jobs' in sql:
            asked.append((sql, values))
        return real(sql, *values)

    monkeypatch.setattr(store, 'all', watched)
    hearing.offered(store, 'box', now())
    ((sql, values),) = asked
    plan = ' '.join(row['detail'] for row in real(f'EXPLAIN QUERY PLAN {sql}', *values))
    assert 'jobs_by_machine' in plan and 'SCAN jobs' not in plan


def test_finished_jobs_and_logs_of_thirty_days_ago_go_and_the_rest_stays(store: Store, project: str) -> None:
    at = now()
    store.add(
        'sessions', id='ended-long', project=project, machine='box', role='builder', name='B', state='ended',
        ours=1, started=at - 40 * DAY, updated=at - 40 * DAY, folder='', branch='', waiting='',
    )  # fmt: skip
    store.add(
        'sessions', id='ended-new', project=project, machine='box', role='builder', name='B', state='ended',
        ours=1, started=at - 20 * DAY, updated=at - 20 * DAY, folder='', branch='', waiting='',
    )  # fmt: skip
    store.add(
        'sessions', id='open', project=project, machine='box', role='builder', name='B', state='working',
        ours=1, started=at - 40 * DAY, updated=at - 40 * DAY, folder='', branch='', waiting='',
    )  # fmt: skip
    for session in ('ended-long', 'ended-new', 'open'):
        store.add('session_log', session=session, kind='said', text='words', at=at - 40 * DAY)
    for job, session, created in (
        ('old-done', 'ended-long', at - 40 * DAY),
        ('new-done', 'ended-new', at - 20 * DAY),
        ('open-done', 'open', at - 40 * DAY),
        ('linked', 'ended-long', at - 40 * DAY),
    ):
        store.add(
            'jobs', id=job, machine='box', kind='say', session=session, payload={}, state='done',
            created=created,
        )  # fmt: skip
    # waited 35 days for a machine that was off, and finished yesterday: thirty days count from the finish
    store.add(
        'jobs', id='waited', machine='box', kind='say', session='ended-new', payload={}, state='done',
        created=at - 35 * DAY, finished=at - DAY,
    )  # fmt: skip
    store.add(
        'jobs', id='finished-old', machine='box', kind='say', session='ended-new', payload={}, state='done',
        created=at - 35 * DAY, finished=at - 40 * DAY,
    )  # fmt: skip
    store.add('messages', project=project, who='owner', text='hi', at=at, job='linked')

    floor_jobs.tidy(store)

    kept = {r['id'] for r in store.all('SELECT id FROM jobs')}
    assert kept == {'new-done', 'open-done', 'linked', 'waited'}
    assert {r['session'] for r in store.all('SELECT session FROM session_log')} == {'ended-new', 'open'}
    assert store.one('SELECT id FROM sessions WHERE id = ?', 'ended-long') is not None  # the session stays


def test_the_clean_up_runs_once_a_day(store: Store, project: str) -> None:
    floor_jobs.tidy(store)  # nothing to do, and the day is marked
    store.add(
        'jobs', id='late', machine='box', kind='see', session=None, payload={}, state='done',
        created=now() - 40 * DAY,
    )  # fmt: skip
    floor_jobs.tidy(store)  # the same day: not yet
    assert store.one('SELECT id FROM jobs WHERE id = ?', 'late') is not None
    store.set('marks', {'project': '', 'name': 'tidied'}, value=now() - 2 * DAY)
    floor_jobs.tidy(store)
    assert store.one('SELECT id FROM jobs WHERE id = ?', 'late') is None


def test_a_tickets_activity_and_its_sessions_stay_after_thirty_days(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key='T-1')
    at = now()
    store.add(
        'sessions', id='old', project=project, ticket='T-1', machine='box', role='builder', name='B',
        state='ended', ours=1, started=at - 60 * DAY, updated=at - 60 * DAY, folder='', branch='', waiting='',
    )  # fmt: skip
    floor_jobs.tidy(store)
    assert store.one('SELECT id FROM sessions WHERE id = ?', 'old') is not None
    assert store.one('SELECT id FROM activity WHERE ticket = ?', 'T-1') is not None


@needs_chromium
def test_a_page_asks_for_the_overview_once_when_it_opens(
    chromium: Chromium, store: Store, project: str, tmp_path: Path
) -> None:
    """Counted on the real page in Chromium: the browser's own record of each request it sent."""
    cookie = owner_cookie(store, tmp_path)
    app = make_hub(Settings(data=tmp_path / 'hub', address='http://testserver'), store, ticks=3600)
    count = "performance.getEntriesByType('resource').filter((e) => e.name.endsWith('/api/overview')).length"
    with listening(app) as url:
        address, release = chromium.new_page()
        try:
            with connect(address, max_size=None) as ws:
                page = Page(ws)
                page.send('Page.enable')
                page.send('Network.setCookie', name='kairos', value=cookie, url=url, httpOnly=True,
                          sameSite='Strict')  # fmt: skip
                page.send('Page.navigate', url=f'{url}/')
                until(lambda: page.shows('Thing'), 30)
                time.sleep(1.5)  # a news event of the hub would have come by now
                assert page.js(count) == 1
        finally:
            release()
