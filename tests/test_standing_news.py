"""News of a session that the hub did not get is kept as the session's standing, and told again with the next
report. A machine away for a while does not lose how its session ended, and its session goes on meanwhile."""

import time
from collections.abc import Callable

import httpx
import pytest
from conftest import Floor, until

from kairos import floor, tickets
from kairos.runner import run as run_module
from kairos.who import OWNER


def test_an_end_the_hub_missed_is_told_again_with_the_next_report(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    it = go()
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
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
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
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
    seen, since = it.session(id)['cost'], time.monotonic()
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


def test_the_cost_of_each_turn_the_hub_did_not_get_is_added(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cost is sent per turn. Two turns while the hub is away are both counted: the dollar limit sees them."""
    it = go()
    tickets.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = floor.start(it.store, OWNER, 'thing', 'T-1')['id']
    before = settled_cost(it, id)
    real_post = it.runner.post
    away = [True]

    def post(path: str, body: object, **more: object) -> object:
        if away[0] and path.startswith('sessions/'):
            raise httpx.ConnectError('the factory is away')
        return real_post(path, body, **more)

    monkeypatch.setattr(it.runner, 'post', post)
    monkeypatch.setattr(run_module, 'TELLS', (0, 0))
    it.runner.tell(id, {'cost': 0.5})
    it.runner.tell(id, {'cost': 0.2})  # the second turn, while the hub is still away
    assert it.runner._standing[id]['cost'] == pytest.approx(0.7)
    away[0] = False
    it.runner.report()
    assert it.session(id)['cost'] == pytest.approx(before + 0.7)
