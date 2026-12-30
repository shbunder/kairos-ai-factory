"""How fast a project's work goes, from the board's own activity: stories finished per week, the time from
ready to done, and the time in each state. Each rule has a test here that fails without it."""

from datetime import datetime
from typing import Any

import pytest

from kairos import clock, pace, projects, tickets, tickets_claim, tickets_move, tickets_write
from kairos.store import Store
from kairos.who import KAIROS, OWNER

DAY = 86400.0
MONDAY = datetime(2026, 12, 7).timestamp()  # a Monday, by the clock of the hub: the week of the first ticket
assert datetime(2026, 12, 7).weekday() == 0


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The hub's clock for the board and for the weeks: `at[0]` is now."""
    moment = [MONDAY]
    monkeypatch.setattr(clock, 'now', lambda: moment[0])
    for module in (
        tickets,
        tickets_claim,
        tickets_move,
        tickets_write,
    ):  # each part of the tickets that reads the clock
        monkeypatch.setattr(module, 'now', lambda: moment[0])
    return moment


def go(store: Store, at: list[float], day: float, key: str, state: str, who: Any = OWNER) -> None:
    at[0] = MONDAY + day * DAY
    tickets_move.move(store, who, 'thing', key, state, why='checked by hand')


def flow(store: Store) -> dict[str, Any]:
    return pace.flow(store, 'thing')


def test_a_story_finished_by_a_person_counts_its_week_and_its_time_from_ready(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    go(store, at, 1, 'T-1', 'ready')
    go(store, at, 2, 'T-1', 'building')
    go(store, at, 3, 'T-1', 'built')
    go(store, at, 4, 'T-1', 'done')
    at[0] = MONDAY + 6 * DAY  # a Sunday of the same week
    result = flow(store)
    assert (result['weeks'][0]['stories'], result['weeks'][0]['closed_by_kairos']) == (1, 0)
    assert result['finished'] == {'stories': 1, 'timed': 1, 'median': round(3 * DAY)}


def test_a_move_of_kairos_closes_apart_and_is_not_timed(store: Store, project: str, at: list[float]) -> None:
    """Many tickets closed at one moment when a version starts: that is not the week their work was done."""
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    go(store, at, 1, 'T-1', 'built')
    at[0] = MONDAY + 5 * DAY
    tickets_move.move(store, KAIROS, project, 'T-1', 'done', why='reviewed and on the main branch')
    at[0] = MONDAY + 6 * DAY
    result = flow(store)
    assert result['weeks'][0]['stories'] == 0
    assert result['weeks'][0]['closed_by_kairos'] == 1
    assert result['finished'] == {'stories': 0, 'timed': 0, 'median': None}
    assert result['holes']['closed_by_kairos'] == 1
    built = next(s for s in result['states'] if s['state'] == 'Built')
    assert (built['visits'], built['not_timed']) == (0, 1)  # the stretch ended at the hub's moment: not timed


def test_the_time_in_each_state_counts_every_visit_of_a_ticket_that_went_back_and_forth(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    go(store, at, 0, 'T-1', 'building')
    go(store, at, 1, 'T-1', 'ready')
    go(store, at, 2, 'T-1', 'building')
    at[0] = MONDAY + 4 * DAY
    building = next(s for s in flow(store)['states'] if s['state'] == 'Building')
    # the first visit lasted a day; the second is still open, so it is standing and not timed yet
    assert (building['visits'], building['total'], building['median']) == (1, round(DAY), round(DAY))
    assert building['standing'] == 1
    go(store, at, 4, 'T-1', 'ready')
    assert next(s for s in flow(store)['states'] if s['state'] == 'Building')['visits'] == 2
    assert next(s for s in flow(store)['states'] if s['state'] == 'Building')['total'] == round(3 * DAY)


def test_a_state_taken_out_since_keeps_its_time(store: Store, project: str, at: list[float]) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    go(store, at, 1, 'T-1', 'built')
    go(store, at, 2, 'T-1', 'building')
    settings = projects.get(store, project)['settings']
    kept = [s for s in settings['states'] if s['id'] != 'built']
    projects.update(store, OWNER, project, settings={'states': kept})
    built = next(s for s in flow(store)['states'] if s['state'] == 'Built')
    assert (built['column'], built['visits'], built['median']) == (None, 1, round(DAY))


def test_a_ticket_without_its_starting_state_says_so_and_times_nothing_before_its_first_move(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'Old', key='T-1', quiet=True)  # as an earlier board brings it in
    tickets_write.add(store, OWNER, project, 'Never moved', key='T-2', quiet=True)
    go(store, at, 1, 'T-1', 'ready')
    result = flow(store)
    assert result['holes']['start'] == 1  # T-1: the state it began in is not kept
    assert result['holes']['unrecorded'] == 1  # T-2: no line at all
    assert next(s for s in result['states'] if s['state'] == 'Ready')['standing'] == 1


def test_a_finished_story_with_no_record_of_ready_is_not_timed(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'Old', key='T-1', quiet=True)
    go(store, at, 3, 'T-1', 'done')
    result = flow(store)
    assert result['finished'] == {'stories': 1, 'timed': 0, 'median': None}
    assert result['holes']['no_ready'] == 1


def test_only_stories_count_as_finished(store: Store, project: str, at: list[float]) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'A bug', key='T-1', type='bug')
    go(store, at, 1, 'T-1', 'done')
    assert flow(store)['finished'] == {'stories': 0, 'timed': 0, 'median': None}


def test_the_median_of_the_time_from_ready_is_over_each_story(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    for key, days in (('T-1', 1), ('T-2', 2), ('T-3', 9)):
        tickets_write.add(store, OWNER, project, key, key=key)
        go(store, at, 0, key, 'ready')
        go(store, at, days, key, 'done')
    assert flow(store)['finished'] == {'stories': 3, 'timed': 3, 'median': round(2 * DAY)}


def test_the_time_from_ready_starts_at_the_last_time_it_came_to_ready(
    store: Store, project: str, at: list[float]
) -> None:
    """A story that went back to ready before it was finished is timed from that last time."""
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    go(store, at, 1, 'T-1', 'ready')
    go(store, at, 5, 'T-1', 'building')
    go(store, at, 6, 'T-1', 'ready')
    go(store, at, 7, 'T-1', 'done')
    assert flow(store)['finished'] == {'stories': 1, 'timed': 1, 'median': round(DAY)}


def test_a_week_is_counted_by_the_clock_of_the_hub(store: Store, project: str, at: list[float]) -> None:
    """A finish on the Sunday before the Monday after counts in the week it falls in."""
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    go(store, at, 6.9, 'T-1', 'done')  # Sunday, late
    at[0] = MONDAY + 7 * DAY  # the next Monday
    weeks = flow(store)['weeks']
    assert [w['stories'] for w in weeks[:2]] == [0, 1]


def test_the_weeks_are_the_eight_of_time_per_week(store: Store, project: str, at: list[float]) -> None:
    at[0] = MONDAY
    weeks = flow(store)['weeks']
    assert len(weeks) == 8 and [w['week'] for w in weeks] == [
        clock.week_windows(MONDAY, 8)[n][0] for n in range(8)
    ]


def test_the_board_says_when_its_record_begins(store: Store, project: str, at: list[float]) -> None:
    at[0] = MONDAY + 2 * DAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    assert flow(store)['since'] == MONDAY + 2 * DAY
    assert flow(store)['ready'] == 'Ready' and flow(store)['done'] == 'Done'
