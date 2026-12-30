"""The owner's reserve on the Claude plan: what Claude Code reports, as plain numbers, and what it holds."""

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import Hub

from kairos import asks, docs, floor, projects, schedule, spoken, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import rules, runs, scene, shared
from kairos.floor import sessions as floor_sessions
from kairos.runner.agents.claude_code import _plan, _plan_lines, _when, _windows
from kairos.store import Store, now
from kairos.who import KAIROS, OWNER, Who

AGENT = Who('agent', 'a laptop')
HAND = Who('agent', 'laptop', 'thing')  # a session opened by hand, with the owner's key

DAY = 86400.0
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9, 'scheduled': True}
# The lines as Claude Code printed them for `/usage` on 2026-12-19. Its stream gave that reset as `resetsAt`.
USAGE = """You are currently using your subscription to power your Claude Code usage

Current week (all models): 32% used · day 1 of 7 · resets Dec 25, 2am (UTC)
Current week (Fable): 8% used · resets Dec 25, 2am (UTC)

What's contributing to your usage?"""
RESET_AT = 1798164000
READ_AT = 1797600000.0


def test_the_weekly_line_with_a_day_count_is_read() -> None:
    assert _plan(USAGE) == [
        {'title': 'Current week (all models)', 'percent': 32, 'resets': 'Dec 25, 2am (UTC)'},
        {'title': 'Current week (Fable)', 'percent': 8, 'resets': 'Dec 25, 2am (UTC)'},
    ]


def test_the_reset_is_the_one_the_stream_named() -> None:
    assert _when('Dec 25, 2am (UTC)', READ_AT) == RESET_AT


def test_a_reset_without_a_year_is_the_next_one_once_this_one_is_past() -> None:
    assert _when('Jan 3, 9am (UTC)', RESET_AT) > RESET_AT


def test_only_the_all_models_week_goes_on_to_the_reserve() -> None:
    assert _windows(_plan(USAGE), READ_AT) == [
        {
            'window': 'week', 'label': 'the weekly window', 'length': 7 * DAY, 'used': 32,
            'resets': RESET_AT, 'seen': int(READ_AT),
        }
    ]  # fmt: skip


def test_the_five_hour_window_is_sent_with_its_length() -> None:
    lines = [{'title': 'Current session', 'percent': 40, 'resets': 'Dec 19, 6pm (UTC)'}]
    (one,) = _windows(lines, READ_AT)
    assert (one['window'], one['length'], one['used']) == ('five_hour', 5 * 3600.0, 40)


def test_a_line_that_is_not_understood_gives_no_window() -> None:
    assert _windows(_plan('Current week (all models): 32% used · resets sometime'), READ_AT) == []


MAC = 'Current week (all models): 59% used · resets Dec 25 at 3am (Europe/Brussels)'


def utc(*when: int) -> float:
    return datetime(*when, tzinfo=UTC).timestamp()


def test_a_mac_reset_with_at_and_a_zone_name_is_read_on_the_zones_clock() -> None:
    """The zone's own clock: 3am in Brussels is 2am UTC in winter."""
    assert _when('Dec 25 at 3am (Europe/Brussels)', READ_AT) == utc(2026, 12, 25, 2)


def test_the_zone_is_counted_with_its_summer_and_winter_time() -> None:
    assert _when('Jul 10 at 3am (Europe/Brussels)', utc(2026, 7, 1)) == utc(2026, 7, 10, 1)
    assert _when('Mar 29 at 3am (Europe/Brussels)', utc(2026, 3, 27)) == utc(2026, 3, 29, 1)  # the change day


def test_a_reset_with_minutes_is_read() -> None:
    assert _when('Dec 25 at 3:30am (Europe/Brussels)', READ_AT) == utc(2026, 12, 25, 2, 30)
    assert _when('Dec 25, 2:15pm (UTC)', READ_AT) == utc(2026, 12, 25, 14, 15)


