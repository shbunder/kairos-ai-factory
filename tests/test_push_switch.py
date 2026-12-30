"""The Settings switch that turns a device's notices of a question on and off (KAI-1): pressed in the
page, with the browser's push service and the hub's answers faked. The hub gets the device's address and keys
when the switch goes on, and is told to drop them when it goes off."""

import json
from collections.abc import Callable

import pytest
import test_asks_stay
from test_asks_stay import Browser, browser, needs_chromium  # noqa: F401 (browser is a fixture)

# A key of the shape a push service gives: a point on the curve, base64url without its padding.
KEY = 'BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM'
ENDPOINT = 'https://push.example.com/device-1'

# The settings page, with the hub's answers and the browser's push service faked. `posted` records what the
# page sends to the device routes; `subscribed` and `unsubscribed` count what it asks of the push service.
# `held` is what the hub answers to "do you hold this device"; null means the hub cannot be asked (the request
# fails). `asks` is what the overview shows from its second answer on, so a new question arrives then.
# `shown` counts the notices the page itself gives; `hidden` says the page is in the background.
PAGE = """<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/web/sdk.css"><link rel="stylesheet" href="/web/app.css"></head>
<body><div id="app"></div>
<script>
history.replaceState({}, '', '/settings');
window.load = () => {};
window.posted = [];
window.subscribed = 0;
window.unsubscribed = 0;
window.held = __HELD__;
window.checks = 0;
window.overviews = 0;
window.asks = __ASKS__;
window.shown = 0;
if (__HIDDEN__) Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
const seeded = __SEEDED__;
if (seeded) localStorage.setItem('kairos.look', JSON.stringify(seeded));
Object.defineProperty(Notification, 'permission', { configurable: true, get: () => 'granted' });
let current = null;
const subscription = {
  endpoint: __ENDPOINT__,
  toJSON: () => ({ endpoint: __ENDPOINT__, keys: { p256dh: __KEY__, auth: 'AUTH-SECRET-16B' } }),
  unsubscribe: async () => { window.unsubscribed += 1; current = null; return true; },
};
// A device that was on keeps its subscription in the browser, whether or not the hub still holds it.
if (seeded) current = subscription;
const worker = {
  pushManager: {
    getSubscription: async () => current,
    subscribe: async () => { window.subscribed += 1; current = subscription; return subscription; },
  },
};
Object.defineProperty(navigator, 'serviceWorker', {
  configurable: true,
  value: { register: async () => worker, getRegistration: async () => worker },
});
Notification.requestPermission = async () => 'granted';
const Native = Notification;
window.Notification = class extends Native {
  constructor(title, options) { window.shown += 1; super(title, options); }
};
const overview = {
  me: { owner: true, name: 'Pat' }, projects: [], machines: [], version: '1.0',
  sessions: [], asks: [], on_its_way: [],
};
window.fetch = async (url, opts = {}) => {
  const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status, headers: { 'Content-Type': 'application/json' },
  });
  const path = String(url);
  if (path.includes('overview')) {
    window.overviews += 1;
    return json(window.overviews >= 2 ? { ...overview, asks: window.asks } : overview);
  }
  if (path.includes('people')) return json({ people: [], can_come: true });
  if (path.endsWith('/api/push/key')) return json({ key: __KEY__ });
  if (path.endsWith('/api/push/devices') && opts.method === 'POST') {
    window.posted.push({ route: 'on', body: JSON.parse(opts.body) });
    return json({ id: 'device-1' });
  }
  if (path.includes('/api/push/devices/held')) {
    window.checks += 1;
    if (window.held === null) throw new TypeError('Failed to fetch');
    return json({ on: window.held });
  }
  if (path.endsWith('/api/push/devices/off') && opts.method === 'POST') {
    window.posted.push({ route: 'off', body: JSON.parse(opts.body) });
    return json({ ok: true });
  }
  return json([]);
};
</script>
<script type="module" src="/web/js/app.js"></script></body></html>
"""

SWITCH = 'document.querySelector(\'[role=switch][aria-label="Notices"]\')'


def _open(
    make: Callable[..., Browser],
    monkeypatch: pytest.MonkeyPatch,
    seeded: dict[str, object] | None = None,
    held: bool | None = True,
    asks: list[dict[str, object]] | None = None,
    hidden: bool = False,
) -> Browser:
    """`seeded`: the saved look the page starts with; `held`: whether the hub still holds this device, or None
    when the hub cannot be asked; `asks`: the questions the hub shows from its second answer on."""
    text = (
        PAGE.replace('__ENDPOINT__', json.dumps(ENDPOINT))
        .replace('__KEY__', json.dumps(KEY))
        .replace('__SEEDED__', json.dumps(seeded))
        .replace('__HELD__', json.dumps(held))
        .replace('__ASKS__', json.dumps(asks or []))
        .replace('__HIDDEN__', json.dumps(hidden))
    )
    monkeypatch.setattr(test_asks_stay, 'HARNESS', text)
    page = make(1440, 900, 'light')
    page.wait(f'!!{SWITCH}')
    return page


