"""Yesterday, for the owner: what landed, what was decided without the owner, what failed and what waits,
as the board's history has it. Each rule has a test here that fails without it."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from chrome import Chromium
from conftest import AGENT, Hub, People
from hub_page import HubPage
from test_asks_stay import needs_chromium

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
    assert told(store) == {'day': '2026-12-23', 'landed': [], 'decided': [], 'failed': [], 'waits': []}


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
    assert told(store)['landed'] == [
        {'ticket': 'T-1', 'title': 'Work T-1'},
        {'ticket': 'T-6', 'title': 'Work T-6'},
    ]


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
    assert [(r['what'], r['by'], r['overturned']) for r in told(store)['decided']] == [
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
    assert told(store)['failed'] == [{'ticket': 'T-1', 'why': 'The last reason.'}]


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
    (row,) = told(store)['failed']
    assert row['ticket'] == 'T-1' and 'The disk is full.' in row['why']


def test_a_session_somebody_stopped_did_not_fail(store: Store, project: str) -> None:
    _ends(store, 'T-1', lambda id: sessions.stop(store, OWNER, id))
    row = store.one('SELECT outcome FROM results')
    assert row and row['outcome'] == 'could_not_run'  # there is a result, and it is no failure
    assert told(store)['failed'] == []


def test_a_session_whose_machine_lacked_a_program_did_not_fail(store: Store, project: str) -> None:
    _ends(store, 'T-1', lambda id: sessions.end(store, id, 'ended', 'No docker.', reason='missing'))
    assert told(store)['failed'] == []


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
    assert told(store)['failed'] == [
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
    asks.add(store, KAIROS, project, 'The day is full.', options=['Seen'])  # news waits for nobody
    assert told(store)['waits'] == [
        {'ticket': 'T-2', 'what': 'Put it live?'},
        {'ticket': 'T-1', 'what': 'Work T-1'},
    ]


def test_a_long_line_is_cut_and_no_line_is_left_out(store: Store, project: str) -> None:
    for n in range(7):
        decide(store, f'{n} ' + 'long ' * 100, NOON + n)
    decided = told(store)['decided']
    assert len(decided) == 7
    assert all(len(r['what']) <= summary.LONG and r['what'].endswith('…') for r in decided)


def test_a_member_gets_no_summary(people: People, project: str) -> None:
    web = people.invite('bob', thing='member')
    (one,) = web.get('/api/overview').json()['projects']
    assert one['yesterday'] is None
    assert one['given'] == []
    assert web.get('/api/projects/thing/yesterday').status_code == 403


def test_the_overview_counts_what_the_owner_can_open(hub: Hub, project: str) -> None:
    ticket(hub.store, 'T-1')
    move(hub.store, 'T-1', 'done', NOON)
    decide(hub.store, 'Use one table', NOON)
    (one,) = hub.web.get('/api/overview').json()['projects']
    assert one['yesterday'] == {'day': '2026-12-23', 'landed': 1, 'decided': 1, 'failed': 0, 'waits': 0}
    whole = hub.web.get('/api/projects/thing/yesterday').json()
    assert whole['landed'] == [{'ticket': 'T-1', 'title': 'Work T-1'}]


# The page


@needs_chromium
def test_a_ticket_given_to_the_owner_is_told_on_a_quiet_day(
    store: Store, project: str, address: str, chromium: Chromium
) -> None:
    """No question, and nothing happened the day before: the ticket still waits, and every way leads to it."""
    ticket(store, 'T-1', assignee='@owner')
    move(store, ticket(store, 'T-2', assignee='@owner'), 'done', BEFORE)  # closed: it waits no more
    page = HubPage(chromium, address, store, 1440)
    try:
        page.open('/', '.news')
        assert page.js('document.querySelector("h1").textContent') == 'One ticket waits for you'
        assert page.js('document.querySelector("a.for-you").getAttribute("href")') == '/p/thing/board/T-1'
        page.js('document.querySelector(".news").click()')
        page.wait('document.querySelector(".news-of a")')
        assert page.js('document.querySelector(".news-of a").textContent').endswith('1 for you now')
        page.js('document.querySelector(".news-of a").click()')
        page.wait('document.querySelector(".yesterday .c-bronze")')
        assert 'Work T-1' in page.js('document.querySelector(".yesterday").innerText')
    finally:
        page.close()


@needs_chromium
@pytest.mark.parametrize('width', [1440, 1000, 390])
def test_all_of_yesterday_is_reached_from_the_home_page(
    store: Store, project: str, address: str, chromium: Chromium, width: int
) -> None:
    """From the small line under the headline to What happened: every line, also past the first five."""
    for n in range(7):
        move(store, ticket(store, f'T-{n}'), 'done', NOON + n)
    wrong = decide(store, 'Use one table', NOON)
    decisions.overturn(store, OWNER, wrong, 'Two')
    result(store, 'a', ticket(store, 'T-9'), 'failed', 'x' * 230, NOON)
    asks.add(store, AGENT, project, 'Put it live?', ticket='T-9')
    page = HubPage(chromium, address, store, width)
    try:
        page.open('/', '.news')
        page.js('document.querySelector(".news").click()')
        page.wait('document.querySelector(".news-of a")')
        assert page.js('document.querySelector(".news-of a").textContent').endswith(
            '7 tickets finished, 1 failed, 1 decided without you, 1 for you now'
        )
        page.js('document.querySelector(".news-of a").click()')
        page.wait('document.querySelector(".yesterday")')
        assert page.js('location.pathname') == '/p/thing/activity'
        page.js(
            '[...document.querySelectorAll(".yesterday button")]'
            '.find((b) => b.textContent === "2 more").click()'
        )
        page.wait('document.querySelector(".yesterday").innerText.includes("Work T-6")')
        said = page.js('document.querySelector(".yesterday").innerText')
        for words in (
            'Wednesday 23 December', 'Landed 7', 'T-0 Work T-0', 'Decided without you 1',
            'Use one table by a laptop, overturned since', 'Failed 1', 'x' * 230, 'Waits for you now 1',
            'Put it live?',
        ):  # fmt: skip
            assert words in said, said
        links = page.js('[...document.querySelectorAll(".yesterday a")].map((a) => a.getAttribute("href"))')
        assert '/p/thing/board/T-0' in links and '/p/thing/decisions' in links
        assert page.js(
            '[...document.querySelectorAll(".scroll")].every((s) => s.scrollWidth <= s.clientWidth)'
        )
    finally:
        page.close()