def test_a_reset_of_early_january_read_in_december_is_the_coming_one() -> None:
    assert _when('Jan 2 at 9am (Europe/Brussels)', utc(2026, 12, 31, 12)) == utc(2027, 1, 2, 8)


def test_a_reset_of_late_december_read_in_january_is_the_past_one() -> None:
    assert _when('Dec 31 at 11pm (Europe/Brussels)', utc(2027, 1, 1, 12)) == utc(2026, 12, 31, 22)


@pytest.mark.parametrize('text', ['Jan 1, 2027, 2am (UTC)', 'Jan 1, 2027 at 3am (Europe/Brussels)'])
def test_a_reset_with_a_year_is_read_and_gives_the_week(text: str) -> None:
    """As Claude Code wrote it on two machines on 29 December 2026."""
    read = utc(2026, 12, 29, 12)
    assert _when(text, read) == utc(2027, 1, 1, 2)
    lines = _plan_lines(f'Current week (all models): 59% used · resets {text}', read)
    assert lines[0]['reset_at'] == utc(2027, 1, 1, 2)
    (week,) = _windows(lines, read)
    assert (week['window'], week['used'], week['resets']) == ('week', 59, utc(2027, 1, 1, 2))


def test_a_year_that_is_given_is_used_also_when_another_is_nearer() -> None:
    assert _when('Jan 1, 2026, 2am (UTC)', utc(2026, 12, 29)) == utc(2026, 1, 1, 2)
    assert _when('Jan 1, 2029 at 3am (Europe/Brussels)', utc(2026, 12, 29)) == utc(2029, 1, 1, 2)


def test_a_day_that_the_given_year_does_not_have_gives_no_reset() -> None:
    assert _when('Feb 29, 2027, 2am (UTC)', utc(2027, 2, 25)) is None


def test_a_zone_this_machine_does_not_know_gives_no_reset() -> None:
    line = 'Current week (all models): 59% used · resets Dec 25 at 3am (Nowhere/Town)'
    assert _when('Dec 25 at 3am (Nowhere/Town)', READ_AT) is None
    assert _plan_lines(line, READ_AT)[0]['reset_at'] is None  # named by the hub, and it holds nothing
    assert _windows(_plan(line), READ_AT) == []


def test_an_hour_that_is_not_one_gives_no_reset() -> None:
    assert _when('Dec 25 at 13am (UTC)', READ_AT) is None
    assert _when('Dec 25 at 3:60am (UTC)', READ_AT) is None


def test_the_mac_line_gives_the_week_with_its_reset() -> None:
    (week,) = _windows(_plan_lines(MAC, READ_AT), READ_AT)
    assert (week['window'], week['used'], week['resets']) == ('week', 59, utc(2026, 12, 25, 2))


def test_a_plan_line_with_text_for_its_reset_time_is_refused(store: Store, project: str) -> None:
    with pytest.raises(Refused):
        floor_sessions.hello(
            store,
            'box',
            {**BOX, 'plan': [{'title': 'Current week (all models)', 'percent': 1, 'reset_at': 'soon'}]},
        )


# The hub's rule. The machines say what their runner read; the reserve is 20% in these tests.


@pytest.fixture
def reserved(store: Store, project: str) -> str:
    projects.update(store, OWNER, project, settings={'reserve': 20})
    tickets_write.add(store, OWNER, project, 'Work', key='T-1', state='ready')
    return project


def window(used: float, left: float, seen_ago: float = 0.0) -> dict:
    """A week of which `left` seconds remain, read `seen_ago` seconds ago, as the runner sends it."""
    at = now()
    return {
        'window': 'week', 'label': 'the weekly window', 'length': 7 * DAY, 'used': used,
        'resets': int(at + left), 'seen': int(at - seen_ago),
    }  # fmt: skip


def machine(store: Store, *windows: dict) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'windows': list(windows)})


