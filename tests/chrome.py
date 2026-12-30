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
import sys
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


# On a Mac, headless Chromium draws to the beat of the display. While the display sleeps no frame comes: no
# requestAnimationFrame, no screenshot, no touch or drag, and every page test fails waiting (KAI-436). Without
# the limit it draws when there is something to draw. Linux keeps a beat of its own, which this would hurry.
BEAT = ['--disable-frame-rate-limit'] if sys.platform == 'darwin' else []
WAIT = 30  # seconds for Chromium to write its DevToolsActivePort, which it does once it has started
# Seconds a test waits for what it expects, on a page or in the hub: a second or two, and many more on a busy
# machine. Under a minute: a program that a test starts and Kairos must end would end by itself then. Under
# the 40 seconds after which a hook gives up a call that stays open, and asks again (runner/approve.py).
PATIENT = 38
STARTS = (
    2  # a start that writes no port in time is ended, and started again with a fresh profile, this many times
)
# A name under which a page test reaches its hub as one on another machine: over plain HTTP a browser leaves
# some functions out there, and it does not for 127.0.0.1.
ELSEWHERE = 'hub.test'
# What becomes the Chromium, and keeps from it that an address of the machine came or went (KAI-394).
STILL = Path(__file__).with_name('still_network.py')


def devtools(address: str) -> ClientConnection:
    """A connection to Chromium's DevTools at `address`, without the keepalive of the websockets client. That
    closes a connection whose pong comes after 20 seconds, and a Chromium starved on a busy machine pongs that
    late while it is well; a closed control connection then failed every page test after it (KAI-394). A
    Chromium that is gone fails the test by the answer it does not give."""
    return connect(address, max_size=None, ping_interval=None)


# Chromium's words for a question that was open while its page went. Known by the words: other errors have the
# same number, -32000.
WENT = 'Inspected target navigated or closed'


class Silent(AssertionError):
    """Chromium gave no answer in the time a test waits."""


class CutOff(AssertionError):
    """The page loaded again, or went elsewhere, before it answered: it says nothing of what was asked. Only
    a wait asks again (`wait_true`); anywhere else it fails the test as any error does."""


def answer(ws: ClientConnection, mine: int, method: str, seconds: float = PATIENT) -> dict[str, Any]:
    """Chromium's answer to the command numbered `mine`, which is `method`, on `ws`. On a busy machine one
    answer can take many seconds while the page is well (12 seconds were seen, KAI-394): so as long as a test
    waits for what it expects. A Chromium that gives none in that time fails the test, and says to what."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            reply = json.loads(ws.recv(timeout=max(deadline - time.monotonic(), 0)))
        except TimeoutError:
            raise Silent(f'Chromium gave no answer to {method} in {seconds:g} seconds') from None
        if reply.get('id') == mine:
            if reply.get('error', {}).get('message') == WENT:
                raise CutOff(f'{method}: {reply}')
            assert 'error' not in reply, reply
            return reply.get('result', {})


def wait_true(js: Callable[[str], Any], expression: str, seconds: float = PATIENT) -> None:
    """Asks the page with `js` until `expression` is true there. A page may load itself again meanwhile, as it
    does once when a script is lost: a question cut off by that is asked again, of the new page (KAI-427)."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            if js(f'!!({expression})'):
                return
        except CutOff:
            pass
        assert time.monotonic() < deadline, f'never true: {expression}'
        time.sleep(0.05)


# What a page test runs in the page before the page's own scripts: it knows which of the page's requests are
# still on their way, and `settled(ms)` waits `ms`, and then until none is on its way and the page has drawn
# what they brought. It gives the requests still on their way after `seconds`, and nothing when all came.
# A fixed moment alone was too short on a busy machine: the test then read a page half drawn (KAI-394).
SETTLE = """
window.asking = new Map();
{
  const sent = window.fetch;
  let n = 0;
  window.fetch = (url, how) => {
    const one = ++n;
    asking.set(one, String(url));
    return sent(url, how)
      .then(async (answer) => { await answer.clone().arrayBuffer().catch(() => {}); return answer; })
      .finally(() => asking.delete(one));
  };
}
window.after = (ms) => new Promise((done) => setTimeout(done, ms));
window.frame = () => new Promise((done) => requestAnimationFrame(() => setTimeout(done)));
// Two frames, or two seconds where none is drawn.
window.drawn = () => Promise.race([frame().then(frame), after(2000)]);
window.settled = async (ms = 0, seconds = 30) => {
  const end = Date.now() + seconds * 1000;
  await after(ms);
  for (;;) {
    while (asking.size) {
      if (Date.now() > end) return [...asking.values()];
      await after(10);
    }
    await drawn();
    if (!asking.size) return [];
  }
};
"""
SETTLES = 30  # seconds a page has to bring in what it asked for: within PATIENT, which its answer has


