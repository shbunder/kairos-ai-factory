"""The first page's row for a project: what is finished and how many of it this week, the open work by state,
and how the backlog changed over seven days. Each rule has a test here that fails without it."""

from collections.abc import Iterator

import pytest
import test_pace
from test_pace import DAY, MONDAY, go

from kairos import pace, tickets_write
from kairos.store import Store
from kairos.who import KAIROS, OWNER

at = test_pace.at  # the clock of the board, as in test_pace.py


@pytest.fixture(autouse=True)
def old(store: Store, project: str) -> Iterator[None]:
    """The project is older than a week, unless a test says otherwise."""
    store.set('projects', {'id': project}, created=MONDAY - 30 * DAY)
    yield


def glance(store: Store) -> dict:
    return pace.glance(store, 'thing')


def finish(store: Store, at: list[float], day: float, key: str, who: object = OWNER) -> None:
    for state in ('ready', 'building', 'built', 'done'):
        go(store, at, day, key, state, who=who)


def test_finished_is_the_done_tickets_and_dropped_is_counted_apart(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2')
    tickets_write.add(store, OWNER, project, 'Three', key='T-3')
    finish(store, at, 1, 'T-1')
    go(store, at, 1, 'T-2', 'dropped')
    at[0] = MONDAY + 2 * DAY
    result = glance(store)
    assert (result['done'], result['dropped']) == (1, 1)


def test_a_close_kairos_made_is_done_but_not_this_weeks_speed(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    finish(store, at, 1, 'T-1', who=KAIROS)
    at[0] = MONDAY + 2 * DAY
    result = glance(store)
    assert (result['done'], result['finished_week']) == (1, 0)


def test_finished_this_week_counts_the_last_seven_days_only(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2')
    finish(store, at, 1, 'T-1')
    finish(store, at, 5, 'T-2')
    at[0] = MONDAY + 9 * DAY  # T-1 was eight days ago: done, but not this week
    result = glance(store)
    assert (result['done'], result['finished_week']) == (2, 1)
    assert result['finished_days'] == [0, 0, 0, 1, 0, 0, 0]  # the day of T-2; the last one ends now


def test_the_backlog_change_counts_what_enters_and_leaves_it(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='idea')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2', state='ready')
    tickets_write.add(store, OWNER, project, 'Three', key='T-3', state='ready')
    go(store, at, 1, 'T-3', 'building')  # before the window: it leaves the backlog then
    at[0] = MONDAY + 4 * DAY
    tickets_write.add(store, OWNER, project, 'Four', key='T-4', state='idea')  # new in the window: enters
    tickets_write.add(store, OWNER, project, 'Five', key='T-5', state='ready')  # new in the window: enters
    go(store, at, 5, 'T-1', 'ready')  # idea to ready: stays in the backlog
    go(store, at, 6, 'T-2', 'building')  # taken up: leaves
    go(store, at, 7, 'T-3', 'ready')  # sent back: enters
    go(store, at, 8, 'T-1', 'dropped')  # dropped out of the backlog: leaves
    at[0] = MONDAY + 10 * DAY
    result = glance(store)
    # new T-4 and T-5, sent back T-3: in; taken up T-2, dropped T-1: out
    assert result['backlog_change'] == 1 + 1 + 1 - 1 - 1


def test_a_move_of_a_ticket_whose_earlier_state_is_not_kept_is_not_counted(
    store: Store, project: str, at: list[float]
) -> None:
    """A ticket added quietly has no line for its start: its first move cannot say where it came from."""
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='idea', quiet=True)
    at[0] = MONDAY + 5 * DAY
    go(store, at, 5, 'T-1', 'building')
    at[0] = MONDAY + 6 * DAY
    assert glance(store)['backlog_change'] == 0


def test_a_project_younger_than_a_week_says_since_when(store: Store, project: str, at: list[float]) -> None:
    store.set('projects', {'id': project}, created=MONDAY + DAY)
    at[0] = MONDAY + 2 * DAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='idea')
    tickets_write.add(store, OWNER, project, 'Two', key='T-2', state='ready')
    at[0] = MONDAY + 3 * DAY
    result = glance(store)
    assert (result['since'], result['backlog_change']) == (MONDAY + DAY, 2)


def test_an_older_project_has_no_since(store: Store, project: str, at: list[float]) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='idea')
    at[0] = MONDAY + 10 * DAY
    assert glance(store)['since'] is None


def test_the_open_states_are_counted_for_the_bar_and_a_state_with_none_is_zero(
    store: Store, project: str, at: list[float]
) -> None:
    at[0] = MONDAY
    tickets_write.add(store, OWNER, project, 'One', key='T-1', state='idea')
    states = {s['id']: s['n'] for s in glance(store)['states']}
    assert states == {'idea': 1, 'ready': 0, 'building': 0, 'built': 0, 'done': 0, 'dropped': 0}