def kairos_rule(store: Store) -> str | None:
    """The rule that holds Kairos from starting the ticket by itself; None when nothing does. A free ticket
    says `by_hand` with starts set: the owner or the orchestrator may still start it, which is no hold."""
    said = rules.why_not(
        scene.Scene(store, 'thing'), scene.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    )
    return None if said is None or said.starts else said.rule


def test_under_the_reserve_nothing_starts_by_itself(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3 * DAY))  # 5% left; the reserve is 20 * 3/7, about 9%
    said = floor_board.board(store, OWNER, 'thing')[0]['why']
    assert (said['rule'], said['starts']) == ('reserve', False), said
    assert 'The Claude plan on Box has 5% left' in said['text']
    assert kairos_rule(store) == 'reserve'
    assert tickets.get(store, 'thing', 'T-1')['session'] is None


def test_the_orchestrator_does_not_start_it_either(store: Store, reserved: str) -> None:
    store.add(
        'sessions', id='boss', project='thing', machine='box', role='orchestrator', state='working',
        ours=1, lead_of='', started=now() - 2 * DAY, updated=now(),
    )  # fmt: skip
    machine(store, window(used=95, left=3 * DAY))
    said = rules.why_not(scene.Scene(store, 'thing'), scene.Wish(
        tickets.get(store, 'thing', 'T-1'), Who('agent', 'Orchestrator', session='boss'), 'builder',
    ))  # fmt: skip
    assert said is not None and (said.rule, said.starts) == ('reserve', False)


def test_the_owner_starts_what_they_choose(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3 * DAY))
    assert floor_sessions.start(store, OWNER, 'thing', 'T-1')['state'] == 'queued'


def test_above_the_reserve_it_starts(store: Store, reserved: str) -> None:
    machine(store, window(used=90, left=3 * DAY))  # 10% left; the reserve is about 9%
    assert kairos_rule(store) != 'reserve'


def test_the_reserve_shrinks_to_nothing_at_the_reset(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3600))  # an hour left: the reserve is about 0.1%
    assert kairos_rule(store) != 'reserve'


def test_an_old_reading_under_the_reserve_holds_until_the_reset(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3 * DAY, seen_ago=7200))
    said = rules.why_not(
        scene.Scene(store, 'thing'), scene.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    )
    assert said is not None and said.rule == 'reserve'
    assert 'The reading is 120 minutes old' in said.text


def test_an_old_reading_above_the_reserve_holds_nothing(store: Store, reserved: str) -> None:
    machine(store, window(used=50, left=3 * DAY, seen_ago=7200))
    assert kairos_rule(store) != 'reserve'


def test_what_was_read_counts_for_nothing_after_the_reset(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=-60))  # the window reset a minute ago
    assert kairos_rule(store) != 'reserve'


def test_missing_numbers_hold_nothing(store: Store, reserved: str) -> None:
    machine(store)
    assert kairos_rule(store) != 'reserve'


def test_zero_is_off(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, settings={'reserve': 0})
    tickets_write.add(store, OWNER, project, 'Work', key='T-1', state='ready')
    machine(store, window(used=99, left=3 * DAY))
    assert kairos_rule(store) != 'reserve'


def test_the_reserve_is_a_percentage_from_0_to_100(store: Store, project: str) -> None:
    with pytest.raises(Refused):
        projects.update(store, OWNER, project, settings={'reserve': 101})
    with pytest.raises(Refused):
        projects.update(store, OWNER, project, settings={'reserve': -5})


def test_a_report_with_text_for_numbers_is_refused(store: Store, project: str) -> None:
    with pytest.raises(Refused):
        floor_sessions.hello(
            store, 'box', {**BOX, 'windows': [{'window': 'week', 'used': 1, 'resets': 'soon', 'seen': 1}]}
        )


# What the rule holds on, beyond the board: the orchestrator's words, a schedule, the owner's answers, old
# readings.


