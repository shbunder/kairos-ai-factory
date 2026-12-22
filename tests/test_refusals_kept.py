"""A refusal that is not the hub's own words is no answer: a 401 or 403 of a proxy or a sign-in in front of
the hub, a 5xx, a page. The news of a session is kept and told again until the hub itself refuses it, and a
question waits through a hub that restarts. A machine key the hub refuses ends the runner, with its sentence.

Each rule below has a test that fails without it."""

import json
import os
import threading
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from kairos.errors import Refused
from kairos.runner import approve, config, run
from kairos.runner.run import UNKNOWN, Runner

KEY = 'kairos_machine_' + 'p1ain' * 4
PAGE = '<html><body><h1>403 Forbidden</h1><p>The proxy says no.</p></body></html>'
HUB_SAYS_NO = {'said': 'That key is not known here, or not any more.'}


class Quick(threading.Event):
    """An event whose waits are short, so that a loop goes round at once in a test."""

    def wait(self, timeout: float | None = None) -> bool:
        return super().wait(None if timeout is None else min(timeout, 0.01))


def runner_with(address: str, tmp_path: Path, handler: Callable[[httpx.Request], httpx.Response]) -> Runner:
    told = config.Config(address, KEY, ('github.com/someone/*',), root=tmp_path / 'k')
    runner = Runner(told, {})
    runner.hub = httpx.Client(
        base_url=address, headers={'Authorization': f'Bearer {KEY}'}, transport=httpx.MockTransport(handler)
    )
    runner.over = Quick()
    return runner


def page(status: int) -> httpx.Response:
    return httpx.Response(status, text=PAGE, headers={'content-type': 'text/html'})


def test_a_403_of_a_sign_in_on_a_take_is_tried_again_and_the_runner_goes_on(
    address: str, tmp_path: Path
) -> None:
    runner = runner_with(address, tmp_path, lambda _: page(403))

    with pytest.raises(run.Unheard):  # a sign-in stands in front of the hub, not the hub's refusal
        runner.post('take', {})

    assert not runner.over.is_set()  # the runner goes on: the next try may go through


def test_a_403_of_a_proxy_on_news_is_told_again_and_arrives_once(address: str, tmp_path: Path) -> None:
    told: list[dict] = []
    answers = [page(403)]  # the proxy answers 403 once, then lets the hub through

    def proxy_once(request: httpx.Request) -> httpx.Response:
        if answers:
            return answers.pop()
        told.append(json.loads(request.content))
        return httpx.Response(200, json={'state': 'working'})

    runner = runner_with(address, tmp_path, proxy_once)

    assert runner.tell('s1', {'lines': [{'kind': 'trouble', 'text': 'one line'}]}) == 'working'
    assert len(told) == 1 and told[0]['lines'] == [{'kind': 'trouble', 'text': 'one line'}]
    assert not runner._standing and not runner.over.is_set()


def test_news_of_each_session_is_kept_or_sent_on_its_own(address: str, tmp_path: Path) -> None:
    """A 403 of a proxy for the first session does not cost the news of the others, nor its own."""
    told: dict[str, list[str]] = {}
    first = [True]

    def proxy(request: httpx.Request) -> httpx.Response:
        session = request.url.path.rsplit('/', 1)[-1]
        if session == 's1' and first[0]:
            first[0] = False
            return page(403)
        told.setdefault(session, []).append('told')
        return httpx.Response(200, json={'state': 'working'})

    runner = runner_with(address, tmp_path, proxy)
    runner._keep_standing('s1', {'state': 'ended', 'away': False})
    runner._keep_standing('s2', {'state': 'failed', 'waiting': 'it died'})
    runner._tell_standing()

    assert told == {'s2': ['told']}  # the other session's news arrived, once
    assert set(runner._standing) == {'s1'}  # kept for the next round, not lost

    runner._tell_standing()
    assert told == {'s2': ['told'], 's1': ['told']}  # arrives once, in the next round
    assert not runner._standing


def test_a_machine_key_the_hub_does_not_know_ends_the_runner_with_its_sentence(
    address: str, tmp_path: Path
) -> None:
    calls: list[int] = []

    def no_key(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) > 50:  # without the rule the runner goes on: the test fails here, not hangs
            runner.over.set()
        if request.url.path.endswith('/hello'):
            return httpx.Response(200, json={'name': 'box'})
        if request.url.path.endswith('/report'):
            return httpx.Response(200, json={'repos': []})
        return httpx.Response(401, json=HUB_SAYS_NO)

    runner = runner_with(address, tmp_path, no_key)
    with pytest.raises(Refused, match="does not know this machine's key"):
        runner.run()

    assert runner.over.is_set() and len(calls) <= 50


def test_a_machine_key_refused_in_news_ends_the_runner_too(address: str, tmp_path: Path) -> None:
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(401, json=HUB_SAYS_NO))

    assert runner.tell('s1', {'state': 'ended'}) == ''
    assert runner.over.is_set()
    assert runner._refused is not None and runner._refused.said == UNKNOWN


def test_the_hub_own_refusal_of_news_is_said_once_and_not_kept(address: str, tmp_path: Path) -> None:
    tries: list[int] = []

    def refuses(_: httpx.Request) -> httpx.Response:
        tries.append(1)
        return httpx.Response(409, json={'said': 'That session has ended already.'})

    runner = runner_with(address, tmp_path, refuses)
    runner.tell('s1', {'state': 'idle'})

    assert len(tries) == 1 and not runner._standing and not runner.over.is_set()


@pytest.mark.parametrize('status', [502, 503])
def test_a_question_waits_through_a_hub_that_is_away(
    address: str, tmp_path: Path, status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approve, 'PAUSE', 0)
    asks: list[int] = []

    def away_then_answer(_: httpx.Request) -> httpx.Response:
        asks.append(1)
        if len(asks) <= 3:
            return httpx.Response(status, text=PAGE, headers={'content-type': 'text/html'})
        return httpx.Response(200, json={'answer': 'Allow', 'settled': False})

    hub = httpx.Client(base_url='http://hub.invalid', transport=httpx.MockTransport(away_then_answer))
    assert approve._heard(hub, '1', agent=os.getppid()) == {'answer': 'Allow', 'settled': False}
    assert len(asks) == 4


def test_the_hub_refusing_the_question_ends_the_wait_with_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approve, 'PAUSE', 0)

    def not_yours(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={'said': 'That is not your question.'})

    hub = httpx.Client(base_url='http://hub.invalid', transport=httpx.MockTransport(not_yours))
    with pytest.raises(httpx.HTTPStatusError):
        approve._heard(hub, '1', agent=os.getppid())
