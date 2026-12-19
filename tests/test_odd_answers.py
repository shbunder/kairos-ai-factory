"""What the runner's loops do with an answer of the factory that is no JSON, or of another shape; a name that
is not found, a certificate that is not trusted, a redirect; and what goes to the log for a fault in this
code. The loops are driven themselves, not only one request."""

import socket
import ssl
import threading
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from kairos.errors import Refused
from kairos.runner import config, run
from kairos.runner.run import NOT_UNDERSTOOD, Runner, plain

PAGE = '<html><body><h1>403 Forbidden</h1><p>The proxy says no.</p></body></html>'
SESSION = 'kairos_agent_' + 'sec3ret' * 4
PIECE = 'p1ain' * 4  # the part of the machine key after its prefix
MACHINE = 'kairos_machine_' + PIECE


class Quick(threading.Event):
    """An event whose waits are short, so that a loop goes round at once in a test. A wait with no time given
    still waits for the event."""

    def wait(self, timeout: float | None = None) -> bool:
        return super().wait(None if timeout is None else min(timeout, 0.01))


def runner_with(address: str, tmp_path: Path, handler) -> Runner:  # type: ignore[no-untyped-def]
    told = config.Config(address, MACHINE, ('github.com/someone/*',), root=tmp_path / 'k')
    runner = Runner(told, {})
    runner.hub = httpx.Client(base_url=address, transport=httpx.MockTransport(handler))
    runner.over = Quick()
    return runner


def page(status: int) -> httpx.Response:
    return httpx.Response(status, text=PAGE, headers={'content-type': 'text/html'})


def test_a_take_that_is_no_json_is_said_once_and_tried_again(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    answers: list[int] = []

    def take(request: httpx.Request) -> httpx.Response:
        answers.append(1)
        if len(answers) < 3:
            return page(200)
        runner.over.set()  # the factory answers properly, and the runner stops after that
        return httpx.Response(200, json=[])

    runner = runner_with(address, tmp_path, take)
    runner.work()

    out = capsys.readouterr().out
    assert len(answers) == 3
    assert out.count(NOT_UNDERSTOOD) == 1
    assert out.count('the factory answers again.') == 1


@pytest.mark.parametrize(
    'body',
    [{'jobs': []}, {'id': 'a-job'}, ['not a job'], [{'id': 'a-job'}], 'a string', None],
)
def test_a_take_of_another_shape_is_tried_again(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str], body: object
) -> None:
    answers: list[int] = []

    def take(request: httpx.Request) -> httpx.Response:
        answers.append(1)
        if len(answers) < 2:
            return httpx.Response(200, json=body)
        runner.over.set()
        return httpx.Response(200, json=[])

    runner = runner_with(address, tmp_path, take)
    runner.work()

    assert len(answers) == 2
    assert capsys.readouterr().out.count(NOT_UNDERSTOOD) == 1


