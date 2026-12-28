"""Yesterday on the first page: what landed, what was decided without the owner, what failed and what waits,
as the board's history has it. Each rule has a test here that fails without it."""

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from conftest import AGENT, Hub, People
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)
from test_home_projects_row import _overview, _project

from kairos import asks, clock, decisions, summary, tickets, tickets_move, tickets_write
from kairos.floor import sessions
from kairos.store import Row, Store
from kairos.who import KAIROS, OWNER, Who

HOUR = 3600.0
TODAY = datetime(2026, 12, 24).timestamp()  # midnight, by the clock of the hub
NOON = datetime(2026, 12, 23, 12).timestamp()  # of the day before
BEFORE = datetime(2026, 12, 22, 23, 59).timestamp()


@pytest.fixture(autouse=True)
def at(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, 'now', lambda: TODAY + 9 * HOUR)


def told(store: Store) -> Row:
    return summary.yesterday(store, 'thing')


def ticket(store: Store, key: str, **more: Any) -> str:
    tickets_write.add(store, OWNER, 'thing', f'Work {key}', key=key, **more)
    return key


def move(store: Store, key: str, state: str, when: float, who: Who = OWNER) -> None:
    tickets_move.move(store, who, 'thing', key, state, why='checked by hand')
    store.run('UPDATE activity SET at = ? WHERE id = (SELECT MAX(id) FROM activity)', when)


def decide(store: Store, what: str, when: float, who: Who = AGENT) -> str:
    id = decisions.record(store, who, 'thing', what, 'It is simpler')['id']
    store.run('UPDATE decisions SET at = ? WHERE id = ?', when, id)
    return id


def result(store: Store, session: str, key: str, outcome: str, why: str, when: float) -> None:
    store.add(
        'results', session=session, project='thing', ticket=key, outcome=outcome, summary=why, at=when
    )  # fmt: skip


def test_a_quiet_day_has_its_date_and_nothing_else(store: Store, project: str) -> None:
    none = {'n': 0, 'rows': []}
    assert told(store) == {
        'day': '2026-12-23', 'landed': none, 'decided': none, 'failed': none, 'waits': none
    }  # fmt: skip


