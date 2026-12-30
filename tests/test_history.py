"""History: what happened and what was decided, day by day, as one page (KAI-387). What the hub says of each
day, and that nothing of the two pages it came from is lost."""

import base64
import json
import subprocess
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from chrome import Chromium, needs_chromium
from conftest import AGENT, Hub, People
from hub_page import HubPage

from kairos import asks, clock, decisions, history, schedule, summary, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions
from kairos.hub import WEB
from kairos.store import Row, Store
from kairos.who import KAIROS, OWNER, Who

HOUR, DAY = 3600.0, 86400.0
TODAY = datetime(2026, 12, 24).timestamp()  # midnight, by the clock of the hub
NOON = TODAY - DAY / 2  # of the day before
LONG_AGO = datetime(2026, 12, 19, 10).timestamp()  # a Saturday


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, 'now', lambda: TODAY + 9 * HOUR)


@pytest.fixture
def bare(store: Store, project: str, at: None) -> Store:
    """A project on whose days nothing stands yet."""
    store.run('DELETE FROM activity')
    return store


def told(store: Store, show: str = 'all', **more: Any) -> Row:
    return history.days(store, OWNER, 'thing', show, **more)


def said(store: Store, show: str = 'all') -> list[tuple[str, str]]:
    return [(day['day'], day['said']) for day in told(store, show)['days']]


def rows(store: Store, day: str = '2026-12-23', show: str = 'all') -> list[Row]:
    return history.one_day(store, OWNER, 'thing', day, show)['rows']


def note(
    store: Store, kind: str, text: str, when: float = NOON, ticket: str | None = None, **more: Any
) -> int:
    id = tickets.note(store, 'thing', ticket, kind, text, more.pop('who', KAIROS), **more)
    store.run('UPDATE activity SET at = ? WHERE id = ?', when, id)
    return id


def ticket(store: Store, key: str, when: float = NOON) -> str:
    tickets_write.add(store, OWNER, 'thing', f'Work {key}', key=key)
    store.run('UPDATE activity SET at = ? WHERE id = (SELECT MAX(id) FROM activity)', when)
    return key


def move(store: Store, key: str, state: str, when: float = NOON) -> None:
    tickets_move.move(store, OWNER, 'thing', key, state, why='checked by hand')
    store.run('UPDATE activity SET at = ? WHERE id = (SELECT MAX(id) FROM activity)', when)


def decide(store: Store, what: str, when: float = NOON, who: Who = AGENT) -> str:
    id = decisions.record(store, who, 'thing', what, 'It is simpler', ['Two tables'])['id']
    store.run('UPDATE decisions SET at = ? WHERE id = ?', when, id)
    store.run('UPDATE activity SET at = ? WHERE id = (SELECT MAX(id) FROM activity)', when)
    return id


def answered(store: Store, question: str, answer: str, when: float = NOON, who: Who = OWNER) -> str:
    one = asks.add(store, AGENT, 'thing', question, options=['One', 'Two'], advice='One is less work.')
    decisions.from_answer(store, who, asks.answer(store, who, one['id'], answer))
    store.run('UPDATE activity SET at = ? WHERE ask = ?', when, one['id'])
    store.run('UPDATE decisions SET at = ? WHERE ask = ?', when, one['id'])
    return one['id']


# The sentence of a day


def test_the_sentence_counts_what_finished_and_who_decided(bare: Store) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        ticket(bare, key)
        move(bare, key, 'done')
    move(bare, 'T-3', 'building')  # sent back the same day: not finished
    answered(bare, 'One list or two?', 'One')
    decide(bare, 'Use one table')
    decide(bare, 'Use one hub')
    decisions.by_rule(bare, 'thing', 'most', 'The ceiling', 'Nothing more starts', 'It had 6', None)
    bare.run("UPDATE decisions SET at = ? WHERE by_kind = 'rule'", NOON)
    note(bare, 'trouble', 'The session failed: no room')
    assert said(bare) == [
        ('2026-12-24', 'nothing happened yet'),
        ('2026-12-23', '2 finished, 1 decided by you, 3 without you'),
    ]
    assert said(bare, 'finished') == [('2026-12-23', '2 finished')]
    assert said(bare, 'decisions') == [('2026-12-23', '1 decided by you, 3 without you')]
    assert said(bare, 'wrong') == [('2026-12-23', '1 went wrong')]