@needs_chromium
def test_the_notices_switch_turns_this_device_on_and_off(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch)
    assert page.js(f'{SWITCH}.getAttribute("aria-checked")') == 'false'
    says = page.js(f'{SWITCH}.closest(".set").innerText')  # what is sent, as push.py sends it
    assert 'a question or a permission holds up work, of every question of an orchestrator' in says
    assert 'once when a project has stood still for half an hour. Nothing else is sent.' in says

    page.js(f'{SWITCH}.click()')
    page.wait(f'{SWITCH}.getAttribute("aria-checked") === "true"')
    assert page.js('window.subscribed') == 1
    assert page.js('window.posted') == [
        {'route': 'on', 'body': {'endpoint': ENDPOINT, 'keys': {'p256dh': KEY, 'auth': 'AUTH-SECRET-16B'}}}
    ]

    page.js(f'{SWITCH}.click()')
    page.wait(f'{SWITCH}.getAttribute("aria-checked") === "false"')
    assert page.js('window.unsubscribed') == 1
    assert page.js('window.posted')[-1] == {'route': 'off', 'body': {'endpoint': ENDPOINT}}


ON = {'theme': 'light', 'right': False, 'notify': True}


@needs_chromium
def test_a_saved_switch_the_hub_does_not_hold_is_switched_off(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device that was on under an older build, or whose row the hub dropped: the page asks the hub, and the
    switch shows off, so that the page gives its own notice instead of silence."""
    page = _open(browser, monkeypatch, seeded=ON, held=False)
    page.wait('JSON.parse(localStorage.getItem("kairos.look")).notify === false')
    assert page.js(f'{SWITCH}.getAttribute("aria-checked")') == 'false'
    assert page.js('window.checks') == 1
    assert page.js('window.posted') == []


@needs_chromium
def test_a_saved_switch_the_hub_holds_stays_on(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = _open(browser, monkeypatch, seeded=ON, held=True)
    page.wait('window.checks === 1')
    assert page.js(f'{SWITCH}.getAttribute("aria-checked")') == 'true'
    assert page.js('JSON.parse(localStorage.getItem("kairos.look")).notify') is True


@needs_chromium
def test_the_page_asks_again_when_it_comes_back_into_view(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hub may drop a device while the page is away: it is asked again when the page is shown."""
    page = _open(browser, monkeypatch, seeded=ON, held=True)
    page.wait('window.checks === 1')
    page.js('window.held = false')
    page.js("document.dispatchEvent(new Event('visibilitychange', { bubbles: true }))")
    page.wait('JSON.parse(localStorage.getItem("kairos.look")).notify === false')
    assert page.js('window.checks') == 2


# A question the hub shows the page after its first answer: one the page has not seen before.
ASK = {
    'id': 'ask-1',
    'project': 'thing',
    'by': 'Builder KAI-1',
    'at': 0,
    'question': 'Which way?',
    'advice': 'Use the first one.',
    'kind': 'question',
    'options': [],
    'advised': '',
    'explains': [],
    'ticket': 'T-1',
    'yours': True,
}


@needs_chromium
def test_a_saved_on_stays_on_when_the_hub_cannot_be_asked(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On a phone the page can be shown before the network is back. The hub still holds the device then, so
    the saved switch is not switched off by a question that could not be asked."""
    page = _open(browser, monkeypatch, seeded=ON, held=None)
    page.wait('window.checks === 1')
    page.js('new Promise((done) => setTimeout(done, 300))')
    assert page.js(f'{SWITCH}.getAttribute("aria-checked")') == 'true'
    assert page.js('JSON.parse(localStorage.getItem("kairos.look")).notify') is True
    assert page.js('window.posted') == []


@needs_chromium
def test_no_page_notice_while_push_is_on_and_the_hub_cannot_be_asked(
    browser: Callable[..., Browser],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page is in the background, a new question comes, and the hub cannot be asked when the page is
    shown. The hub still sends to this device, so the page gives no notice of its own: nothing shows twice."""
    page = _open(browser, monkeypatch, seeded=ON, held=None, asks=[ASK], hidden=True)
    page.wait('window.overviews >= 2', seconds=10)
    page.js('new Promise((done) => setTimeout(done, 300))')
    assert page.js(f'{SWITCH}.getAttribute("aria-checked")') == 'true'
    assert page.js('window.shown') == 0
