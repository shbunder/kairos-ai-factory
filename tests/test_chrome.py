"""The shared Chromium (chrome.py): a browser that does not start says so in one sentence with what
it wrote, and the pages of the tests do not share what a page keeps (KAI-258)."""

import os
import signal
from collections.abc import Callable
from pathlib import Path

import pytest
from chrome import Chromium, Silent, needs_chromium
from test_asks_stay import Browser, browser  # noqa: F401 (browser is a fixture)


def test_a_chromium_that_writes_no_port_fails_with_what_it_wrote(tmp_path: Path) -> None:
    stand_in = tmp_path / 'chromium'  # a program that never writes its port, and says why on its stderr
    stand_in.write_text('#!/bin/sh\necho "no display here" >&2\nexec sleep 60\n')
    stand_in.chmod(0o755)
    one = Chromium(tmp_path / 'chromium-folder', program=str(stand_in), wait=1)
    try:
        with pytest.raises(pytest.fail.Exception) as failed:
            one.new_page()
    finally:
        one.close()
    said = str(failed.value)
    assert 'Chromium did not start: in 2 starts of 1 seconds each none wrote its' in said, said
    assert 'the last one wrote: no display here' in said, said
    assert '\n' not in said  # one line
    assert one.proc is None  # and it is ended, not left running


@needs_chromium
def test_two_pages_share_no_cookie_and_one_chromium_serves_both(
    browser: Callable[..., Browser],  # noqa: F811
    chromium: Chromium,
) -> None:
    first = browser(390, 844)
    first.js("document.cookie = 'mine=1'")
    second = browser(390, 844)
    assert second.js('document.cookie') == '', 'a cookie of one page reached the next test'
    assert chromium.started == 1


@needs_chromium
def test_a_chromium_that_stops_answering_is_ended_and_the_next_page_has_a_fresh_one(tmp_path: Path) -> None:
    """A Chromium that hangs does not come back by itself: kept, it failed every later page test on its worker
    (KAI-436). Ended, the test that met it fails once, and the next page is in a fresh one."""
    one = Chromium(tmp_path / 'chromium-folder', patience=2)
    try:
        _, release = one.new_page()
        release()
        hung = one.proc
        assert hung is not None
        os.kill(hung.pid, signal.SIGSTOP)  # as a browser that hangs: alive, and it answers nothing
        with pytest.raises(Silent):
            one._send('Browser.getVersion')
        assert hung.poll() is not None  # ended, not left behind stopped
        _, release = one.new_page()
        release()
        assert one.started == 2
    finally:
        one.close()


@needs_chromium
def test_a_new_page_that_finds_chromium_hung_is_made_in_a_fresh_one(tmp_path: Path) -> None:
    one = Chromium(tmp_path / 'chromium-folder', patience=2)
    try:
        one.new_page()[1]()
        assert one.proc is not None
        os.kill(one.proc.pid, signal.SIGSTOP)
        _, release = one.new_page()
        release()
        assert one.started == 2
    finally:
        one.close()