def ended_session(store: Store, id: str = 'asker') -> None:
    store.add(
        'sessions', id=id, project='thing', machine='box', role='builder', state='ended', ours=1,
        ticket='T-1', lead_of=None, started=now() - 2 * DAY, updated=now(), name='builder T-1',
    )  # fmt: skip


def test_the_orchestrator_does_not_wake_a_stopped_session_under_the_reserve(
    store: Store, reserved: str
) -> None:
    store.add(
        'sessions', id='boss', project='thing', machine='box', role='orchestrator', state='working',
        ours=1, lead_of='', started=now() - 2 * DAY, updated=now(),
    )  # fmt: skip
    ended_session(store)
    machine(store, window(used=95, left=3 * DAY))
    orchestrator = Who('agent', 'Orchestrator', session='boss')
    with pytest.raises(Refused, match='has 5% left of the weekly window'):
        floor_orchestrator.say(store, orchestrator, 'asker', 'Go on with it')
    assert shared.session(store, 'asker')['state'] == 'ended'


def test_the_owners_message_wakes_a_stopped_session_under_the_reserve(store: Store, reserved: str) -> None:
    ended_session(store)
    machine(store, window(used=95, left=3 * DAY))
    floor_orchestrator.say(store, OWNER, 'asker', 'Go on with it')
    assert shared.session(store, 'asker')['state'] != 'ended'


def test_the_owners_answer_reaches_a_stopped_session_when_the_clock_passes_it_on(
    store: Store, reserved: str
) -> None:
    ended_session(store)
    question = asks.add(store, Who('agent', 'builder T-1', 'thing', 'asker'), 'thing', 'Which colour?')
    machine(store, window(used=95, left=3 * DAY))
    floor_orchestrator.hear_answer(store, OWNER, asks.answer(store, OWNER, question['id'], 'Red'))
    assert store.one('SELECT told FROM asks WHERE id = ?', question['id'])['told'] == 1
    assert shared.session(store, 'asker')['state'] != 'ended'


def test_a_schedule_under_the_reserve_does_not_start(store: Store, reserved: str) -> None:
    docs.save(store, OWNER, 'thing', 'roles/docs-check', 'See whether the documents hold.')
    line = schedule.add(store, OWNER, 'thing', {'name': 'Docs check', 'role': 'docs-check'})
    machine(store, window(used=95, left=3 * DAY))
    said = runs.why_no_run(store, schedule.get(store, 'thing', line['id']))
    assert said is not None and said.rule == 'reserve'


def test_a_reading_that_was_under_the_reserve_when_read_holds_after_it_ages(
    store: Store, reserved: str
) -> None:
    """The reserve then was 20% of 5 of 7 days left, 14%; now, with a day left, it is 3%. Ten percent left."""
    at = now()
    machine(store, {
        'window': 'week', 'label': 'the weekly window', 'length': 7 * DAY, 'used': 90,
        'resets': int(at + DAY), 'seen': int(at - 4 * DAY),
    })  # fmt: skip
    said = rules.why_not(
        scene.Scene(store, 'thing'), scene.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    )
    assert said is not None and said.rule == 'reserve'
    assert 'The reserve the owner keeps is 20%, and it shrinks towards the reset: now it is 14%.' in said.text


def test_the_length_the_runner_sends_is_the_one_the_reserve_shrinks_by(store: Store, reserved: str) -> None:
    """A five-hour window with 3 hours left: the reserve is 20 * 3 / 5 = 12%. Left 10% holds it."""
    at = now()
    machine(store, {
        'window': 'five_hour', 'label': 'the five-hour window', 'length': 5 * 3600.0, 'used': 90,
        'resets': int(at + 3 * 3600), 'seen': int(at),
    })  # fmt: skip
    said = rules.why_not(
        scene.Scene(store, 'thing'), scene.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    )
    assert said is not None and 'has 10% left of the five-hour window' in said.text


