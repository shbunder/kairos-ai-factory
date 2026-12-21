"""The cost of each turn counts once on the hub: a turn is a part with its mark, and a report told again
adds nothing. A runner from before the marks sends one `cost` and is counted as it always was. The dollar
limit of a schedule reads the same count as the page."""

from collections.abc import Callable

import pytest
from conftest import Floor

from kairos import floor, tickets
from kairos.store import Store
from kairos.who import OWNER


def started(it: Floor) -> tuple[str, str]:
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
    return id, it.session(id)['machine']


def cost_of(it: Floor, id: str) -> float:
    return float(it.session(id)['cost'])


def test_a_turn_told_again_after_the_hub_restarts_adds_nothing(go: Callable[..., Floor]) -> None:
    it = go()
    id, machine = started(it)
    before = cost_of(it, id)
    part = {'mark': 'turn-one', 'amount': 0.5}
    floor.heard(it.store, machine, id, {'costs': [part]})
    assert cost_of(it, id) == pytest.approx(before + 0.5)
    restarted = Store(it.store.folder)  # a hub that starts again on the same database
    try:
        floor.heard(restarted, machine, id, {'costs': [part]})  # the runner did not hear the answer
        assert cost_of(it, id) == pytest.approx(before + 0.5)
        floor.heard(restarted, machine, id, {'costs': [{'mark': 'turn-two', 'amount': 0.2}]})
        assert cost_of(it, id) == pytest.approx(before + 0.7)
    finally:
        restarted.close()


def test_the_same_part_twice_in_one_report_is_counted_once(go: Callable[..., Floor]) -> None:
    it = go()
    id, machine = started(it)
    before = cost_of(it, id)
    part = {'mark': 'turn-one', 'amount': 0.5}
    floor.heard(it.store, machine, id, {'costs': [part, part]})
    assert cost_of(it, id) == pytest.approx(before + 0.5)
    floor.heard(it.store, machine, id, {'costs': [part]})  # and again, in a report of its own
    assert cost_of(it, id) == pytest.approx(before + 0.5)


def test_a_runner_from_before_the_marks_is_counted_as_it_always_was(go: Callable[..., Floor]) -> None:
    it = go()
    id, machine = started(it)
    before = cost_of(it, id)
    floor.heard(it.store, machine, id, {'cost': 0.5})
    floor.heard(it.store, machine, id, {'cost': 0.2})
    assert cost_of(it, id) == pytest.approx(before + 0.7)


def test_the_dollar_limit_reads_the_count_that_is_shown_once(go: Callable[..., Floor]) -> None:
    it = go()
    id, machine = started(it)
    it.store.set('sessions', {'id': id}, most={'minutes': 600, 'cost': 0.6})
    part = {'mark': 'turn-one', 'amount': 0.5}
    floor.heard(it.store, machine, id, {'costs': [part]})
    floor.heard(it.store, machine, id, {'costs': [part]})  # told twice: 0.5, not 1.0, so under 0.6
    assert floor.used_up(floor.session(it.store, id)) == ''
    floor.heard(it.store, machine, id, {'costs': [{'mark': 'turn-two', 'amount': 0.2}]})
    assert floor.used_up(floor.session(it.store, id)) == '$0.6 at API prices'
