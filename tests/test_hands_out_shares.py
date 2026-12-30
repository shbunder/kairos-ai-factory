"""Kairos hands out the free places by the shares of the projects. The project furthest below its share gets
the
place; a project with no work that fits leaves it to the others; a share of 0 starts nothing by itself; use
is what
sessions cost, halved for every three days; and when the plan runs low, reviews go before new builds."""

import sys
import time
from datetime import UTC, datetime
from typing import Any

import pytest
from conftest import REPO

from kairos import clock, projects, shares, tickets_write
from kairos import store as store_module
from kairos.floor import handout
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, new_id
from kairos.who import OWNER

DAY = 86400.0
HOUR = 3600.0
SESSION = 6 * HOUR  # how long each simulated session runs: the clock steps as long
COST = 1.0  # what each simulated session costs
START = datetime(2026, 12, 7).timestamp()  # a Monday, as the hub's clock sees it
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 1}
MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 1, 'has': ['linux', 'xcodebuild']}


@pytest.fixture
def moment(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The hub's clock, in every part that reads it: `moment[0]` is now. The runs below move it on."""
    now = [START]

    def fake() -> float:
        return now[0]

    for name, module in list(sys.modules.items()):  # every part of the hub that reads the clock by its name
        if not name.startswith('kairos'):
            continue
        found = getattr(module, 'now', None)
        if callable(found) and getattr(found, '__module__', '') in ('kairos.store', 'kairos.clock'):
            monkeypatch.setattr(module, 'now', fake)
    monkeypatch.setattr(clock, 'now', fake)
    monkeypatch.setattr(store_module, 'now', fake)  # what is imported after this: the same clock
    return now


def add_project(store: Store, id: str, tickets: int = 4, **settings: Any) -> None:
    """A project the owner switched on, with `tickets` ready tickets, and no limit that would stop a run. The
    project named thing is the one the `project` fixture made: it is only given its tickets and switched
    on."""
    if id != 'thing':
        projects.create(
            store, OWNER, id, id.title(), '', REPO.replace('thing', id), {'prefix': id[:1].upper()}
        )
    limits = {'builder_starts_per_ticket': 10**6, 'sessions_per_day': 10**6, 'at_most': {'building': 10**6}}
    projects.update(store, OWNER, id, settings={'coordinator': True, **limits, **settings})
    for n in range(tickets):
        tickets_write.add(store, OWNER, id, f'Work {n}', key=f'{id[:2].upper()}-{n}', state='ready')


def box(store: Store, room: int = 1, **more: Any) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'room': room, **more})