@pytest.mark.parametrize(
    ('kinds', 'words'),
    [
        ([], 'nothing finished'),
        (['other'], 'nothing finished'),
        (['finished'], '1 finished'),
        (['without', 'without'], 'nothing finished, 2 decided without you'),
        (['yours'], 'nothing finished, 1 decided by you'),
        (['wrong', 'other'], 'nothing finished, 1 went wrong'),
        (['wrong', 'finished'], '1 finished'),
    ],
)
def test_the_sentence_is_plain_whatever_the_day_had(kinds: list[str], words: str) -> None:
    assert history.sentence([{'kind': kind} for kind in kinds], 'all', True) == words


def test_days_on_which_nothing_happened_are_one_line(bare: Store) -> None:
    decide(bare, 'Use one table', LONG_AGO)
    note(bare, 'project', 'Joined', LONG_AGO - DAY)
    days = told(bare)['days']
    assert [(d['since'], d['day'], d['said'], d['n']) for d in days] == [
        ('2026-12-24', '2026-12-24', 'nothing happened yet', 0),
        ('2026-12-20', '2026-12-23', 'nothing happened', 0),
        ('2026-12-19', '2026-12-19', 'nothing finished, 1 decided without you', 1),
        ('2026-12-18', '2026-12-18', 'nothing finished', 1),
    ]
    assert days[-1]['rows'] == []  # nothing on it is worth a first row: the page offers to show the day


def test_a_project_with_nothing_has_no_days(bare: Store) -> None:
    assert told(bare) == {'today': '2026-12-24', 'days': [], 'older': ''}


def test_midnight_is_the_next_day_and_a_row_says_the_hubs_time(bare: Store) -> None:
    note(bare, 'comment', 'Late', TODAY - 1)
    note(bare, 'comment', 'Early', TODAY)
    assert [(r['line'], r['time']) for r in rows(bare)] == [('Late', '23:59')]
    assert [(r['line'], r['time']) for r in rows(bare, '2026-12-24')] == [('Early', '00:00')]


# Which rows


def test_the_first_rows_take_one_of_each_kind_in_turn(bare: Store) -> None:
    for n in range(9):
        answered(bare, f'Question {n}?', 'One', NOON + n)
    ticket(bare, 'T-1')
    move(bare, 'T-1', 'done', NOON - 5)
    decide(bare, 'Use one table', NOON - 6)
    note(bare, 'trouble', 'The session failed: no room', NOON - 7)
    note(bare, 'comment', 'Good', NOON + 60)
    day = told(bare)['days'][1]
    assert [r['kind'] for r in day['rows']] == ['yours', 'yours', 'finished', 'without', 'wrong']
    assert day['rows'][0]['line'] == 'Question 8?'
    full = rows(bare)
    assert day['n'] == len(full) > history.MOST
    assert {r['id'] for r in day['rows']} <= {r['id'] for r in full}
    assert [r['at'] for r in full] == sorted((r['at'] for r in full), reverse=True)


def test_a_decision_stands_once_and_has_all_the_old_page_had(bare: Store) -> None:
    decide(bare, 'Use one table')
    answered(bare, 'One list or two?', 'One')
    kinds = [(r['kind'], r['line']) for r in rows(bare)]
    assert kinds.count(('without', 'Use one table')) == 1
    assert not any(line.startswith(('Decided:', 'The owner answered')) for _, line in kinds)
    old = {d['id']: d for d in decisions.every(bare, OWNER, 'thing')}
    assert {r['decision']['id']: r['decision'] for r in rows(bare, show='decisions')} == old


def test_a_members_answer_is_no_decision_of_the_owner_and_stays_reachable(
    people: People, project: str
) -> None:
    people.invite('bob', thing='member')
    one = asks.add(people.store, AGENT, project, 'One list or two?', options=['One', 'Two'], members=True)
    asks.answer(people.store, people.who('bob'), one['id'], 'One')
    today = datetime.fromtimestamp(clock.now()).date().isoformat()
    (row,) = [r for r in rows(people.store, today) if 'answered: One' in r['text']]
    assert row['kind'] == 'other'


