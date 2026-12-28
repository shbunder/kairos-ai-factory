"""The Chromium that the page tests share: one per test process, started by the first page test that needs it.

Each page test takes a browser context of its own in it, and closes that context when it ends,
so no page's cookies, storage or cache reach the next test. A Chromium that does not write its
DevToolsActivePort in time fails the test, in one sentence with what it wrote to its stderr (KAI-258).
"""

import glob
import http.server
import json
import os
import runpy
import shutil
import subprocess
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from websockets.sync.client import ClientConnection, connect


def _runs(path: str) -> bool:
    try:
        return subprocess.run([path, '--version'], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _chromium() -> str | None:
    # Kairos's own, which `make browser` puts there, stands before the places others change (KAI-398).
    own = runpy.run_path(str(Path(__file__).resolve().parent.parent / 'scripts' / 'browser.py'))['programs']()
    found = [os.environ.get('KAIROS_CHROME'), *own, shutil.which('chromium'), shutil.which('google-chrome')]
    cached = Path.home() / '.cache' / 'ms-playwright'
    found += sorted(glob.glob(str(cached / 'chromium-*' / 'chrome-linux*' / 'chrome')))
    return next((one for one in found if one and Path(one).is_file() and _runs(one)), None)


CHROME = _chromium()
NONE = (
    'no Chromium that starts here: run `make browser`, or set KAIROS_CHROME, '
    'or LD_LIBRARY_PATH for its libraries'
)
# make check sets KAIROS_CHROME_REQUIRED=1: there a page test that cannot start Chromium fails, never skips.
# (KAI-247: skipped, so the landing's check passed with a page that threw on every project.)
REQUIRED = os.environ.get('KAIROS_CHROME_REQUIRED') == '1'
needs_chromium = pytest.mark.skipif(CHROME is None and not REQUIRED, reason=NONE)


class PageServer(http.server.ThreadingHTTPServer):
    """Serves the web files to a page test. A page asks for some thirty files at once; with the standard queue
    of 5 a Mac turns some of them away, and the page then never draws."""

    request_queue_size = 128


WAIT = 30  # seconds for Chromium to write its DevToolsActivePort, which it does once it has started
# Seconds a test waits for what it expects, on a page or in the hub: a second or two, and many more on a busy
# machine. Under a minute: a program that a test starts and Kairos must end would end by itself then. Under
# the 40 seconds after which a hook gives up a call that stays open, and asks again (runner/approve.py).
PATIENT = 38
STARTS = (
    2  # a start that writes no port in time is ended, and started again with a fresh profile, this many times
)


def _one_line(text: str) -> str:
    """What Chromium wrote, in one line: its last words, so that a long log does not bury the reason."""
    return ' '.join(text.split())[-400:] or 'nothing'


def _port_file(profile: Path) -> tuple[int, str] | None:
    """The port and the path of the browser's DevTools socket, once the file holds both.
    The file is written in two parts, so a file with only one of them is not yet ready."""
    ports = profile / 'DevToolsActivePort'
    if not ports.exists():
        return None
    parts = ports.read_text().split()
    if len(parts) < 2:
        return None
    return int(parts[0]), parts[1]


class Chromium:
    """The one Chromium of a test process. It starts on first use, and is started again if it has ended."""

    def __init__(self, folder: Path, program: str | None = None, wait: float = WAIT) -> None:
        self.folder = folder
        self.program = program or CHROME
        self.wait = wait
        self.started = 0  # how many times this Chromium has been started
        self.wrote = ''  # what the last start wrote to its stderr
        self.proc: subprocess.Popen[bytes] | None = None
        self.control: ClientConnection | None = None
        self.port = 0
        self.n = 0

    def _start(self) -> None:
        if self.program is None:
            pytest.fail(NONE)
        for _ in range(STARTS):
            port = self._launch()
            if port is not None:
                self.port, path = port
                self.control = connect(f'ws://127.0.0.1:{self.port}{path}', max_size=None)
                return
        pytest.fail(
            f'Chromium did not start: in {STARTS} starts of {self.wait:g} seconds each none wrote its '
            f'DevToolsActivePort; the last one wrote: {self.wrote}'
        )

    def _launch(self) -> tuple[int, str] | None:
        """One start, with a fresh profile, in a folder of its own.
        None when no port came in time: the process is ended, and `self.wrote` holds its stderr."""
        self.started += 1
        folder = self.folder / f'start-{self.started}'
        folder.mkdir(parents=True)
        profile = folder / 'profile'
        err = folder / 'stderr.txt'
        with err.open('w') as stderr:
            self.proc = subprocess.Popen(
                [
                    self.program,
                    '--headless=new',
                    '--no-sandbox',
                    '--disable-gpu',
                    '--no-first-run',
                    '--use-mock-keychain',  # on a Mac: else macOS asks for a Keychain
                    '--password-store=basic',  # on Linux: the same, from the desktop's key store
                    '--remote-debugging-port=0',
                    f'--user-data-dir={profile}',
                    'about:blank',
                ],
                stdout=subprocess.DEVNULL,
                stderr=stderr,
            )
        deadline = time.monotonic() + self.wait
        port = _port_file(profile)
        while port is None and self.proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
            port = _port_file(profile)
        self.wrote = _one_line(err.read_text())
        if port is None:
            self._stop()
        return port

    def _ensure(self) -> None:
        if self.proc is None or self.proc.poll() is not None or self.control is None:
            self._stop()
            self._start()

    def _send(self, method: str, **params: Any) -> dict[str, Any]:
        self._ensure()
        assert self.control is not None
        self.n += 1
        mine = self.n
        self.control.send(json.dumps({'id': mine, 'method': method, 'params': params}))
        while True:
            reply = json.loads(self.control.recv(timeout=30))
            if reply.get('id') == mine:
                assert 'error' not in reply, reply
                return reply.get('result', {})

    def _target_address(self, target: str) -> str:
        listing = f'http://127.0.0.1:{self.port}/json/list'
        deadline = time.monotonic() + self.wait
        while True:
            for one in json.load(urllib.request.urlopen(listing)):
                if one.get('id') == target and one.get('webSocketDebuggerUrl'):
                    return one['webSocketDebuggerUrl']
            assert time.monotonic() < deadline, f'no page {target} in Chromium'
            time.sleep(0.05)

    def new_page(self) -> tuple[str, Callable[[], None]]:
        """A page in a browser context of its own: its DevTools address, and what ends both."""
        generation = self.started
        context = self._send('Target.createBrowserContext')['browserContextId']
        target = self._send('Target.createTarget', url='about:blank', browserContextId=context)['targetId']
        address = self._target_address(target)

        def release() -> None:
            # A Chromium that was started again has no such page: its end took the page with it.
            if generation == self.started and self.proc is not None and self.proc.poll() is None:
                self._send('Target.closeTarget', targetId=target)
                self._send('Target.disposeBrowserContext', browserContextId=context)

        return address, release

    def _stop(self) -> None:
        if self.control is not None:
            self.control.close()
            self.control = None
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None

    def close(self) -> None:
        self._stop()