def test_a_hello_that_is_no_json_is_tried_again_and_the_runner_goes_on(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hellos: list[int] = []

    def hub(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith('/hello'):
            hellos.append(1)
            if len(hellos) < 3:
                return page(200)
            return httpx.Response(200, json={'name': 'box'})
        if path.endswith('/take'):
            runner.over.set()  # the loops run after the hello: the first take stops the runner
            return httpx.Response(200, json=[])
        if path.endswith('/report'):
            return httpx.Response(200, json={'repos': [], 'stay': []})
        return httpx.Response(200, json={})

    runner = runner_with(address, tmp_path, hub)
    runner.run()

    out = capsys.readouterr().out
    assert len(hellos) == 3
    assert out.count(NOT_UNDERSTOOD) == 1
    assert 'is at work for' in out


def test_a_report_that_is_no_json_is_said_once_and_tried_again(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reports: list[int] = []

    def report(request: httpx.Request) -> httpx.Response:
        reports.append(1)
        if len(reports) < 3:
            return page(200)
        runner.over.set()
        return httpx.Response(200, json={'repos': [], 'stay': []})

    runner = runner_with(address, tmp_path, report)
    runner.watch()

    out = capsys.readouterr()
    assert len(reports) == 3
    assert out.out.count('the factory answers again.') == 1
    assert out.err == ''  # an answer of the factory is no fault of this code: no traceback


def test_a_job_report_that_is_no_json_is_said_and_the_job_is_kept_for_the_next_try(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def jobs(request: httpx.Request) -> httpx.Response:
        return page(200)

    runner = runner_with(address, tmp_path, jobs)
    runner._jobs['a-job'] = {'error': '', 'away': False}
    runner._finished('a-job')

    assert capsys.readouterr().out.count(NOT_UNDERSTOOD) == 1


def test_a_redirect_says_so_in_one_sentence_without_the_address(address: str, tmp_path: Path) -> None:
    def redirect(_: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={'location': 'https://elsewhere.example/login'})

    runner = runner_with(address, tmp_path, redirect)

    with pytest.raises(Exception) as no:
        runner.post('take', {})

    said = plain(no.value)
    assert 'redirect (302)' in said and '\n' not in said
    assert 'elsewhere' not in said and 'login' not in said


def test_a_name_that_is_not_found_says_to_check_the_address(address: str, tmp_path: Path) -> None:
    def no_name(request: httpx.Request) -> httpx.Response:
        try:
            raise socket.gaierror(-2, 'Name or service not known')
        except OSError as cause:
            raise httpx.ConnectError('[Errno -2] Name or service not known', request=request) from cause

    runner = runner_with(address, tmp_path, no_name)

    with pytest.raises(httpx.HTTPError) as no:
        runner.post('take', {})

    said = plain(no.value)
    assert 'address was not found' in said and 'check the address' in said
    assert 'Name or service' not in said and 'Errno' not in said


def test_a_certificate_that_is_not_trusted_says_to_check_the_certificate(
    address: str, tmp_path: Path
) -> None:
    def untrusted(request: httpx.Request) -> httpx.Response:
        cause = ssl.SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed')
        raise httpx.ConnectError('[SSL: CERTIFICATE_VERIFY_FAILED]', request=request) from cause

    runner = runner_with(address, tmp_path, untrusted)

    with pytest.raises(httpx.HTTPError) as no:
        runner.post('take', {})

    said = plain(no.value)
    assert 'does not trust' in said and 'check the certificate' in said
    assert 'verify failed' not in said and 'CERTIFICATE' not in said


def test_a_fault_in_this_code_goes_to_the_log_with_its_traceback_and_no_key(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def hub(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith('/key'):
            return httpx.Response(200, json={'key': SESSION, 'told': {}})
        return httpx.Response(200, json={})

    runner = runner_with(address, tmp_path, hub)
    runner._key('a-session')  # the session's key is one this runner holds, so it must not reach the log

    def broken(job: dict) -> None:
        raise RuntimeError(f'the keys were {SESSION} and {MACHINE}')

    runner._kinds['say'] = broken
    runner.do({'id': 'a-job', 'kind': 'say', 'session': 'a-session', 'text': 'hi'})

    captured = capsys.readouterr()
    assert 'Traceback' in captured.err and 'RuntimeError' in captured.err
    assert 'broken' in captured.err  # the lines of code are there
    for secret in (MACHINE, SESSION, PIECE, 'sec3ret'):
        assert secret not in captured.err and secret not in captured.out
    # the ticket keeps the kind of the error, and no key
    assert runner._jobs['a-job']['error'] == 'This machine failed (RuntimeError).'


def test_an_error_of_the_factory_gets_no_traceback(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(200, json={}))

    def refused(job: dict) -> None:
        raise Refused('The session is not here any more.')

    runner._kinds['say'] = refused
    runner.do({'id': 'a-job', 'kind': 'say', 'session': 'a-session', 'text': 'hi'})

    assert 'Traceback' not in capsys.readouterr().err


def test_a_fault_while_watching_goes_to_the_log_with_no_key(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(200, json={}))
    rounds: list[int] = []

    def report() -> None:
        rounds.append(1)
        if len(rounds) == 1:
            raise RuntimeError(f'the machine key is {MACHINE}')
        runner.over.set()

    runner.report = report  # type: ignore[method-assign]
    runner.watch()

    captured = capsys.readouterr()
    assert 'RuntimeError' in captured.err and 'Traceback' in captured.err
    assert MACHINE not in captured.err and PIECE not in captured.err
    assert 'This machine failed (RuntimeError).' in captured.out


class Busy(set):  # type: ignore[type-arg]
    """The keys of a runner, while another job adds one to them: the other job asks for its key when the set
    is read, as another thread may. The read goes on with the set as it was when it began."""

    def __init__(self, items: set[str], other: Callable[[], None]) -> None:
        super().__init__(items)
        self.other = other

    def __iter__(self):  # type: ignore[no-untyped-def]
        read = super().__iter__()
        other, self.other = self.other, None
        if other:
            other()
        return read


def test_a_key_added_while_a_fault_is_cleaned_neither_leaks_nor_stops_the_job(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = 'kairos_agent_' + 'other5' * 4

    def hub(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith('/a-session/key'):
            return httpx.Response(200, json={'key': SESSION, 'told': {}})
        if request.url.path.endswith('/b-session/key'):
            return httpx.Response(200, json={'key': other, 'told': {}})
        return httpx.Response(200, json={})

    runner = runner_with(address, tmp_path, hub)
    runner._key('a-session')
    asking = threading.Thread(target=runner._key, args=('b-session',))  # another job, opening its session

    def start_and_wait() -> None:
        asking.start()
        asking.join(0.5)  # it can only add its key once the cleaning is done

    runner._keys = Busy(runner._keys, start_and_wait)

    def broken(job: dict) -> None:
        raise RuntimeError(f'the keys were {SESSION} and {MACHINE}')

    runner._kinds['say'] = broken
    runner.do({'id': 'a-job', 'kind': 'say', 'session': 'a-session', 'text': 'hi'})
    asking.join()

    captured = capsys.readouterr()
    assert 'Traceback' in captured.err and 'broken' in captured.err
    for secret in (MACHINE, SESSION, PIECE, 'sec3ret'):
        assert secret not in captured.err and secret not in captured.out
    assert runner._jobs['a-job']['error'] == 'This machine failed (RuntimeError).'  # the job is reported
    assert other in runner._keys  # and the other job got its key all the same


def test_a_traceback_that_cannot_be_cleaned_shows_only_the_kind_of_the_error(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(200, json={}))

    def cannot(problem: BaseException, *rest: object, **more: object) -> list[str]:
        raise ValueError('the traceback cannot be made')

    def broken(job: dict) -> None:
        # the error's own text holds a key, and so does the error it was raised from
        raise RuntimeError('the machine key is here') from RuntimeError(f'and the key {MACHINE}')

    monkeypatch.setattr(run.traceback, 'format_exception', cannot)
    runner._kinds['say'] = broken
    runner.do({'id': 'a-job', 'kind': 'say', 'session': 'a-session', 'text': 'hi'})

    captured = capsys.readouterr()
    assert 'RuntimeError' in captured.err
    assert MACHINE not in captured.err and PIECE not in captured.err and MACHINE not in captured.out
    assert 'Traceback' not in captured.err
    assert runner._jobs['a-job']['error'] == 'This machine failed (RuntimeError).'


def test_a_fault_that_keeps_coming_while_watching_is_written_once(
    address: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = runner_with(address, tmp_path, lambda _: httpx.Response(200, json={}))
    rounds: list[int] = []

    def report() -> None:
        rounds.append(1)
        if len(rounds) == 3:
            runner.over.set()  # the fault keeps coming for three rounds
        raise RuntimeError(f'the machine key is {MACHINE}')

    runner.report = report  # type: ignore[method-assign]
    runner.watch()

    captured = capsys.readouterr()
    assert len(rounds) == 3
    assert captured.err.count('Traceback') == 1  # the traceback once, when it begins
    assert captured.out.count('could not report') == 1
    assert MACHINE not in captured.err and PIECE not in captured.err