# Every kind of line that is written in what happened, so that a new one is thought of here.
KINDS = (
    'new', 'edit', 'move', 'comment', 'assign', 'start', 'stop', 'end', 'left', 'trouble', 'unproven', 'ask',
    'decision', 'decided', 'overturned', 'doc', 'page', 'project', 'run', 'ran', 'run_trouble', 'refused',
    'cleared', 'missing', 'area_needs', 'silent', 'gone', 'silenced', 'nobody', 'stuck', 'on_main', 'held',
    'ceiling', 'idle', 'asked_result',
)  # fmt: skip


def test_every_kind_of_record_of_both_old_pages_is_reachable(bare: Store) -> None:
    ids = {note(bare, kind, f'A line of {kind}', NOON + n) for n, kind in enumerate(KINDS)}
    waiting = asks.add(bare, AGENT, 'thing', 'Not answered yet?')
    decisions._add(  # as an earlier version kept a question that nobody answered yet
        bare, 'thing', ('agent', 'builder', 'Builder'), what='Not answered yet?', why='x', options=[],
        ask=waiting['id'], ticket=None, session=None,
    )  # fmt: skip
    overturned = decide(bare, 'Use two hubs')
    decisions.overturn(bare, OWNER, overturned, 'One hub')
    decide(bare, 'By the owner', who=OWNER)
    answered(bare, 'One list or two?', 'One')
    decisions.by_rule(bare, 'thing', 'most', 'The ceiling', 'Nothing more starts', 'It had 6', None)
    found = [r for day in ('2026-12-23', _date(bare)) for r in rows(bare, day)]
    assert {f'a{id}' for id in ids} <= {r['id'] for r in found}
    every = decisions.every(bare, OWNER, 'thing')
    assert {d['state'] for d in every} == {'waiting', 'overturned', 'decided'}
    assert {d['id'] for d in every} == {r['decision']['id'] for r in found if r['decision']}


def _date(store: Store) -> str:
    """The day on which this test really runs: what it wrote without a time of its own stands there."""
    row = store.one('SELECT MAX(at) AS at FROM decisions')
    assert row
    return datetime.fromtimestamp(row['at']).date().isoformat()


def test_older_days_come_with_the_next_press_until_the_first_one(bare: Store) -> None:
    for n in range(history.DAYS + 2):
        note(bare, 'comment', f'Day {n}', NOON - n * DAY)
    first = told(bare)
    assert len(first['days']) == history.DAYS + 1  # and today
    rest = told(bare, before=first['older'])
    assert [d['day'] for d in rest['days']] == ['2026-12-16', '2026-12-15']
    assert rest['older'] == ''


def test_a_choice_that_few_days_have_goes_on_where_it_stopped_looking(bare: Store) -> None:
    for n in range(history.LOOKS + 3):
        note(bare, 'comment', f'Day {n}', NOON - n * DAY)
    note(bare, 'trouble', 'Long ago', NOON - (history.LOOKS + 1) * DAY)
    first = told(bare, 'wrong')
    assert first['days'] == [] and first['older']
    (day,) = told(bare, 'wrong', before=first['older'])['days']
    assert day['said'] == '1 went wrong'


@pytest.mark.parametrize('asked', [{'show': 'odd'}, {'before': 'yesterday'}])
def test_an_odd_question_is_refused(bare: Store, asked: dict[str, str]) -> None:
    with pytest.raises(Refused):
        told(bare, **asked)


def test_only_who_is_in_the_project_reads_it(people: People, project: str) -> None:
    bob, eve = people.invite('bob', thing='guest'), people.invite('eve')
    assert bob.get(f'/api/projects/{project}/history').status_code == 200
    for path in ('history', 'history/2026-12-23'):
        assert eve.get(f'/api/projects/{project}/{path}').status_code in (403, 404)


def test_a_guest_reads_the_owner_and_not_you(people: People, project: str) -> None:
    bob = people.invite('bob', thing='guest')
    decide(people.store, 'Use one table', clock.now())
    (day,) = bob.get(f'/api/projects/{project}/history?show=decisions').json()['days']
    assert day['said'] == '1 decided without the owner'