def test_a_line_without_a_length_holds_nothing_and_is_no_error(store: Store, reserved: str) -> None:
    at = now()
    floor_sessions.hello(store, 'box', {**BOX, 'windows': [
        {'window': 'week', 'used': 95, 'resets': int(at + 3 * DAY), 'seen': int(at)},
    ]})  # fmt: skip
    assert kairos_rule(store) is None  # not 'strange' either: a line from an older runner is no error


def test_a_length_that_is_not_a_positive_number_is_refused(store: Store, project: str) -> None:
    at = now()
    for length in (0, -5, 'week'):
        with pytest.raises(Refused):
            floor_sessions.hello(store, 'box', {**BOX, 'windows': [
                {'window': 'week', 'length': length, 'used': 1, 'resets': int(at), 'seen': int(at)},
            ]})  # fmt: skip


def test_only_the_owner_sets_the_reserve(store: Store, project: str) -> None:
    """Also not in a project a session makes itself."""
    with pytest.raises(Refused, match='Only the owner'):
        projects.update(
            store, Who('agent', 'Builder'), project, settings={'reserve': 5, 'check': 'make check'}
        )
    assert projects.get(store, project)['settings']['reserve'] == 0
    assert projects.update(store, OWNER, project, settings={'reserve': 5})['settings']['reserve'] == 5


def test_every_way_that_starts_or_wakes_a_session_for_the_factory_is_held_under_the_reserve(
    store: Store, reserved: str
) -> None:
    """The factory's own starts and words (Kairos and the orchestrator; the list is on KAI-36). Each one
    is refused, or does nothing, while the reserve holds: no session appears and none changes. The owner's
    goes on."""
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})
    floor_orchestrator.wake(store)  # what was there before is not news
    tickets_write.comment(
        store, OWNER, 'thing', 'T-1', 'Something new'
    )  # the owner's: it wakes the orchestrator
    boss = Who('agent', 'Orchestrator', session='boss')
    store.add(
        'sessions', id='boss', project='thing', machine='box', role='orchestrator', state='ended',
        ours=1, lead_of='', started=now() - 2 * DAY, updated=now(),
    )  # fmt: skip  # over: news must start a new orchestrator, the path the reserve has to hold
    ended_session(store)
    store.add(
        'sessions', id='idle-one', project='thing', machine='box', role='builder', state='idle', ours=1,
        ticket='T-1', lead_of=None, started=now() - 2 * DAY, updated=now(), name='builder T-1',
    )  # fmt: skip
    docs.save(store, OWNER, 'thing', 'roles/docs-check', 'See whether the documents hold.')
    line = schedule.add(store, OWNER, 'thing', {'name': 'Docs check', 'role': 'docs-check'})
    machine(store, window(used=95, left=3 * DAY))

    def sessions() -> list[tuple[str, str]]:
        return sorted((row['id'], row['state']) for row in store.all('SELECT id, state FROM sessions'))

    attempts = {
        'the orchestrator starts a ticket': lambda: floor_sessions.start(store, boss, 'thing', 'T-1'),
        'a schedule starts its session': lambda: runs.start_run(store, line),
        'Kairos wakes the orchestrator with news': lambda: floor_orchestrator.wake(store),
        'Kairos starts the orchestrator with a message': lambda: floor_orchestrator._to_lead(
            store, KAIROS, 'thing', 'Kairos', 'Hello', [spoken.by(KAIROS, 'news')]
        ),
        'the orchestrator says to a stopped session': lambda: floor_orchestrator.say(
            store, boss, 'asker', 'Go on'
        ),
        'the orchestrator says to an idle session': lambda: floor_orchestrator.say(
            store, boss, 'idle-one', 'Go on'
        ),
    }
    for name, attempt in attempts.items():
        before = sessions()
        try:
            result = attempt()
        except Refused as no:
            assert 'reserve' in str(no), name
        else:
            assert not result, name  # nothing started, nothing was told
        assert sessions() == before, name

    floor_orchestrator.say(store, OWNER, 'asker', 'Go on with it')  # the owner's words are not held
    assert shared.session(store, 'asker')['state'] != 'ended'
    tickets_write.add(store, OWNER, 'thing', 'Other work', key='T-2', state='ready')
    assert (
        floor_sessions.start(store, OWNER, 'thing', 'T-2')['state'] == 'queued'
    )  # the owner's start is not held


