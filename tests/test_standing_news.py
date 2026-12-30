"""News of a session that the hub did not get is kept as the session's standing, and told again with the next
report. A machine away for a while does not lose how its session ended, and its session goes on meanwhile."""

import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from conftest import Floor, until

from kairos import tickets_write
from kairos.floor import sessions as floor_sessions
from kairos.runner import run as run_module
from kairos.who import OWNER


def test_an_end_the_hub_missed_is_told_again_with_the_next_report(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1', words='please take long')['id']
    it.reaches(id, 'working')
    until(lambda: id in it.runner.running)
    real_post = it.runner.post
    away = [True]  # the hub cannot be reached for the news about this session

    def post(path: str, body: object, **more: object) -> object:
        if away[0] and path.startswith('sessions/'):
            raise httpx.ConnectError('the factory is away')
        return real_post(path, body, **more)

    monkeypatch.setattr(it.runner, 'post', post)
    monkeypatch.setattr(run_module, 'TELLS', (0, 0))
    assert it.runner.tell(id, {'state': 'ended', 'away': False}) == ''
    assert id in it.runner._standing  # kept, not dropped
    assert it.session(id)['state'] == 'working'
    assert it.runner.running[id].alive  # its work goes on while the hub is away

    away[0] = False  # the machine is back: the next report tells it again
    it.runner.report()
    assert id not in it.runner._standing
    assert it.session(id)['state'] == 'ended'


def test_lines_the_hub_missed_come_before_the_next_ones(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1', words='please take long')['id']
    it.reaches(id, 'working')
    until(lambda: id in it.runner.running)
    real_post = it.runner.post
    away = [True]

    def post(path: str, body: object, **more: object) -> object:
        if away[0] and path.startswith('sessions/'):
            raise httpx.ConnectError('the factory is away')
        return real_post(path, body, **more)

    monkeypatch.setattr(it.runner, 'post', post)
    monkeypatch.setattr(run_module, 'TELLS', (0, 0))
    it.runner.tell(id, {'lines': [{'kind': 'trouble', 'text': 'first line of the away time'}]})
    away[0] = False
    it.runner.tell(id, {'lines': [{'kind': 'trouble', 'text': 'second line after it'}]})
    said = [t for t in it.lines(id) if t in ('first line of the away time', 'second line after it')]
    assert said == ['first line of the away time', 'second line after it']


def settled_cost(it: Floor, id: str) -> float:
    """What the session costs once nothing more arrives for a moment: the start of the stand-in adds once."""
    seen, since = until(lambda: it.session(id)['cost'], wait=60), time.monotonic()
    while time.monotonic() - since < 1.5:
        time.sleep(0.1)
        if (cost := it.session(id)['cost']) != seen:
            seen, since = cost, time.monotonic()
    return seen


@pytest.mark.parametrize('name', ['took', 'given', 'lost', 'settled'])
def test_each_list_of_ids_the_hub_did_not_get_is_joined_not_replaced(name: str) -> None:
    """What was taken, given, lost or settled while the hub was away is all of it: joined once, in order."""
    older, newer = {name: ['job-1', 'job-2']}, {name: ['job-2', 'job-3']}
    assert run_module._merged(older, newer)[name] == ['job-1', 'job-2', 'job-3']


def test_a_standing_the_hub_did_not_get_is_the_newer_one() -> None:
    older = {'state': 'working', 'waiting': 'old', 'folder': '/one', 'away': True}
    newer = {'state': 'idle', 'folder': '/two', 'away': False}
    assert run_module._merged(older, newer) == {
        'state': 'idle', 'waiting': 'old', 'folder': '/two', 'away': False,
    }  # fmt: skip


def hub_faults(it: Floor, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the hub does with the reports of sessions: `lost` takes that many reports and loses their answers,
    so the runner cannot know they were taken; `away` refuses all the others, nothing taken."""
    faults: dict[str, Any] = {'away': False, 'lost': 0}
    real_post = it.runner.post

    def post(path: str, body: object, **more: object) -> object:
        if not path.startswith('sessions/'):
            return real_post(path, body, **more)
        if faults['lost']:
            faults['lost'] -= 1
            real_post(path, body, **more)  # the hub takes it, and its answer is lost
            raise httpx.ReadError('the answer was lost')
        if faults['away']:
            raise httpx.ConnectError('the factory is away')
        return real_post(path, body, **more)

    monkeypatch.setattr(it.runner, 'post', post)
    monkeypatch.setattr(run_module, 'TELLS', (0, 0))
    return faults


def test_a_turn_the_hub_took_and_whose_answer_was_lost_is_counted_once(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taken, the answer lost, and told again within the same tell: the turn counts once. The next turn adds
    its own: 0.5 and 0.2 give 0.7."""
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    before = settled_cost(it, id)
    faults = hub_faults(it, monkeypatch)
    faults['lost'] = 1  # the first answer is lost; the second attempt in this tell sends the same report
    it.runner.tell(id, {'costs': [{'mark': 'turn-one', 'amount': 0.5}]})
    assert it.session(id)['cost'] == pytest.approx(before + 0.5)
    assert id not in it.runner._standing
    it.runner.tell(id, {'costs': [{'mark': 'turn-two', 'amount': 0.2}]})
    assert it.session(id)['cost'] == pytest.approx(before + 0.7)


def test_a_turn_taken_and_kept_is_counted_once_when_told_again(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hub takes a turn and the answer is lost, then the hub is away for the next one: both are kept as
    parts. Told again, the turn the hub had already counted adds nothing, and the next one adds once."""
    it = go()
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor_sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    before = settled_cost(it, id)
    faults = hub_faults(it, monkeypatch)
    faults['lost'] = 1
    faults['away'] = True  # the retry of the first turn finds the hub away: it is kept
    it.runner.tell(id, {'costs': [{'mark': 'turn-one', 'amount': 0.5}]})
    it.runner.tell(id, {'costs': [{'mark': 'turn-two', 'amount': 0.2}]})  # the hub is away: kept too
    assert [part['mark'] for part in it.runner._standing[id]['costs']] == ['turn-one', 'turn-two']
    faults['away'] = False
    it.runner.report()
    assert id not in it.runner._standing
    assert it.session(id)['cost'] == pytest.approx(before + 0.7)


def test_the_parts_of_kept_cost_are_joined_by_their_marks() -> None:
    older = {'costs': [{'mark': 'a', 'amount': 0.5}]}
    newer = {'costs': [{'mark': 'a', 'amount': 0.5}, {'mark': 'b', 'amount': 0.2}]}
    assert run_module._merged(older, newer)['costs'] == [
        {'mark': 'a', 'amount': 0.5},
        {'mark': 'b', 'amount': 0.2},
    ]
