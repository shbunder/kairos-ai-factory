"""News of a session that the hub did not get is kept as the session's standing, and told again with the next
report. A machine away for a while does not lose how its session ended, and its session goes on meanwhile."""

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