def test_news_under_the_reserve_is_kept_and_told_once_and_whole(store: Store, reserved: str) -> None:
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})
    floor_orchestrator.wake(store)  # what was there before is not news
    machine(store, window(used=95, left=3 * DAY))
    tickets_write.comment(
        store, OWNER, 'thing', 'T-1', 'First news'
    )  # the owner's: it wakes the orchestrator
    assert floor_orchestrator.wake(store) == []
    tickets_write.comment(store, AGENT, 'thing', 'T-1', 'Second news')
    assert floor_orchestrator.wake(store) == []
    assert floor_orchestrator.orchestrator(store, 'thing') is None  # nothing started, nothing told
    machine(store, window(used=10, left=3 * DAY))  # the reserve holds nothing now
    assert floor_orchestrator.wake(store) == ['thing']
    told = [m['text'] for m in floor_orchestrator.thread(store, OWNER, 'thing') if m['who'] == 'Kairos']
    assert len(told) == 1 and 'First news' in told[0] and 'Second news' in told[0], told
    assert floor_orchestrator.wake(store) == []  # told once: nothing is kept any more


def said_to(store: Store, text: str) -> int:
    """How many times the orchestrator's log holds this text."""
    return sum(1 for m in floor_orchestrator.thread(store, OWNER, 'thing') if m['text'] == text)


def test_a_question_under_the_reserve_waits_and_is_told_once_when_the_reserve_ends(
    store: Store, reserved: str
) -> None:
    machine(store, window(used=95, left=3 * DAY))
    asked = floor_orchestrator.ask_orchestrator(store, HAND, 'thing', 'Wake up?')  # kept, not refused
    assert 'reserve' in asked['waits'], asked  # the session is told that it waits for the reserve
    assert floor_orchestrator.orchestrator(store, 'thing') is None
    floor_orchestrator.wake(store)  # the reserve still holds: nothing is told, nothing woken
    assert floor_orchestrator.orchestrator(store, 'thing') is None
    assert said_to(store, 'Wake up?') == 0
    machine(store, window(used=10, left=3 * DAY))
    floor_orchestrator.wake(
        store
    )  # the reserve has ended: the orchestrator is woken, and told the question once
    assert said_to(store, 'Wake up?') == 1
    floor_orchestrator.wake(store)
    assert said_to(store, 'Wake up?') == 1


def test_news_under_the_reserve_is_told_whole_before_the_questions_once_it_ends(
    store: Store, reserved: str
) -> None:
    projects.update(store, OWNER, 'thing', settings={'coordinator': True})
    floor_orchestrator.wake(store)  # what was there before is not news
    machine(store, window(used=95, left=3 * DAY))
    floor_orchestrator.ask_orchestrator(store, HAND, 'thing', 'Wake up?')
    tickets_write.comment(
        store, OWNER, 'thing', 'T-1', 'First news'
    )  # the owner's: it wakes the orchestrator
    assert floor_orchestrator.wake(store) == []
    tickets_write.comment(store, AGENT, 'thing', 'T-1', 'Second news')
    assert floor_orchestrator.wake(store) == []
    machine(store, window(used=10, left=3 * DAY))
    assert floor_orchestrator.wake(store) == ['thing']
    news = [m for m in floor_orchestrator.thread(store, OWNER, 'thing') if m['who'] == 'Kairos']
    assert len(news) == 1 and 'First news' in news[0]['text'] and 'Second news' in news[0]['text']
    question = [m for m in floor_orchestrator.thread(store, OWNER, 'thing') if m['text'] == 'Wake up?']
    assert len(question) == 1 and news[0]['at'] <= question[0]['at']  # the news first, then the question
    assert floor_orchestrator.wake(store) == []  # told once: nothing is kept any more
    assert said_to(store, 'Wake up?') == 1


