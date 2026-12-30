// The worker that the open tabs share: it holds their one connection for news, and tells each of them what it hears
// (news.js). It lives as long as one of the tabs, whichever.
import { connect } from './news.js';

const tabs = new Set();
let line = null;
let last = null; // how the connection stands and how far its news is, for a tab that comes later

const heard = (said) => {
  last = said.topics ? { ...last, at: said.at } : said;
  tabs.forEach((port) => port.postMessage(said));
};
const leave = (port) => {
  tabs.delete(port);
  if (tabs.size || !line) return;
  line.close();
  line = last = null;
};

const does = {
  join(port) {
    if (typeof EventSource === 'undefined') { port.postMessage({ cannot: true }); return; }
    tabs.add(port);
    if (!line) { line = connect(heard); return; }
    if (last) port.postMessage(last);
    line.look(); // the pause after a lost connection may be long: a new tab does not wait it out
  },
  leave,
  // The connection was made with the sign-in of then, and the hub goes on with it. A new one has the sign-in of now: when
  // the hub refuses that, each tab hears that the connection is lost, asks the hub why, and closes too.
  ended(port) { leave(port); line?.open(); },
  look() { line?.look(); },
  'there?'(port) { port.postMessage({ here: true }); },
};

addEventListener('connect', ({ ports: [port] }) => { port.onmessage = ({ data }) => does[data]?.(port); });
