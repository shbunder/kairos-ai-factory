"""A page test waits for what it needs as long as a busy machine takes, and no longer: a page that never gets
ready fails the test, which says what it waited for (KAI-394)."""

import json
import re
import socket
from collections.abc import Iterator
from pathlib import Path

import chrome
import pytest
from chrome import Chromium, answer, needs_chromium
from page_probe import Probe

pytestmark = needs_chromium


@pytest.fixture
def probe(tmp_path: Path, chromium: Chromium) -> Iterator[Probe]:
    one = Probe(tmp_path / 'page', 390, 844, 'light', chromium)
    yield one
    one.close()


@pytest.fixture
def silent() -> Iterator[str]:
    """The address of a server that takes every request and never answers one."""
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen(16)
        yield f'http://127.0.0.1:{server.getsockname()[1]}/never'


def test_a_page_whose_request_never_comes_back_fails_with_that_request(probe: Probe, silent: str) -> None:
    probe.js(f'fetch({json.dumps(silent)}).catch(() => {{}}); true')
    left = probe.js('settled(0, 1)')
    assert left == [silent]
    said = f'the page still waited for {silent} after 1 seconds'
    with pytest.raises(AssertionError, match=re.escape(said)):
        chrome.settled(left, 1)


def test_a_page_settles_once_its_requests_are_in(probe: Probe) -> None:
    probe.js("window.fixtures = { thing: { ok: true } }; fetch('/api/thing'); true")
    assert probe.js('settled(0, 1)') == []
    probe.settle(0)


def test_what_never_becomes_true_fails_and_says_what_it_was(probe: Probe) -> None:
    with pytest.raises(AssertionError, match=re.escape("never true: document.querySelector('.never')")):
        probe.wait("document.querySelector('.never')", seconds=0.5)


def test_a_chromium_that_gives_no_answer_fails_and_says_to_what(probe: Probe) -> None:
    probe.n += 1
    still = {'expression': 'new Promise(() => {})', 'awaitPromise': True}
    probe.ws.send(json.dumps({'id': probe.n, 'method': 'Runtime.evaluate', 'params': still}))
    said = 'Chromium gave no answer to Runtime.evaluate in 1 seconds'
    with pytest.raises(AssertionError, match=re.escape(said)):
        answer(probe.ws, probe.n, 'Runtime.evaluate', seconds=1)


def test_no_connection_to_chromium_is_closed_for_a_late_pong(probe: Probe, chromium: Chromium) -> None:
    """A starved Chromium pongs late while it is well; the test's own limits judge it, not a keepalive."""
    assert chromium.control is not None
    assert (probe.ws.ping_interval, chromium.control.ping_interval) == (None, None)