# What went wrong


def _wrong(store: Store) -> Row:
    (row,) = rows(store, show='wrong')
    return row


def test_a_failed_step_says_where_its_ticket_went_and_what_happens_now(bare: Store) -> None:
    ticket(bare, 'T-1')
    text = 'The step of built failed: The check exited with code 2.'
    note(bare, 'move', f'Building: {text}', ticket='T-1', state='Building', proof=text)
    row = _wrong(bare)
    assert row['line'] == text
    assert row['next'].startswith('It went back to Building. Now')
    move(bare, 'T-1', 'done')
    assert _wrong(bare)['next'] == 'It went back to Building. Now it is Done.'


def test_a_session_that_failed_stands_once(bare: Store) -> None:
    sessions.hello(bare, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    ticket(bare, 'T-1')
    move(bare, 'T-1', 'ready')
    id = sessions.start(bare, OWNER, 'thing', 'T-1', 'builder')['id']
    sessions.end(bare, id, 'failed', 'The disk is full.')
    for table in ('activity', 'results'):
        bare.run(f'UPDATE {table} SET at = ?', NOON)  # noqa: S608 - names of this test
    assert 'The disk is full.' in _wrong(bare)['line']
    assert _wrong(bare)['next']


def test_a_failed_result_that_no_line_says_stands_too_with_its_report(bare: Store) -> None:
    ticket(bare, 'T-1')
    bare.add(
        'results', session='a', project='thing', ticket='T-1', role='builder', outcome='failed',
        summary='It does not fit.', report='The whole story.', at=NOON,
    )  # fmt: skip
    row = _wrong(bare)
    assert (row['line'], row['by']) == ('It does not fit.', 'builder')
    assert 'The whole story.' in row['text']


def _line(store: Store, name: str) -> str:
    given = {'name': name, 'role': 'sweeper', 'look': 'Look', 'every': 'week', 'day': 0, 'at': '06:00'}
    return schedule.add(store, OWNER, 'thing', {**given, 'zone': 'UTC', 'minutes': 60, 'cost': 1.0})['id']


def test_a_job_that_failed_says_when_it_runs_next(bare: Store) -> None:
    id = _line(bare, 'Nightly')
    bare.run('DELETE FROM activity')
    bare.run('UPDATE schedule SET due = ?', datetime(2099, 12, 28, 6).timestamp())
    note(bare, 'run_trouble', 'Nightly could not run on Box: no room')
    assert _wrong(bare)['next'] == 'Its next time is Monday 28 December at 06:00.'
    bare.run('UPDATE schedule SET due = 1')
    assert _wrong(bare)['next']
    schedule.remove(bare, OWNER, 'thing', id)
    assert _wrong(bare)['next'] == 'The job is off, so it does not run again by itself.'


def test_a_command_that_failed_stands_once_and_knows_its_job(bare: Store) -> None:
    id = _line(bare, 'Nightly')
    bare.run('DELETE FROM activity')
    bare.run('UPDATE schedule SET due = ?', datetime(2099, 12, 28, 6).timestamp())
    result = {'outcome': 'failed', 'sentence': 'It exited with code 1.'}
    bare.add(
        'jobs', id='j', machine='box', kind='command', state='failed', created=NOON, finished=NOON,
        payload={'project': 'thing', 'line': id, 'result': result},
    )  # fmt: skip
    assert _wrong(bare)['line'] == 'Nightly: It exited with code 1.'
    note(bare, 'run_trouble', 'It exited with code 1.')  # it does not say which job it was
    row = _wrong(bare)
    assert row['id'].startswith('a') and row['next'].startswith('Its next time is')


def test_a_run_for_several_tickets_that_failed_blames_none_of_them(bare: Store) -> None:
    """Each ran alone after it, and that says who failed (KAI-364)."""
    ticket(bare, 'T-1')
    result = {'outcome': 'failed', 'sentence': 'It exited with code 2.'}
    for id, more in (('run', {'group': [{'ticket': 'T-1'}]}), ('its', {'ticket': 'T-1', 'of': 'run'})):
        bare.add(
            'jobs', id=id, machine='box', kind='command', state='failed', created=NOON, finished=NOON,
            payload={'project': 'thing', 'result': result, **more},
        )  # fmt: skip
    assert rows(bare, show='wrong') == []


def test_the_first_page_and_history_count_the_same_day_alike(bare: Store) -> None:
    ticket(bare, 'T-1')
    move(bare, 'T-1', 'done')
    decide(bare, 'Use one table')
    note(bare, 'run_trouble', 'Nightly could not run')
    first = summary.counted(bare, 'thing')
    for kind, show in (('landed', 'finished'), ('failed', 'wrong'), ('decided', 'decisions')):
        assert first[kind] == len(rows(bare, show=show)) == 1


# The page


@pytest.fixture
def page(store: Store, project: str, address: str, chromium: Chromium) -> Iterator[Callable[..., HubPage]]:
    made: list[HubPage] = []

    def open_page(width: int = 1440, height: int = 900, theme: str = 'light') -> HubPage:
        made.append(HubPage(chromium, address, store, width, height, theme))
        return made[-1]

    yield open_page
    for one in made:
        one.close()


EVENTS = '[...document.querySelectorAll(".event")]'


def _press(one: HubPage, words: str) -> None:
    one.do(f'{EVENTS}.find((e) => e.innerText.includes({json.dumps(words)})).querySelector(".over").click();')


def _text(one: HubPage) -> str:
    return one.js('document.querySelector(".history").innerText')


def _now(days: float = 0) -> float:
    """Noon of a day before today, on which the test runs."""
    noon = datetime.fromtimestamp(clock.now()).replace(hour=12, minute=0, second=0, microsecond=0)
    return (noon - timedelta(days=days)).timestamp()


@needs_chromium
@pytest.mark.parametrize('width', [1440, 390])
def test_overturning_a_decision_works_from_its_row(
    page: Callable[..., HubPage], store: Store, width: int
) -> None:
    id = decide(store, 'Use two hubs', _now(1))
    one = page(width)
    one.open('/p/thing/history', '.event')
    assert 'It is simpler' not in _text(one)
    _press(one, 'Use two hubs')
    assert 'It is simpler' in _text(one) and 'What else there was: Two tables' in _text(one)
    one.do("button('Overturn').click();")
    one.do("type(field('What must hold instead'), 'One hub');")
    one.do("document.querySelector('.dialog .main-act').click();")
    one.wait('document.querySelector(".history").innerText.includes("You overturned this")')
    assert decisions.get(store, id)['instead'] == 'One hub'
    assert one.js("button('Overturn')") is None  # once is enough


@needs_chromium
def test_an_own_decision_shows_the_answer_and_cannot_be_overturned(
    page: Callable[..., HubPage], store: Store
) -> None:
    answered(store, 'One list or two?', 'One', _now(1))
    one = page()
    one.open('/p/thing/history/decisions', '.event')
    assert one.js('document.querySelector(".event b").textContent') == 'One'
    _press(one, 'One list or two?')
    text = _text(one)
    assert 'One is less work.' in text and 'You did not choose: Two' in text
    assert one.js("button('Overturn')") is None


@needs_chromium
def test_an_answer_with_words_behind_it_is_not_said_to_be_left_out(
    page: Callable[..., HubPage], store: Store
) -> None:
    options = [asks.GOOD, asks.CHANGE]
    made = asks.add(store, AGENT, 'thing', 'Is this look good?', '', options, worded=asks.CHANGE)
    said = asks.answer(store, OWNER, made['id'], f'{asks.CHANGE}: the title is too small')
    decisions.from_answer(store, OWNER, said)
    one = page()
    one.open('/p/thing/history/decisions', '.event')
    _press(one, 'Is this look good?')
    text = _text(one)
    assert 'Change something: the title is too small' in text
    assert f'You did not choose: {asks.GOOD}' in text and f'{asks.GOOD}; ' not in text


@needs_chromium
def test_a_day_opens_whole_and_what_went_wrong_is_red_with_what_is_next(
    page: Callable[..., HubPage], store: Store
) -> None:
    for n in range(8):
        note(store, 'run_trouble', f'Job {n} could not run', _now(1) + n)
    note(store, 'comment', 'A **quiet** word', _now(1))
    one = page()
    one.open('/p/thing/history', '.event')
    assert one.js(f'{EVENTS}.length') == history.MOST
    red = one.js('getComputedStyle(document.querySelector(".event[data-kind=wrong] .told > span")).color')
    assert red != one.js('getComputedStyle(document.querySelector(".event time")).color')
    assert 'does not run again by itself' in _text(one)
    one.do("button('4 more').click();")
    one.wait(f'{EVENTS}.length === 9')
    assert 'A quiet word' in _text(one)
    _press(one, 'A quiet word')
    assert one.js('document.querySelector(".event.open strong").textContent') == 'quiet'
    one.do("button('Show less').click();")
    assert one.js(f'{EVENTS}.length') == history.MOST


@needs_chromium
@pytest.mark.parametrize(
    ('old', 'new'),
    [
        ('/p/thing/decisions', '/p/thing/history/decisions'),
        ('/p/thing/activity', '/p/thing/history'),
        ('/p/thing/decisions?chat=1', '/p/thing/history/decisions?chat=1'),
    ],
)
def test_the_old_addresses_arrive(page: Callable[..., HubPage], old: str, new: str) -> None:
    one = page(1000)
    one.open(old, '.subs .on')
    assert one.js('location.pathname + location.search') == new
    assert one.js('document.querySelector(".subs .on").textContent') == (
        'Decisions' if 'decisions' in new else 'Everything'
    )


def test_only_the_old_pages_are_moved() -> None:
    source = base64.b64encode((WEB / 'js' / 'moved.js').read_bytes()).decode()
    given = [
        '/p/a/activity/',
        '/p/a/branches',
        '/p/a/branches?chat=1',
        '/p/a/settings/schedule',
        '/p/a/history',
        '/p/a/docs/decisions',
        '/decisions',
        '/p/a/toString',
        '/',
    ]
    script = (
        f"const m = await import('data:text/javascript;base64,{source}');"
        f'console.log(JSON.stringify({json.dumps(given)}.map((one, i) => m.moved(one, i === 2))));'
    )
    out = subprocess.run(['node', '--input-type=module', '-e', script], capture_output=True, check=True)
    assert json.loads(out.stdout) == [
        '/p/a/history',
        '/p/a/board',
        '/p/a/settings/branches?chat=1',
        '/p/a/settings/jobs',
        None,
        None,
        None,
        None,
        None,
    ]


@needs_chromium
@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('width', [1440, 1000, 390])
def test_it_fits_and_can_be_read_empty_and_full(
    page: Callable[..., HubPage], store: Store, width: int, theme: str
) -> None:
    store.run('DELETE FROM activity')
    one = page(width, theme=theme)
    one.open('/p/thing/history', '.history .empty')
    assert 'Nothing happened yet' in _text(one)
    decide(store, 'Use ' + 'averyveryverylongname' * 12, _now(1))
    note(store, 'run_trouble', 'Nightly could not run: ' + 'why ' * 90, _now(1))
    answered(store, 'One list or two? ' * 9, 'One', _now(1))
    one.wait(f'{EVENTS}.length === 3')
    one.do(f'{EVENTS}.forEach((e) => e.querySelector(".over").click());')
    fits = "((e) => e.scrollWidth <= e.clientWidth)(document.querySelector('.main .scroll'))"
    assert one.js(fits)
    if width == 390:
        small = "[...document.querySelectorAll('.history :is(a, button)')].filter((e) => e.offsetHeight < 40)"
        assert one.js(f'{small}.map((e) => e.outerHTML)') == []


def test_the_hub_answers_the_page(hub: Hub, project: str) -> None:
    today = datetime.fromtimestamp(clock.now()).date().isoformat()
    got = hub.web.get(f'/api/projects/{project}/history').json()
    assert got['today'] == today
    assert hub.web.get(f'/api/projects/{project}/history/{today}').json()['n'] == got['days'][0]['n']
    assert hub.web.get(f'/api/projects/{project}/history?show=odd').status_code == 400