def settled(left: list[str], seconds: float = SETTLES) -> None:
    """What `settled()` in the page gave: a page that still waits for a request fails the test, with it."""
    assert not left, f'the page still waited for {", ".join(left)} after {seconds:g} seconds'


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

    def __init__(
        self, folder: Path, program: str | None = None, wait: float = WAIT, patience: float = PATIENT
    ) -> None:
        self.folder = folder
        self.program = program or CHROME
        self.wait = wait
        self.patience = patience  # seconds it has to answer a command of its own connection
        self.started = 0  # how many times this Chromium has been started
        self.wrote = ''  # what the last start wrote to its stderr
        self.proc: subprocess.Popen[bytes] | None = None
        self.control: ClientConnection | None = None
        self.port = 0
        self.n = 0
        self.contexts: dict[str, str] = {}  # of each page, by its DevTools address

    def _start(self) -> None:
        if self.program is None:
            pytest.fail(NONE)
        for _ in range(STARTS):
            port = self._launch()
            if port is not None:
                self.port, path = port
                self.control = devtools(f'ws://127.0.0.1:{self.port}{path}')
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
                    sys.executable,
                    str(STILL),
                    self.program,
                    '--headless=new',
                    '--no-sandbox',
                    '--disable-gpu',
                    '--no-first-run',
                    '--use-mock-keychain',  # on a Mac: else macOS asks for a Keychain
                    '--password-store=basic',  # on Linux: the same, from the desktop's key store
                    f'--host-resolver-rules=MAP {ELSEWHERE} 127.0.0.1',
                    '--remote-debugging-port=0',
                    f'--user-data-dir={profile}',
                    *BEAT,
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
        try:
            return answer(self.control, mine, method, self.patience)
        except Silent:
            # A Chromium that stopped answering did not start again by itself: kept, it failed each page test
            # after it on this worker, 18 in one check (KAI-436). Ended, the next one starts a fresh one.
            self._stop(hung=True)
            raise

    def _target_address(self, target: str) -> str:
        listing = f'http://127.0.0.1:{self.port}/json/list'
        deadline = time.monotonic() + self.wait
        while True:
            for one in json.load(urllib.request.urlopen(listing)):
                if one.get('id') == target and one.get('webSocketDebuggerUrl'):
                    return one['webSocketDebuggerUrl']
            assert time.monotonic() < deadline, f'no page {target} in Chromium'
            time.sleep(0.05)

    def new_page(self, beside: str = '', window: bool = False) -> tuple[str, Callable[[], None]]:
        """A page in a browser context of its own: its DevTools address, and what ends both. With
        `beside`, the address of another page: a tab in the context of that one, which ends with the last.
        With `window`, that tab stands in a window of its own, so none stands behind another (`HubPage`)."""
        context = self.contexts.get(beside) or self._new_context()
        generation = self.started
        # Only when it is asked for: `newWindow: false`, said out loud, finds no window for a new context.
        own = {'newWindow': True} if window else {}
        made = self._send('Target.createTarget', url='about:blank', browserContextId=context, **own)
        target = made['targetId']
        address = self._target_address(target)
        self.contexts[address] = context

        def release() -> None:
            del self.contexts[address]
            # A Chromium that was started again has no such page: its end took the page with it.
            if generation == self.started and self.proc is not None and self.proc.poll() is None:
                self._send('Target.closeTarget', targetId=target)
                if context not in self.contexts.values():
                    self._send('Target.disposeBrowserContext', browserContextId=context)

        return address, release

    def _new_context(self) -> str:
        """A browser context of its own; once more in a fresh Chromium when this one has stopped answering."""
        try:
            return self._send('Target.createBrowserContext')['browserContextId']
        except Silent:
            return self._send('Target.createBrowserContext')['browserContextId']

    def end_shared_workers(self, address: str) -> int:
        """Ends the workers that the page at `address` shares with its tabs, as a browser may: how many."""
        mine = [
            one['targetId']
            for one in self._send('Target.getTargets', filter=[{'type': 'shared_worker'}])['targetInfos']
            if one.get('browserContextId') == self.contexts[address]
        ]
        for target in mine:
            self._send('Target.closeTarget', targetId=target)
        return len(mine)

    def _stop(self, hung: bool = False) -> None:
        if self.control is not None:
            self.control.close()
            self.control = None
        if self.proc is not None:
            (self.proc.kill if hung else self.proc.terminate)()  # a hung one ends no tidier than it answers
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None

    def close(self) -> None:
        self._stop()