def test_the_label_says_which_window_holds_today(store: Store) -> None:
    label = (Path(floor.__file__).parent.parent / 'web' / 'js' / 'phases.js').read_text()
    line = next(one for one in label.splitlines() if 'It holds on the weekly window' in one)
    assert 'weekly window' in line and 'five-hour' in line
    assert 'holds nothing' in line


def test_a_reset_that_is_only_a_time_is_the_next_time_of_day() -> None:
    at_five = datetime(2026, 12, 19, 17, 0).timestamp()
    assert _when('6pm', at_five) == datetime(2026, 12, 19, 18, 0).timestamp()
    assert (
        _when('6pm', datetime(2026, 12, 19, 19, 0).timestamp()) == datetime(2026, 12, 20, 18, 0).timestamp()
    )
    utc = datetime(2026, 12, 19, 17, 0, tzinfo=UTC).timestamp()
    assert _when('6pm (UTC)', utc) == datetime(2026, 12, 19, 18, 0, tzinfo=UTC).timestamp()


def test_a_five_hour_line_with_only_a_time_is_read() -> None:
    text = 'Current session: 40% used · resets 6pm'
    (line,) = _plan(text)
    assert line == {'title': 'Current session', 'percent': 40, 'resets': '6pm'}
    (one,) = _windows(_plan(text), datetime(2026, 12, 19, 17, 0).timestamp())
    assert (one['window'], one['used']) == ('five_hour', 40)


def test_a_machine_with_no_readable_window_is_said_so_when_a_reserve_is_set(
    store: Store, reserved: str
) -> None:
    machine(store)  # no window at all, as from an older runner
    note = rules.reserve_gap(store, projects.get(store, reserved)['settings'])
    assert note.startswith('The Claude plan on Box has no readable window')
    assert '20%' in note and 'holds nothing' in note


def test_no_note_when_there_is_a_reading_or_no_reserve_or_no_machine_on(store: Store, reserved: str) -> None:
    settings = projects.get(store, reserved)['settings']
    machine(store, window(used=10, left=3 * DAY))  # a reading: nothing to say
    assert rules.reserve_gap(store, settings) == ''
    assert rules.reserve_gap(store, {**settings, 'reserve': 0}) == ''  # the reserve is off
    machine(store)
    store.run('UPDATE machines SET seen = 0 WHERE id = ?', 'box')  # the machine is off: it holds nothing
    assert rules.reserve_gap(store, settings) == ''


def test_the_overview_carries_the_note_for_the_owner(hub: Hub, store: Store, reserved: str) -> None:
    machine(store)
    shown = hub.web.get('/api/overview').json()['projects'][0]
    assert 'has no readable window' in shown['reserve_gap']


@pytest.mark.parametrize(
    ('resets', 'read'),
    [
        ('Dec 25 at 3am (Europe/Brussels)', utc(2026, 12, 19, 2)),
        ('Jan 1, 2027 at 3am (Europe/Brussels)', utc(2026, 12, 26, 2)),
        ('Jan 1, 2027, 2am (UTC)', utc(2026, 12, 26, 2)),
    ],
)
def test_the_reset_is_read_and_the_reserve_holds_on_it(
    store: Store, reserved: str, monkeypatch: pytest.MonkeyPatch, resets: str, read: float
) -> None:
    """However Claude Code writes the reset, its week is a window, and the reserve holds on it. At 90% used,
    with six days left, the reserve is 17%; ten percent is left."""
    for name, module in list(sys.modules.items()):  # every part of the floor that reads the clock as `now`
        if name.startswith('kairos.floor.') and getattr(module, 'now', None) is now:
            monkeypatch.setattr(module, 'now', lambda: read)
    text = f'Current week (all models): 90% used · resets {resets}'
    floor_sessions.hello(
        store,
        'box',
        {**BOX, 'plan': _plan_lines(text, read), 'windows': _windows(_plan_lines(text, read), read)},
    )
    assert kairos_rule(store) == 'reserve'