def run(store: Store, moment: list[float], hours: float) -> list[str]:
    """The clock for `hours`, one step of a session's length at a time. Each step the runner reports, every
    session that has run its length is over, and its ticket goes on: a build waits for review, a review goes
    back to be built. Then the round hands out what is free. Returns what was started, as project/key."""
    started: list[str] = []
    for _ in range(int(hours // 6)):
        moment[0] += SESSION
        store.run("UPDATE machines SET seen = ? WHERE id = 'box'", moment[0])
        over = store.all(
            "SELECT * FROM sessions WHERE state IN ('queued', 'starting', 'working') AND started <= ?",
            moment[0] - SESSION,
        )
        for one in over:
            store.set('sessions', {'id': one['id']}, state='ended', cost=COST, updated=moment[0])
            store.run(
                'UPDATE tickets SET session = NULL,'
                " state = CASE WHEN ? = 'builder' THEN 'built' ELSE 'ready' END"
                ' WHERE project = ? AND key = ?',
                one['role'],
                one['project'],
                one['ticket'],
            )
        started += handout.hand_out(store)
    return started


def starts_since(store: Store, since: float) -> dict[str, int]:
    rows = store.all(
        'SELECT project, COUNT(*) AS n FROM sessions WHERE ours = 1 AND started >= ? GROUP BY project', since
    )
    return {row['project']: row['n'] for row in rows}


def cost_of(store: Store, project: str, ago: float, cost: float, state: str = 'ended') -> None:
    """A session of the project that cost `cost`, and was last updated `ago` seconds before now."""
    at = time.time() - ago
    store.add(
        'sessions', id=new_id(), ours=1, ticket=None, role='builder', project=project, machine='box',
        state=state, started=at, updated=at, cost=cost,
    )  # fmt: skip


@pytest.mark.parametrize('thing_share', [25, 50, 75])
def test_endless_work_in_two_projects_gets_its_share_of_the_places(
    store: Store, project: str, moment: list[float], thing_share: int
) -> None:
    box(store)
    add_project(store, 'thing')
    add_project(store, 'alpha')
    shares.divide(store, OWNER, {'thing': thing_share, 'alpha': 100 - thing_share})
    run(store, moment, 24 * 10)  # the first days, while the use settles
    since = moment[0]
    run(store, moment, 24 * 30)
    counts = starts_since(store, since)
    got = 100 * counts['thing'] / (counts['thing'] + counts['alpha'])
    assert abs(got - thing_share) <= 3, counts


def test_a_project_without_work_leaves_no_place_empty(
    store: Store, project: str, moment: list[float]
) -> None:
    box(store)
    add_project(store, 'thing')
    add_project(store, 'alpha', tickets=0)  # alpha has nothing that fits: thing has every place, all the time
    started = run(store, moment, 24 * 5)
    assert len(started) == 20  # one place in every six hours, and never an empty one
    assert all(one.startswith('thing/') for one in started)


def test_a_project_that_comes_back_gets_a_few_days_of_extra_turns_and_no_more(
    store: Store, project: str, moment: list[float]
) -> None:
    box(store)
    add_project(store, 'alpha')
    add_project(store, 'thing', tickets=0)  # thing has no work for 30 days, so alpha has every place
    run(store, moment, 24 * 30)
    for n in range(4):
        tickets_write.add(store, OWNER, 'thing', 'Work', key=f'TH-{n}', state='ready')
    since = moment[0]
    run(store, moment, 24 * 5)  # 20 places in five days, which are split evenly once it is caught up
    counts = starts_since(store, since)
    extra = counts['thing'] - 20 / 2
    assert extra <= 3 * DAY / SESSION, counts  # its own turns for about three days, and then no more


def test_a_share_of_nothing_starts_nothing_by_itself(store: Store, project: str) -> None:
    box(store, room=9)
    add_project(store, 'thing', tickets=2)
    add_project(store, 'alpha', tickets=2)
    shares.divide(store, OWNER, {'alpha': 0, 'thing': 100})
    assert handout.hand_out(store) == [
        'thing/TH-0'
    ]  # one ticket a project a round; alpha gets no place at all
    assert handout.hand_out(store) == ['thing/TH-1']
    assert all(one['project'] != 'alpha' for one in store.all('SELECT project FROM sessions WHERE ours = 1'))


def test_the_project_furthest_below_its_share_gets_the_place(store: Store, project: str) -> None:
    box(store, room=1)
    add_project(store, 'thing', tickets=1)
    add_project(store, 'alpha', tickets=1)
    shares.divide(
        store, OWNER, {'thing': 25, 'alpha': 75}
    )  # alpha has 75 of the pie, and has used nothing yet
    assert handout.hand_out(store) == ['alpha/AL-0']


def test_a_session_that_cost_three_days_ago_counts_half(store: Store, project: str) -> None:
    box(store, room=1)
    add_project(store, 'thing', tickets=1)
    add_project(store, 'alpha', tickets=1)
    cost_of(store, 'alpha', 3 * DAY, 10.0)  # worth 5 now, more than the 4 thing spent just now
    cost_of(store, 'thing', 0, 4.0)
    assert handout.hand_out(store) == ['thing/TH-0']


def test_a_session_that_cost_nine_days_ago_has_faded_to_a_quarter(store: Store, project: str) -> None:
    box(store, room=1)
    add_project(store, 'thing', tickets=1)
    add_project(store, 'alpha', tickets=1)
    cost_of(store, 'alpha', 9 * DAY, 10.0)  # worth 1.25 now, less than the 4 thing spent just now
    cost_of(store, 'thing', 0, 4.0)
    assert handout.hand_out(store) == ['alpha/AL-0']


def test_work_under_way_counts_with_the_projects_usual_cost(store: Store, project: str) -> None:
    box(store, room=2)
    add_project(store, 'thing', tickets=1)
    add_project(store, 'alpha', tickets=1)
    cost_of(store, 'alpha', 0, 3.0)  # a session of alpha costs 3, which is its usual cost
    cost_of(store, 'alpha', 0, 0.0, state='working')  # and one of its sessions is under way: it counts 3 now
    assert handout.hand_out(store) == ['thing/TH-0']  # thing has used nothing, so it has the one free place


def test_when_the_plan_runs_low_reviews_of_every_project_go_before_new_builds(
    store: Store, project: str, moment: list[float]
) -> None:
    plan = [
        {
            'title': 'Current week (all models)',
            'percent': 80,
            'reset_at': moment[0] + DAY,
            'seen': int(moment[0]),
        }
    ]
    box(store, room=1, plan=plan)
    add_project(store, 'thing', tickets=1)
    add_project(store, 'alpha', tickets=0)
    shares.divide(
        store, OWNER, {'thing': 75, 'alpha': 25}
    )  # thing is furthest below its share, so it would build first
    tickets_write.add(store, OWNER, 'alpha', 'Built', key='AL-9', state='built')
    assert handout.hand_out(store) == ['alpha/AL-9']  # the review of the other project goes first


def test_a_project_held_back_by_the_one_machine_its_work_needs_says_so(
    store: Store, project: str, moment: list[float]
) -> None:
    box(store)
    floor_sessions.hello(store, 'mac', MAC)
    add_project(store, 'thing', tickets=0)
    add_project(store, 'alpha', tickets=0)
    tickets_write.add(store, OWNER, 'alpha', 'Build', key='AL-1', state='ready', needs=['xcodebuild'])
    for n in range(3):
        tickets_write.add(store, OWNER, 'thing', 'Build', key=f'TH-{n}', state='ready', needs=['xcodebuild'])
    assert handout.hand_out(store) == [
        'alpha/AL-1'
    ]  # the Mac is the one place with the program: alpha takes it
    told = {row['name']: row for row in handout.report(store)}
    assert told['Thing']['why'] == 'Its other work waits for Mac.'
    assert told['Alpha']['why'] is None


def test_a_project_with_no_work_is_told_so_once_it_gets_less_than_its_share(
    store: Store, project: str
) -> None:
    box(store, room=1)
    add_project(store, 'thing', tickets=0)
    add_project(store, 'alpha', tickets=2)
    cost_of(store, 'alpha', 0, 5.0)
    told = {row['name']: row for row in handout.report(store)}
    assert told['Thing']['why'] == 'It has no work waiting, so the others use its places.'
    assert told['Alpha']['why'] is None


def test_the_report_shows_what_each_project_was_given_and_what_it_got(store: Store, project: str) -> None:
    add_project(store, 'thing', tickets=0)
    add_project(store, 'alpha', tickets=0)
    shares.divide(store, OWNER, {'alpha': 30, 'thing': 70})
    cost_of(store, 'alpha', 0, 1.0)
    cost_of(store, 'thing', 0, 3.0)
    got = {row['id']: row for row in handout.report(store)}
    assert got['alpha']['given'] == pytest.approx(30.0)
    assert got['alpha']['got'] == pytest.approx(25.0)
    assert got['thing']['got'] == pytest.approx(75.0)
    assert got['thing']['why'] is None  # it got more than its share: nothing to say


def lead_of(store: Store, project: str, started: float, cost: float, state: str = 'ended') -> None:
    """An orchestrator of the project that began at `started`, and was last updated at NEW_YEAR."""
    store.add(
        'sessions', id=new_id(), ours=1, ticket=None, role='orchestrator', project=project, machine='box',
        state=state, started=started, updated=NEW_YEAR, cost=cost,
    )  # fmt: skip


NEW_YEAR = datetime(2027, 1, 1, tzinfo=UTC).timestamp()
BEFORE = handout.COUNTED_ONCE - DAY  # a session that began then had its cost added again at every turn
SINCE = handout.COUNTED_ONCE  # and one that began then or later did not


def test_a_cost_counted_too_often_no_longer_moves_the_use_of_its_project(store: Store, project: str) -> None:
    lead_of(store, 'thing', BEFORE, 1911.0)
    lead_of(store, 'thing', SINCE, 47.0)
    lead_of(store, 'alpha', SINCE, 18.0)
    cost_since = (47.0 + 18.0) / 2  # what an orchestrator usually costs since, over all projects
    assert handout.use(store, NEW_YEAR) == pytest.approx({'thing': 47.0 + cost_since, 'alpha': 18.0})
    store.run('UPDATE sessions SET cost = 99999 WHERE cost = 1911')
    assert handout.use(store, NEW_YEAR) == pytest.approx({'thing': 47.0 + cost_since, 'alpha': 18.0})


def test_a_cost_counted_too_often_is_not_the_usual_cost_of_its_project(store: Store, project: str) -> None:
    lead_of(store, 'thing', BEFORE, 1911.0)
    lead_of(store, 'thing', SINCE, 0.0, state='working')  # under way: it counts with the usual cost of thing
    lead_of(store, 'alpha', SINCE, 20.0)
    assert handout.use(store, NEW_YEAR) == pytest.approx({'thing': 20.0 + 20.0, 'alpha': 20.0})


def test_a_session_from_before_the_repair_that_cost_less_counts_as_it_is(store: Store, project: str) -> None:
    lead_of(
        store, 'thing', BEFORE, 5.0
    )  # it was counted too often at the worst, so it cost no more than this
    lead_of(store, 'alpha', SINCE, 20.0)
    assert handout.use(store, NEW_YEAR) == pytest.approx({'thing': 5.0, 'alpha': 20.0})


def test_a_session_from_after_the_repair_counts_as_it_is_whatever_it_cost(store: Store, project: str) -> None:
    lead_of(store, 'thing', SINCE, 500.0)
    lead_of(store, 'alpha', SINCE, 20.0)
    assert handout.use(store, NEW_YEAR) == pytest.approx({'thing': 500.0, 'alpha': 20.0})


def test_only_sessions_of_the_same_role_say_what_one_from_before_cost(store: Store, project: str) -> None:
    lead_of(store, 'thing', BEFORE, 1911.0)
    lead_of(store, 'alpha', SINCE, 20.0)
    store.add(
        'sessions', id=new_id(), ours=1, ticket=None, role='builder', project='alpha', machine='box',
        state='ended', started=SINCE, updated=NEW_YEAR, cost=2.0,
    )  # fmt: skip
    assert handout.use(store, NEW_YEAR) == pytest.approx({'thing': 20.0, 'alpha': 22.0})