def test_landed_is_what_the_history_moved_to_done_that_day(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2', 'T-3', 'T-4', 'T-5', 'T-6'):
        ticket(store, key)
    move(store, 'T-1', 'done', NOON)
    move(store, 'T-2', 'done', BEFORE)  # the day before
    move(store, 'T-3', 'done', TODAY)  # midnight is today
    move(store, 'T-4', 'dropped', NOON)  # given up is not landed
    move(store, 'T-5', 'done', NOON)
    move(store, 'T-5', 'building', NOON + 1)  # sent back the same day
    move(store, 'T-6', 'done', TODAY - 1, who=KAIROS)  # a step of the project moves it: that lands too
    assert told(store)['landed'] == {
        'n': 2,
        'rows': [{'ticket': 'T-1', 'title': 'Work T-1'}, {'ticket': 'T-6', 'title': 'Work T-6'}],
    }


def test_decided_without_the_owner_says_by_whom(store: Store, project: str) -> None:
    decide(store, 'Use one table', NOON)
    decide(store, 'Earlier', BEFORE)
    decide(store, 'Later', TODAY)
    decide(store, 'By the owner', NOON, who=OWNER)
    ask = asks.add(store, AGENT, project, 'One list or two?', options=['One', 'Two'])
    decisions.from_answer(store, OWNER, asks.answer(store, OWNER, ask['id'], 'One'))
    store.run('UPDATE decisions SET at = ? WHERE ask IS NOT NULL', NOON)
    decisions.by_rule(store, project, 'most', 'The ceiling', 'Nothing more starts', 'It had 6', None)
    store.run("UPDATE decisions SET at = ? WHERE by_kind = 'rule'", NOON + 1)
    wrong = decide(store, 'Use two hubs', NOON + 2)
    decisions.overturn(store, OWNER, wrong, 'One hub')
    assert [(r['what'], r['by'], r['overturned']) for r in told(store)['decided']['rows']] == [
        ('Use one table', 'a laptop', False),
        ('Nothing more starts', 'The ceiling', False),
        ('Use two hubs', 'a laptop', True),
    ]


def test_a_ticket_that_failed_stands_once_with_its_last_reason(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        ticket(store, key)
    result(store, 'a', 'T-1', 'failed', 'The first reason.', NOON)
    result(store, 'b', 'T-1', 'could_not_run', 'The last reason.', NOON + 1)
    result(store, 'c', 'T-2', 'success', 'It works.', NOON)
    result(store, 'd', 'T-3', 'failed', 'Too early.', BEFORE)
    result(store, 'e', 'T-3', 'failed', 'Too late.', TODAY)
    assert told(store)['failed'] == {'n': 1, 'rows': [{'ticket': 'T-1', 'why': 'The last reason.'}]}


def _ends(store: Store, key: str, how: Callable[[str], None]) -> None:
    """A builder starts on the ticket, `how` ends it, and all of it was yesterday."""
    sessions.hello(store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    ticket(store, key, state='ready')
    id = sessions.start(store, OWNER, 'thing', key, 'builder')['id']
    how(id)
    for table, column in (('activity', 'at'), ('results', 'at'), ('sessions', 'started')):
        store.run(f'UPDATE {table} SET {column} = ?', NOON)  # noqa: S608 - names of this test


def test_a_session_that_crashed_says_why(store: Store, project: str) -> None:
    _ends(store, 'T-1', lambda id: sessions.end(store, id, 'failed', 'The disk is full.'))
    (row,) = told(store)['failed']['rows']
    assert row['ticket'] == 'T-1' and 'The disk is full.' in row['why']


def test_a_session_somebody_stopped_did_not_fail(store: Store, project: str) -> None:
    _ends(store, 'T-1', lambda id: sessions.stop(store, OWNER, id))
    row = store.one('SELECT outcome FROM results')
    assert row and row['outcome'] == 'could_not_run'  # there is a result, and it is no failure
    assert told(store)['failed']['n'] == 0


def test_a_session_whose_machine_lacked_a_program_did_not_fail(store: Store, project: str) -> None:
    _ends(store, 'T-1', lambda id: sessions.end(store, id, 'ended', 'No docker.', reason='missing'))
    assert told(store)['failed']['n'] == 0


def _command(store: Store, id: str, sentence: str, when: float, **given: Any) -> None:
    given = {'project': 'thing', **given, 'result': {'outcome': 'failed', 'sentence': sentence}}
    store.add(
        'jobs', id=id, machine='box', kind='command', payload=given, state='failed', created=when,
        finished=when,
    )  # fmt: skip


def test_a_command_that_failed_is_said_once(store: Store, project: str) -> None:
    ticket(store, 'T-1')
    _command(store, 'a', 'The check exited with code 2.', NOON, ticket='T-1')
    _command(store, 'b', 'It exited with code 1.', NOON + 1)
    _command(store, 'c', 'Of another project.', NOON, project='other')
    _command(store, 'd', 'Of today.', TODAY)
    _command(store, 'e', 'No machine answered.', NOON + 2)
    tickets.note(
        store, project, None, 'run_trouble', 'Nightly could not run on Box: No machine answered.', KAIROS
    )
    store.run('UPDATE activity SET at = ?', NOON + 3)
    assert told(store)['failed']['rows'] == [
        {'ticket': 'T-1', 'why': 'The check exited with code 2.'},
        {'ticket': None, 'why': 'A command: It exited with code 1.'},
        {'ticket': None, 'why': 'Nightly could not run on Box: No machine answered.'},
    ]


def test_what_waits_is_open_now_and_the_owners(store: Store, project: str) -> None:
    ticket(store, 'T-1', assignee='@owner')
    ticket(store, 'T-2')
    ticket(store, 'T-3', assignee='@owner')
    move(store, 'T-3', 'done', NOON)
    asks.add(store, AGENT, project, 'Put it live?', ticket='T-2')
    heard = asks.add(store, AGENT, project, 'Answered?')
    asks.answer(store, OWNER, heard['id'], 'Yes')
    assert told(store)['waits']['rows'] == [
        {'ticket': 'T-2', 'what': 'Put it live?'},
        {'ticket': 'T-1', 'what': 'Work T-1'},
    ]


def test_a_long_day_stays_short_and_says_how_many_there_were(store: Store, project: str) -> None:
    for n in range(7):
        decide(store, f'{n} ' + 'long ' * 100, NOON + n)
    decided = told(store)['decided']
    assert (decided['n'], len(decided['rows'])) == (7, summary.MOST)
    assert all(len(r['what']) <= summary.LONG and r['what'].endswith('…') for r in decided['rows'])


def test_a_member_gets_no_summary(people: People, project: str) -> None:
    (one,) = people.invite('bob', thing='member').get('/api/overview').json()['projects']
    assert one['yesterday'] is None


def test_the_owner_gets_it_with_the_first_page(hub: Hub, project: str) -> None:
    ticket(hub.store, 'T-1')
    move(hub.store, 'T-1', 'done', NOON)
    (one,) = hub.web.get('/api/overview').json()['projects']
    assert one['yesterday']['landed']['rows'] == [{'ticket': 'T-1', 'title': 'Work T-1'}]


# The page


def _day(**more: Any) -> dict[str, Any]:
    none = {'n': 0, 'rows': []}
    return {'day': '2026-12-23', 'landed': none, 'decided': none, 'failed': none, 'waits': none, **more}


FULL = _day(
    landed={'n': 7, 'rows': [{'ticket': f'T-{n}', 'title': f'Work {n}'} for n in range(5)]},
    decided={
        'n': 1, 'rows': [{'ticket': 'T-1', 'what': 'Use one table', 'by': 'Builder', 'overturned': False}],
    },
    failed={'n': 1, 'rows': [{'ticket': 'T-9', 'why': 'x' * 230}]},
    waits={'n': 1, 'rows': [{'ticket': None, 'what': 'Put it live?'}]},
)  # fmt: skip


@needs_chromium
@pytest.mark.parametrize('width', [1440, 1000, 390])
def test_the_page_shows_yesterday_for_each_project(
    browser: Callable[..., Browser],  # noqa: F811
    width: int,
) -> None:
    page = browser(width, 900)
    busy, quiet = _project('alpha', {'done': 1}), _project('beta', {'done': 1})
    given = _overview([{**busy, 'yesterday': FULL}, {**quiet, 'yesterday': _day()}])
    page.js(f'window.load({json.dumps(given)})')
    page.wait('document.querySelectorAll(".day").length === 2')
    head = page.js('document.querySelector(".yesterday h2").textContent')
    assert '23 December' in head and head.startswith('Yesterday')
    first, second = page.js('[...document.querySelectorAll(".day")].map((d) => d.innerText)')
    for words in (
        'Alpha',
        'Landed 7',
        'T-0 Work 0',
        '2 more',
        'Use one table by Builder',
        'Failed 1',
        'Put it live?',
    ):
        assert words in first, first
    assert 'Beta' in second and 'Nothing landed' in second
    assert 'seven days' not in page.js('document.body.innerText')
    links = page.js('[...document.querySelectorAll(".day a")].map((a) => a.getAttribute("href"))')
    assert '/p/alpha/board/T-0' in links and '/p/alpha/history/finished' in links
    assert page.js(
        'document.querySelector(".scroll").scrollWidth <= document.querySelector(".scroll").clientWidth'
    )


@needs_chromium
def test_the_page_shows_no_summary_to_who_is_not_the_owner(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(1440, 900)
    given = _overview([{**_project('alpha', {'done': 1}), 'yesterday': None}])
    page.js(f'window.load({json.dumps({**given, "me": {"owner": False}})})')
    page.wait('document.querySelector(".proj")')
    assert page.js('document.querySelector(".yesterday")') is None
