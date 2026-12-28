// The switch that tells this device of what waits for the owner's answer. The page subscribes with the push service of
// the browser and gives the subscription to the hub, which sends to it (src/kairos/push.py). Nothing else is kept.
import { call } from './lib.js';

export const SUPPORTED = typeof Notification !== 'undefined' && 'serviceWorker' in navigator && 'PushManager' in window;

// Whether this device gets its notices by push: the switch is on, and the browser allows it. The switch is on only
// while the hub holds this device (see held, and app.js, which asks at each look).
export const pushOn = (look) => SUPPORTED && !!look.notify && Notification.permission === 'granted';

// Whether the hub still holds this device. The hub drops a device its push service has forgotten and nothing tells
// the page so, so the switch is checked against the hub. Throws when the hub cannot be asked.
export async function held() {
  if (!SUPPORTED) return false;
  const worker = await navigator.serviceWorker.getRegistration();
  const found = await worker?.pushManager.getSubscription();
  if (!found) return false;
  return (await call('GET', `push/devices/held?endpoint=${encodeURIComponent(found.endpoint)}`)).on === true;
}

// The hub's public key, which the push service checks each message with: base64url, without its padding.
const bytes = (text) => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));

// Asks the browser's permission, then subscribes this device. Returns what the browser said: 'granted' when it may.
export async function turnOn() {
  const said = await Notification.requestPermission();
  if (said !== 'granted') return said;
  const worker = await navigator.serviceWorker.register('/sw.js');
  const { key } = await call('GET', 'push/key');
  const found = (await worker.pushManager.getSubscription())
    || (await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) }));
  await call('POST', 'push/devices', { endpoint: found.endpoint, keys: found.toJSON().keys });
  return said;
}

// Takes this device off the list the hub sends to, and ends its subscription.
export async function turnOff() {
  const worker = await navigator.serviceWorker.getRegistration();
  const found = await worker?.pushManager.getSubscription();
  if (!found) return;
  await call('POST', 'push/devices/off', { endpoint: found.endpoint });
  await found.unsubscribe();
}
