"""A page of the shared Chromium that draws parts of the real web files with made-up data (KAI-296).

The harness imports the parts of `web/js` that a test names and draws them with the data the test gives.
The page's own fetches are answered from `window.fixtures`, so no hub runs. A test asks what is drawn, how big
it is, and can take a picture of it.
"""

import base64
import functools
import http.server
import json
import threading
import time
from pathlib import Path
from typing import Any

from chrome import PATIENT, SETTLE, Chromium, PageServer, answer, devtools, settled
from websockets.sync.client import ClientConnection

from kairos.hub import WEB

HARNESS = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="web/sdk.css"><link rel="stylesheet" href="web/app.css"></head>
<body><div id="app"></div>
<script type="module">
import { render, html } from './web/js/lib.js';
import { Home } from './web/js/home.js';
import { Board, Happened } from './web/js/board.js';
import { Sessions } from './web/js/sessions.js';
import { Branches } from './web/js/branches.js';
import { Decisions } from './web/js/decisions.js';
import { Bar } from './web/js/bar.js';
// The frame gives the bar its tips when the pointer is over a page; a test has none, so it gets an empty one.
const VIEWS = {
  home: Home,
  board: Board,
  sessions: Sessions,
  branches: Branches,
  decisions: Decisions,
  bar: (props) => html`<${Bar} tip=${() => {}} ...${props} />`,
  happened: ({ list, keys, base }) => html`<${Happened} list=${list} keys=${keys} base=${base} />`,
};
window.fixtures = {};
window.mount = (view, props) => render(html`<${VIEWS[view]} ...${props} />`, document.getElementById('app'));
const sent = window.fetch;
window.fetch = async (url, opts = {}) => {
  const found = /^\\/api\\/(.+)$/.exec(url);
  if (!found || (opts.method && opts.method !== 'GET')) return sent(url, opts);
  const body = window.fixtures[found[1].split('?')[0]];
  const status = body === undefined ? 404 : 200;
  return new Response(JSON.stringify(body === undefined ? { said: 'no such fixture' } : body), {
    status: body === undefined ? 404 : 200,
    headers: { 'Content-Type': 'application/json' },
  });
};
window.ready = true;
</script></body></html>
"""


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass


class Probe:
    """One page at one size and in one look, in a browser context of its own."""

    def __init__(self, folder: Path, width: int, height: int, theme: str, chromium: Chromium) -> None:
        folder.mkdir(parents=True)
        (folder / 'web').symlink_to(WEB)
        (folder / 'harness.html').write_text(HARNESS)
        handler = functools.partial(_Quiet, directory=str(folder))
        self.server = PageServer(('127.0.0.1', 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        address, self.release = chromium.new_page()
        self.ws: ClientConnection = devtools(address)
        self.n = 0
        self.send('Page.enable')
        self.send(
            'Emulation.setDeviceMetricsOverride',
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )
        self.send('Page.navigate', url=f'http://127.0.0.1:{self.server.server_address[1]}/harness.html')
        self.wait('window.ready === true')
        self.js(SETTLE + 'true')  # over the harness's own fetch, so that it knows of every request
        self.js(f'document.documentElement.dataset.theme = {json.dumps(theme)}')

    def send(self, method: str, **params: Any) -> dict[str, Any]:
        self.n += 1
        mine = self.n
        self.ws.send(json.dumps({'id': mine, 'method': method, 'params': params}))
        return answer(self.ws, mine, method)

    def js(self, expression: str) -> Any:
        reply = self.send('Runtime.evaluate', expression=expression, awaitPromise=True, returnByValue=True)
        assert 'exceptionDetails' not in reply, reply
        return reply['result'].get('value')

    def wait(self, expression: str, seconds: float = PATIENT) -> None:
        deadline = time.time() + seconds
        while not self.js(f'!!({expression})'):
            assert time.time() < deadline, f'never true: {expression}'
            time.sleep(0.05)

    def show(self, view: str, props: dict[str, Any], fixtures: dict[str, Any]) -> None:
        """Draws `view` with `props`; `fixtures` answers the page's own fetches, by the path after /api/."""
        self.js(f'window.fixtures = {json.dumps(fixtures)}')
        self.js(f'window.mount({json.dumps(view)}, {json.dumps(props)})')
        self.settle(400)  # the fetches are answered and drawn

    def act(self, expression: str) -> None:
        """Presses what `expression` finds, and lets the page draw what the press changes."""
        self.js(expression)
        self.settle(50)

    def settle(self, ms: int) -> None:
        """Waits `ms`, and as long as the page is not settled: its requests are in and drawn (chrome.SETTLE).
        Both at once, so that a quiet machine waits no longer than `ms`."""
        settled(self.js(f'Promise.all([after({ms}), settled(0)]).then(([, left]) => left)'))

    def picture(self, path: Path) -> None:
        shot = self.send('Page.captureScreenshot', format='png')
        path.write_bytes(base64.b64decode(shot['data']))

    def close(self) -> None:
        self.ws.close()
        self.release()
        self.server.shutdown()
        self.server.server_close()
