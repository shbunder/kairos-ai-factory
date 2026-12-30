"""The whole page, signed in as the owner on a hub that runs: for what only shows when page and
hub are both real, as two people who change the same thing."""

import json
from typing import Any

from chrome import SETTLE, Chromium, devtools, settled
from test_asks_stay import Browser
from websockets.sync.client import ClientConnection

from kairos.store import Store
from kairos.who import make_key

# What a test does on the page: type into a field, press a button by its words, and wait a moment.
HANDS = """
window.type = (el, text) => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, text);
  for (const kind of ['input', 'change']) el.dispatchEvent(new Event(kind, { bubbles: true }));
};
window.button = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === text);
window.field = (text) => [...document.querySelectorAll('.lab')]
  .find((l) => l.firstElementChild.textContent.trim() === text)?.querySelector('input, textarea, select');
// A row of the settings, by what it is called; it is open once `open` pressed it.
window.row = (title) => [...document.querySelectorAll('.set')]
  .find((r) => r.querySelector('.set-name > span').textContent.trim() === title);
window.open_row = async (title) => { row(title).querySelector('.set-line').click(); await pause(); };
// The page takes up what changed after its next frame, and what it asked the hub for after the answer,
// which on a busy machine may both come later than `ms`: so it waits for them as well (chrome.SETTLE).
window.pause = (ms = 60) => settled(ms);
"""


class HubPage(Browser):
    """One page at one size and in one look, in a browser context of its own, or a tab `beside` another page,
    signed in as that one is. `first`: what runs in it before the page's own scripts.

    `window`: that tab stands in a window of its own. On a Mac, Chromium runs a tab that stands behind
    another at the lowest priority of the machine, whatever it is told; on a busy Mac such a tab then hears
    its news, and answers the test, only after a minute (KAI-420). A tab in a window of its own is in sight,
    and keeps pace."""

    def __init__(
        self,
        chromium: Chromium,
        address: str,
        store: Store,
        width: int = 1440,
        height: int = 900,
        theme: str = 'light',
        beside: 'HubPage | None' = None,
        first: str = '',
        window: bool = False,
    ) -> None:
        self.address = address
        self.target, self.release = chromium.new_page(beside.target if beside else '', window)
        self.ws: ClientConnection = devtools(self.target)
        self.n = 0
        self.send('Page.enable')
        self.send(
            'Emulation.setDeviceMetricsOverride',
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )
        # The window itself is as large too: Chrome does nothing with a turn of the wheel below its edge,
        # however large the page is drawn. The room above the page is for the window's own bar.
        window = self.send('Browser.getWindowForTarget')['windowId']
        self.send('Browser.setWindowBounds', windowId=window, bounds={'width': width, 'height': height + 200})
        self.send('Page.addScriptToEvaluateOnNewDocument', source=SETTLE + HANDS + first)
        if beside:
            return
        self._load('/web/mark.svg')  # a page of the hub with none of the app in it, to sign in from
        key = json.dumps({'key': make_key(store, 'owner', 'owner')})
        look = json.dumps(json.dumps({'theme': theme, 'right': False, 'notify': False}))
        self.js(f"""fetch('/api/sign-in', {{ method: 'POST', body: {json.dumps(key)},
          headers: {{ 'X-Kairos': '1', 'Content-Type': 'application/json' }} }}).then((r) => r.json())""")
        self.js(f"localStorage.setItem('kairos.look', {look}); localStorage.setItem('kairos.chat', 'false')")

    def _load(self, path: str) -> None:
        self.js('window.old = true')
        self.send('Page.navigate', url=self.address + path)
        self.wait('!window.old && document.readyState === "complete"')

    def reload(self) -> None:
        """Loads the page again where it stands. What the test asks next, the new page answers: a longer
        question to the old one would be cut off as it goes."""
        self.js('window.old = true')
        self.send('Page.reload')
        self.wait('!window.old && document.readyState === "complete"')

    def open(self, path: str, shows: str = '.frame') -> None:
        """Loads the page at `path` and waits for what it shows."""
        self._load(path)
        self.wait(f'document.querySelector({json.dumps(shows)})')

    def go(self, path: str, shows: str) -> None:
        """Goes on to `path` as a click on a link does: the page is not loaded again."""
        self.js(f"""(() => {{ history.pushState(null, '', {json.dumps(path)});
          dispatchEvent(new PopStateEvent('popstate')); }})()""")
        self.wait(f'document.querySelector({json.dumps(shows)})')

    def do(self, script: str) -> Any:
        """Runs these lines in the page, waits until what they change is drawn, and gives what they return."""
        got = self.js(f'(async () => {{ {script} }})()')
        self.settle()
        return got

    def settle(self, ms: int = 60) -> None:
        """Waits `ms`, and then until what the page asked the hub for is in and drawn."""
        settled(self.js(f'pause({ms})'))

    def close(self) -> None:
        self.ws.close()
        self.release()
