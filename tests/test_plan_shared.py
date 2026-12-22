"""The Claude plan shows once for each account. The machines that give the same mark of one account are named
together and show one reading: the newest of those that are on. A machine that gives no mark stands by itself.
The mark is the owner's: nobody else is told it. The reserve holds each machine as it did before."""

import pytest
from conftest import Hub

from kairos import projects, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import machines as floor_machines
from kairos.floor import rules, scene, sessions
from kairos.store import Store, now
from kairos.who import GUEST, KAIROS, MEMBER, OWNER, Who

DAY = 86400.0
MARK = 'a' * 64  # what a runner gives: a hex hash of its account, as the runner makes it
OTHER = 'b' * 64
BOX = {'agents': ['claude-code'], 'room': 9}


def plan(percent: float, read: int) -> list[dict]:
    """The week of the plan as a runner reports it, read at `read`."""
    return [{'title': 'Current week (all models)', 'percent': percent, 'reset_at': None, 'seen': read}]


def hello_box(
    store: Store,
    id: str,
    *,
    mark: str = '',
    percent: float | None = 50,
    read: int = 1000,
    on: bool = True,
) -> None:
    told = {**BOX, 'name': id.title()}
    if mark:
        told['account'] = mark
    if percent is not None:
        told['plan'] = plan(percent, read)
    sessions.hello(store, id, told)
    if not on:
        store.run('UPDATE machines SET seen = 0 WHERE id = ?', id)


def shown(store: Store, who: Who = OWNER) -> list[dict]:
    return floor_machines.plans_of(floor_machines.machines_for(store, who))


def named(one: dict) -> list[str]:
    return [m['name'] for m in one['machines']]


def test_two_machines_on_one_account_show_one_plan_that_names_both(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=40)
    hello_box(store, 'server', mark=MARK, percent=40)
    (one,) = shown(store)
    assert named(one) == ['Laptop', 'Server']
    assert one['plan'][0]['percent'] == 40


def test_two_accounts_show_two_plans_even_when_their_percentages_are_equal(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=40)
    hello_box(store, 'server', mark=OTHER, percent=40)
    first, second = shown(store)
    assert named(first) == ['Laptop'] and named(second) == ['Server']


def test_a_machine_without_a_mark_stands_by_itself(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=40)
    hello_box(store, 'old', percent=40)  # an older runner, a signed-out one, or an API key: no mark
    first, second = shown(store)
    assert named(first) == ['Laptop'] and named(second) == ['Old']


def test_machines_without_a_mark_are_never_put_together(store: Store) -> None:
    hello_box(store, 'old', percent=40)
    hello_box(store, 'api', percent=40)
    assert sorted(named(one) for one in shown(store)) == [['Api'], ['Old']]


def test_a_machine_that_reads_no_plan_shows_no_plan(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=None)
    assert shown(store) == []


def test_the_newest_reading_of_a_machine_that_is_on_is_the_one_shown(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=80, read=100)  # the higher one, but read earlier
    hello_box(store, 'server', mark=MARK, percent=30, read=300)  # the newest reading
    (one,) = shown(store)
    assert one['plan'][0]['percent'] == 30


def test_an_off_machine_does_not_bring_old_numbers_forward(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=30, read=100)
    hello_box(store, 'server', mark=MARK, percent=80, read=900, on=False)  # newer, but off
    (one,) = shown(store)
    assert one['plan'][0]['percent'] == 30 and one['from'] is None


def test_when_all_are_off_the_numbers_are_the_newest_and_say_from_when(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=30, read=100, on=False)
    hello_box(store, 'server', mark=MARK, percent=60, read=500, on=False)
    (one,) = shown(store)
    assert one['plan'][0]['percent'] == 60
    assert one['from'] == 500


def test_a_machine_that_gives_no_reading_time_is_read_at_its_report(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=30, read=100)
    told = {
        **BOX,
        'name': 'Server',
        'account': MARK,
        'plan': [{'title': 'x', 'percent': 60, 'reset_at': None}],
    }
    sessions.hello(store, 'server', told)  # an older runner: its lines say no time
    (one,) = shown(store)
    assert one['plan'][0]['percent'] == 60  # its report is newer than the reading of the laptop


