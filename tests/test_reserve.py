"""The owner's reserve on the Claude plan: what Claude Code reports, as plain numbers, and what it holds."""

import pytest

from kairos import floor, projects, tickets
from kairos.errors import Refused
from kairos.runner.agents.claude_code import _plan, _when, _windows
from kairos.store import Store, now
from kairos.who import KAIROS, OWNER, Who

DAY = 86400.0
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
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
        {'window': 'week', 'used': 32, 'resets': RESET_AT, 'seen': int(READ_AT)}
    ]


def test_a_line_that_is_not_understood_gives_no_window() -> None:
    assert _windows(_plan('Current week (all models): 32% used · resets sometime'), READ_AT) == []


# The hub's rule. The machines say what their runner read; the reserve is 20% in these tests.


@pytest.fixture
def reserved(store: Store, project: str) -> str:
    projects.update(store, OWNER, project, settings={'auto': True, 'reserve': 20})
    tickets.add(store, OWNER, project, 'Work', key='T-1', state='ready')
    return project


def window(used: float, left: float, seen_ago: float = 0.0) -> dict:
    """A week of which `left` seconds remain, read `seen_ago` seconds ago."""
    at = now()
    return {'window': 'week', 'used': used, 'resets': int(at + left), 'seen': int(at - seen_ago)}


def machine(store: Store, *windows: dict) -> None:
    floor.hello(store, 'box', {**BOX, 'windows': list(windows)})


def kairos_rule(store: Store) -> str | None:
    """The rule the board shows for a ticket that starts by itself; None when it can start."""
    said = floor.why_not(
        floor.Scene(store, 'thing'), floor.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    )
    return said and said.rule


def test_under_the_reserve_nothing_starts_by_itself(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3 * DAY))  # 5% left; the reserve is 20 * 3/7, about 9%
    said = floor.board(store, OWNER, 'thing')[0]['why']
    assert (said['rule'], said['starts']) == ('reserve', False), said
    assert 'The Claude plan on Box has 5% left' in said['text']
    assert floor.dispatch(store) == []
    assert tickets.get(store, 'thing', 'T-1')['session'] is None


def test_the_orchestrator_does_not_start_it_either(store: Store, reserved: str) -> None:
    store.add(
        'sessions', id='boss', project='thing', machine='box', role='orchestrator', state='working',
        ours=1, lead_of='', started=now() - 2 * DAY, updated=now(),
    )  # fmt: skip
    machine(store, window(used=95, left=3 * DAY))
    said = floor.why_not(floor.Scene(store, 'thing'), floor.Wish(
        tickets.get(store, 'thing', 'T-1'), Who('agent', 'Orchestrator', session='boss'), 'builder',
    ))  # fmt: skip
    assert said is not None and (said.rule, said.starts) == ('reserve', False)


def test_the_owner_starts_what_they_choose(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3 * DAY))
    assert floor.start(store, OWNER, 'thing', 'T-1')['state'] == 'queued'


def test_above_the_reserve_it_starts(store: Store, reserved: str) -> None:
    machine(store, window(used=90, left=3 * DAY))  # 10% left; the reserve is about 9%
    assert kairos_rule(store) != 'reserve'


def test_the_reserve_shrinks_to_nothing_at_the_reset(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3600))  # an hour left: the reserve is about 0.1%
    assert kairos_rule(store) != 'reserve'


def test_an_old_reading_under_the_reserve_holds_until_the_reset(store: Store, reserved: str) -> None:
    machine(store, window(used=95, left=3 * DAY, seen_ago=7200))
    said = floor.why_not(
        floor.Scene(store, 'thing'), floor.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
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
    projects.update(store, OWNER, project, settings={'auto': True, 'reserve': 0})
    tickets.add(store, OWNER, project, 'Work', key='T-1', state='ready')
    machine(store, window(used=99, left=3 * DAY))
    assert kairos_rule(store) != 'reserve'


def test_the_reserve_is_a_percentage_from_0_to_100(store: Store, project: str) -> None:
    with pytest.raises(Refused):
        projects.update(store, OWNER, project, settings={'reserve': 101})
    with pytest.raises(Refused):
        projects.update(store, OWNER, project, settings={'reserve': -5})


def test_a_report_with_text_for_numbers_is_refused(store: Store, project: str) -> None:
    with pytest.raises(Refused):
        floor.hello(
            store, 'box', {**BOX, 'windows': [{'window': 'week', 'used': 1, 'resets': 'soon', 'seen': 1}]}
        )
