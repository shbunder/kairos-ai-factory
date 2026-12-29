"""A page in a tab that is not shown does not ask the hub again on every change: that is many times a minute
with sessions at work, and a browser reloads a tab that has grown too big. It asks once now and then, and at
once when the tab is shown again."""

from pathlib import Path

import pytest
import test_asks_stay
from chrome import Chromium
from test_asks_stay import Browser, needs_chromium

# The app with the hub's answers faked, and the news the hub sends under the test's hand.
APP = """<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', '/p/thing/sessions');
const project = { id: 'thing', name: 'Thing', about: 'Does things.', role: 'owner', team: [],
  reserve_gap: '', counts: { backlog: 0, active: 1, closed: 0 },
  active: [{ id: 'building', title: 'Building', n: 1 }], week: { sent: 0, alone: 0 }, asks: 0, busy: 0,
  settings: { states: [{ id: 'building', title: 'Building', column: 'active' }], at_most: {},
    coordinator: false } };
const overview = { me: { owner: true }, projects: [project], machines: [], sessions: [],
  asks: [], on_its_way: [] };
window.asked = 0;
window.paths = [];
window.fetch = async (url) => {
  window.paths.push(String(url));
  if (String(url).includes('overview')) window.asked += 1;
  const body = String(url).includes('overview') ? overview : [];
  const headers = { 'Content-Type': 'application/json' };
  return new Response(JSON.stringify(body), { status: 200, headers });
};
// The news: the test sends it by hand, to this page alone.
delete window.SharedWorker;
let news = null;
window.EventSource = class { constructor() { news = this; } addEventListener() {} close() {} };
window.sendNews = (topics) => news.onmessage({ data: JSON.stringify(topics) });
// Whether the tab is shown.
window.hide = false;
Object.defineProperty(document, 'hidden', { configurable: true, get: () => window.hide });
window.setVisible = (shown) => {
  window.hide = !shown;
  document.dispatchEvent(new Event('visibilitychange'));
};
// A long wait is not waited for: it is kept, and the test lets it run.
const real = window.setTimeout;
window.waits = [];
window.setTimeout = (what, ms, ...rest) => (
  ms >= 10000 ? window.waits.push([ms, what]) : real.call(window, what, ms, ...rest));
window.load = () => {};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

SESSIONS = "[['thing', 'sessions']]"


@needs_chromium
def test_a_hidden_page_asks_seldom_and_a_shown_one_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chromium: Chromium
) -> None:
    monkeypatch.setattr(test_asks_stay, 'HARNESS', APP)
    one = Browser(tmp_path / 'hidden', 1440, 900, 'dark', chromium)
    try:
        one.wait("document.querySelector('.frame')")
        for part in ('overview', 'time', 'thread'):  # each part of this page that hears of sessions is there
            one.wait(f"window.paths.some((path) => path.endsWith('{part}'))")
        one.js('window.asked = 0')

        one.js('window.setVisible(false)')
        one.js(f'window.sendNews({SESSIONS})')
        one.js('new Promise((done) => setTimeout(done, 400))')
        waits = one.js('window.waits.map(([ms]) => ms)')
        assert waits and set(waits) == {20000}, (
            f'one wait of 20 seconds for each thing the page shows: {waits}'
        )
        for _ in range(4):
            one.js(f'window.sendNews({SESSIONS})')
        one.js('new Promise((done) => setTimeout(done, 400))')
        assert one.js('window.asked') == 0, 'asked the hub while the tab was hidden'
        assert one.js('window.waits.length') == len(waits), 'more changes, and still the same waits'

        one.js('window.waits.splice(0).forEach(([, ends]) => ends())')  # the waits end
        one.wait('window.asked === 1')

        one.js(f'window.sendNews({SESSIONS})')  # news again, and the tab is shown before the wait ends
        one.js('window.waits.length = 0')
        one.js('window.setVisible(true)')
        one.wait('window.asked === 2')

        one.js(f'window.sendNews({SESSIONS})')  # shown: as before, a moment after the change
        one.wait('window.asked === 3')
        one.js('new Promise((done) => setTimeout(done, 400))')
        assert one.js('window.asked') == 3
    finally:
        one.close()