def test_the_owner_is_told_the_mark_and_nobody_else_is(store: Store, project: str) -> None:
    hello_box(store, 'laptop', mark=MARK)
    assert floor_machines.machines_for(store, OWNER)[0]['report']['account'] == MARK
    member = Who('person', 'bob', id='bob', roles={'thing': MEMBER})
    guest = Who('person', 'eve', id='eve', roles={'thing': GUEST})
    viewer = Who('agent', 'builder', session='s1', id='s1', roles={'thing': MEMBER})
    for who in (member, guest, viewer):
        for one in floor_machines.machines_for(store, who):
            assert 'account' not in one['report'], who


def test_a_member_still_sees_which_machines_share_a_plan(store: Store, project: str) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=40)
    hello_box(store, 'server', mark=MARK, percent=40)
    member = Who('person', 'bob', id='bob', roles={'thing': MEMBER})
    (one,) = floor_machines.plans_of(floor_machines.machines_for(store, member))
    assert named(one) == ['Laptop', 'Server']
    assert 'account' not in str(one)


def test_a_reading_time_of_the_wrong_type_refuses_the_report(store: Store) -> None:
    told = {**BOX, 'name': 'Laptop', 'plan': [{'percent': 40, 'reset_at': None, 'seen': 'soon'}]}
    with pytest.raises(Refused, match='wrong type: plan'):
        sessions.hello(store, 'laptop', told)
    assert floor_machines.machines(store) == []


def test_the_mark_is_kept_when_it_fits_and_refuses_a_report_that_does_not(store: Store) -> None:
    hello_box(store, 'laptop', mark=MARK)
    assert floor_machines.machines(store)[0]['report']['account'] == MARK
    with pytest.raises(Refused, match='is too large: account'):
        sessions.hello(store, 'laptop', {**BOX, 'account': 'x' * (floor_machines.ACCOUNT + 1)})
    with pytest.raises(Refused, match='has the wrong type: account'):
        sessions.hello(store, 'laptop', {**BOX, 'account': ['a']})
    assert floor_machines.machines(store)[0]['report']['account'] == MARK  # the refused report kept nothing


@pytest.fixture
def reserved(store: Store, project: str) -> str:
    projects.update(store, OWNER, project, settings={'reserve': 20})
    tickets_write.add(store, OWNER, project, 'Work', key='T-1', state='ready')
    return project


def kairos_rule(store: Store) -> str | None:
    said = rules.why_not(
        scene.Scene(store, 'thing'), scene.Wish(tickets.get(store, 'thing', 'T-1'), KAIROS, 'builder')
    )
    return None if said is None or said.starts else said.rule


def test_the_reserve_holds_each_machine_on_one_account_as_before(store: Store, reserved: str) -> None:
    """Two machines on one plan: the reserve is kept on each machine's own reading, so the one at 95% holds
    work back, and the other one's numbers do not stand for it."""
    seen = int(now())
    resets = seen + int(3 * DAY)

    def week(used: int) -> dict:
        return {'window': 'week', 'label': 'the weekly window', 'length': 7 * DAY, 'used': used,
                'resets': resets, 'seen': seen}  # fmt: skip

    sessions.hello(store, 'laptop', {**BOX, 'name': 'Laptop', 'account': MARK, 'plan': plan(10, seen),
                                  'windows': [week(10)]})  # fmt: skip
    sessions.hello(store, 'server', {**BOX, 'name': 'Server', 'account': MARK, 'plan': plan(95, seen),
                                  'windows': [week(95)]})  # fmt: skip
    assert kairos_rule(store) == 'reserve'
    (one,) = shown(store)
    assert named(one) == ['Laptop', 'Server']  # showing once changes no hold


def test_the_overview_carries_the_plans_for_the_owner(hub: Hub, store: Store, project: str) -> None:
    hello_box(store, 'laptop', mark=MARK, percent=40)
    hello_box(store, 'server', mark=MARK, percent=40)
    hello_box(store, 'old', percent=20)
    shown_now = hub.web.get('/api/overview').json()['plans']
    assert [[m['name'] for m in one['machines']] for one in shown_now] == [
        ['Laptop', 'Server'],
        ['Old'],
    ]