def test_a_reset_the_runner_cannot_read_is_named_with_its_machine(store: Store, reserved: str) -> None:
    text = 'Current week (all models): 59% used · resets Dec 25 at 3am (Nowhere/Town)'
    floor_sessions.hello(store, 'box', {**BOX, 'plan': _plan_lines(text, now())})
    gap = rules.reserve_gap(store, {'reserve': 20})
    assert 'The Claude plan on Box has no readable window' in gap
    assert (
        'Kairos cannot read the reset of Current week (all models) on Box: "Dec 25 at 3am (Nowhere/Town)"'
        in gap
    )


def test_a_reset_that_is_read_is_not_named(store: Store, reserved: str) -> None:
    text = 'Current week (all models): 59% used · resets Dec 25 at 3am (Europe/Brussels)'
    floor_sessions.hello(store, 'box', {**BOX, 'plan': _plan_lines(text, now())})
    assert 'cannot read' not in rules.reserve_gap(store, {'reserve': 20})


def plan_reading(store: Store, percent: int, reset_at: float | None) -> None:
    """A machine that reads its plan as 'percent' used, its week's reset at `reset_at` (unix seconds)."""
    line = {
        'title': 'Current week (all models)', 'percent': percent, 'resets': 'Dec 25 at 3am (Europe/Brussels)',
        'reset_at': reset_at,
    }  # fmt: skip
    floor_sessions.hello(store, 'box', {**BOX, 'plan': [line]})


def test_a_plan_nearly_used_up_holds_until_its_reset(store: Store, project: str) -> None:
    plan_reading(store, 95, now() + DAY)
    said = rules._plan_holds(scene.Scene(store, project), None)
    assert said is not None and said.rule == 'plan'
    assert 'is 95% used' in said.text and 'until that is set back' in said.text


def test_a_plan_reading_counts_for_nothing_once_its_reset_has_passed(store: Store, project: str) -> None:
    plan_reading(store, 95, now() - 60)  # the reset was a minute ago: what was read of it is old news
    assert rules._plan_holds(scene.Scene(store, project), None) is None


def test_a_plan_reading_whose_reset_is_not_known_holds_as_before(store: Store, project: str) -> None:
    plan_reading(store, 95, None)
    said = rules._plan_holds(scene.Scene(store, project), None)
    assert said is not None and said.rule == 'plan'


def test_a_reset_that_has_passed_is_never_named_as_still_to_come(store: Store, reserved: str) -> None:
    plan_reading(store, 95, now() - 60)
    assert rules._plan_holds(scene.Scene(store, reserved), None) is None
    machine(store, window(used=95, left=-60))  # a reserve whose window has reset
    assert kairos_rule(store) is None


def test_the_reserve_is_named_by_the_percent_the_owner_set_and_shrinks_towards_the_reset(
    store: Store, reserved: str
) -> None:
    machine(store, window(used=95, left=3 * DAY))  # 3 of 7 days left: 20 * 3 / 7 is about 9%
    said = floor_board.board(store, OWNER, 'thing')[0]['why']
    assert (
        'The reserve the owner keeps is 20%, and it shrinks towards the reset: now it is 9%.' in said['text']
    )


def test_a_reserve_that_is_on_is_never_said_to_be_0_percent(store: Store, reserved: str) -> None:
    machine(store, window(used=100, left=3600))  # nothing left, and the reserve is a tenth of a percent
    said = floor_board.board(store, OWNER, 'thing')[0]['why']
    assert said['rule'] == 'reserve'
    assert (
        'now it is less than 1%.' in said['text']
    )  # the plan's own '0% left' is true; the reserve is not 0%
    assert 'now it is 0%' not in said['text']
