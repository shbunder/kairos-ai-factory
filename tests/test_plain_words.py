"""What a person is shown when the factory's answer is not the hub's own words: one plain sentence, with
no page, no address, no key and no error text. The hub's own words come through word for word."""

import socket
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from kairos.runner import config, run
from kairos.runner.run import Runner

KEY = 'kairos_machine_' + 'p1ain' * 4
PAGE = '<html><body><h1>403 Forbidden</h1><p>The proxy says no.</p></body></html>'


def runner_with(address: str, tmp_path: Path, handler: Callable[[httpx.Request], httpx.Response]) -> Runner:
    told = config.Config(address, KEY, ('github.com/someone/*',), root=tmp_path / 'k')
    runner = Runner(told, {})
    runner.hub = httpx.Client(base_url=address, transport=httpx.MockTransport(handler))
    return runner


def page(status: int) -> httpx.Response:
    return httpx.Response(status, text=PAGE, headers={'content-type': 'text/html'})


def assert_one_plain_sentence(said: str) -> None:
    assert said and '\n' not in said and said.endswith('.')
    for raw in ('client error', 'http', 'mozilla', '<', 'traceback', 'errno', 'proxy says', 'p1ain', KEY):
        assert raw.lower() not in said.lower(), said


@pytest.mark.parametrize('status', [403, 409])
def test_a_session_key_refused_by_a_page_says_one_plain_sentence(
    address: str, tmp_path: Path, status: int
) -> None:
    runner = runner_with(address, tmp_path, lambda _: page(status))

    with pytest.raises(Exception) as no:
        runner._key('a-session')

    said = str(no.value)  # what the session key path raises: already one plain sentence, not the HTTP error
    assert_one_plain_sentence(said)
    assert str(status) in said  # the number stands in plain words
    assert 'proxy' in said.lower()


@pytest.mark.parametrize('status', [403, 409])
def test_the_hub_own_words_on_a_session_key_come_through_word_for_word(
    address: str, tmp_path: Path, status: int
) -> None:
    said = 'Somebody behind this session was let go, so it does not start.'
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(status, json={'said': said}))

    with pytest.raises(Exception) as no:
        runner._key('a-session')

    assert str(no.value) == said


def test_an_answer_that_is_no_json_says_one_plain_sentence(address: str, tmp_path: Path) -> None:
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(200, text=PAGE))

    with pytest.raises(Exception) as no:
        runner.post('take', {})

    said = run.plain(no.value)
    assert_one_plain_sentence(said)
    assert 'not understood' in said


def test_no_connection_says_one_plain_sentence(address: str, tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('[Errno 111] Connection refused', request=request)

    runner = runner_with(address, tmp_path, refuse)

    with pytest.raises(httpx.HTTPError) as no:
        runner.post('take', {})

    said = run.plain(no.value)
    assert_one_plain_sentence(said)
    assert 'cannot be reached' in said


def test_a_time_out_says_one_plain_sentence(address: str, tmp_path: Path) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout('timed out', request=request)

    runner = runner_with(address, tmp_path, slow)

    with pytest.raises(httpx.HTTPError) as no:
        runner.post('take', {})

    said = run.plain(no.value)
    assert_one_plain_sentence(said)
    assert 'in time' in said


@pytest.mark.parametrize('status', [500, 502])
def test_a_server_error_by_a_page_says_one_plain_sentence(address: str, tmp_path: Path, status: int) -> None:
    runner = runner_with(address, tmp_path, lambda _: page(status))

    with pytest.raises(httpx.HTTPError) as no:
        runner.post('take', {})

    assert_one_plain_sentence(run.plain(no.value))


def test_the_hub_own_words_come_through_for_any_status(address: str, tmp_path: Path) -> None:
    said = 'has the wrong type: room.'
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(422, json={'said': said}))

    with pytest.raises(httpx.HTTPError) as no:
        runner.post('report', {})

    assert run.plain(no.value) == said


def test_a_factory_not_reached_at_start_is_said_once_not_at_every_try(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tries: list[int] = []

    def page_each_time(_: httpx.Request) -> httpx.Response:
        tries.append(1)
        if len(tries) == 3:
            runner.over.set()  # the runner stops after three tries
        return page(502)

    runner = runner_with(address, tmp_path, page_each_time)
    runner.run()

    out = capsys.readouterr().out
    assert len(tries) == 3
    assert out.count('The factory failed') == 1


def test_a_hub_that_cannot_be_reached_while_taking_work_is_said_once_in_plain_words(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tries: list[int] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        tries.append(1)
        if len(tries) == 3:
            runner.over.set()  # the runner stops after three tries
        raise httpx.ConnectError('[Errno 111] Connection refused', request=request)

    runner = runner_with(address, tmp_path, refuse)
    runner.work()

    out = capsys.readouterr().out
    assert len(tries) == 3
    assert out.count('The factory cannot be reached') == 1
    assert 'keeps trying' in out
    assert 'Errno' not in out and 'Connection refused' not in out


def test_the_runner_says_once_when_the_factory_is_back(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tries: list[int] = []

    def back_on_the_third(request: httpx.Request) -> httpx.Response:
        tries.append(1)
        if len(tries) < 3:
            raise httpx.ConnectError('[Errno 111] Connection refused', request=request)
        runner.over.set()  # the factory answers, and the runner stops after that
        return httpx.Response(200, json=[])

    runner = runner_with(address, tmp_path, back_on_the_third)
    runner.work()

    out = capsys.readouterr().out
    assert len(tries) == 3
    assert out.count('The factory cannot be reached') == 1
    assert out.count('the factory answers again.') == 1


@pytest.mark.parametrize('cause', [socket.gaierror(-2, 'Name or service not known'), None])
def test_a_command_that_stops_does_not_say_this_machine_keeps_trying(cause: BaseException | None) -> None:
    problem = httpx.ConnectError('[Errno -2] Name or service not known')
    problem.__cause__ = cause
    said = run.plain(problem, retrying=False)
    assert_one_plain_sentence(said)
    assert 'keeps trying' not in said
    if cause is not None:
        assert 'given to `kairos connect`' in said
    assert run.plain(problem) != said  # a runner that keeps trying says so
