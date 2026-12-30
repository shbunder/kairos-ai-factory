// The connection on which the hub tells what changed. A browser has six connections to one address over HTTP/1.1, for
// all its tabs together, so a tab each is too many: the seventh would not load (KAI-414). The tabs of one version of
// the page share one connection, which a SharedWorker holds (newsroom.js). It belongs to no tab, so any tab may close.
//
// `say` hears { version, missed, at } when the connection is there, `missed` when a connection before it was lost;
// { topics, at } for what changed, where `at` is how far the hub's count of changes is with it; and { lost } when the connection broke, or could not be made.

// One connection, by whoever calls this: the worker, or a tab where there is none to share.
export function connect(say) {
  let source = null, again = null, pause = 2000;
  const open = () => {
    clearTimeout(again);
    source?.close();
    source = new EventSource('/api/news');
    // The browser's own `open` comes first, with no data; then the hub's `open`, with its version. Only that counts.
    source.addEventListener('open', (event) => { if (!event.data) return; pause = 2000; say({ version: JSON.parse(event.data).version, at: Number(event.lastEventId) }); });
    source.onmessage = (event) => say({ topics: JSON.parse(event.data), at: Number(event.lastEventId) });
    // A browser gives up for good when the hub answers with an error, as while it restarts. Then ask again.
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) { clearTimeout(again); again = setTimeout(open, pause); pause = Math.min(pause * 2, 30000); }
      say({ lost: true });
    };
  };
  open();
  return {
    open,
    look: () => { if (source.readyState === EventSource.CLOSED) open(); }, // somebody looks: do not wait for the pause
    close: () => { clearTimeout(again); source.close(); },
  };
}

// A worker that the browser ended says nothing any more, and no event tells it. So each tab asks now and then whether
// it is there, in milliseconds; with no answer by the next time, the tab starts it anew.
const THERE = 15000;

function share(say, gone, cannot) {
  const worker = new SharedWorker(new URL('./newsroom.js', import.meta.url), { type: 'module' });
  const { port } = worker;
  let asked = false;
  const beat = setInterval(() => { if (asked) return gone(); asked = true; port.postMessage('there?'); }, THERE);
  const stop = (last) => { clearInterval(beat); worker.onerror = port.onmessage = null; port.postMessage(last); port.close(); };
  worker.onerror = () => cannot();
  port.onmessage = ({ data }) => { if (data.cannot) cannot(); else if (data.here) asked = false; else say(data); };
  port.postMessage('join');
  return { look: () => port.postMessage('look'), close: () => stop('leave'), end: () => stop('ended') };
}

// The news for this tab: shared where the browser can, else on a connection of its own.
export function hear(say) {
  let line = null, alone = typeof SharedWorker === 'undefined', missed = false;
  const told = (said) => {
    if (said.lost) missed = true; // also before this tab's first connection: it may have fetched while nobody heard
    if (!said.version) return say(said);
    const before = missed;
    missed = true; // from now on, each new connection comes after one that was lost
    say({ ...said, missed: before });
  };
  const start = () => {
    if (!alone) try { line = share(told, () => { stop(); start(); }, () => { stop(); alone = true; start(); }); return; } catch { alone = true; }
    line = connect(told);
  };
  const stop = () => { line?.close(); line = null; missed = true; };
  start();
  return {
    look: () => line?.look(),
    stop,
    start: () => { if (!line) start(); },
    // The sign-in ended here, so it did in every tab of this browser: the worker asks the hub again, for all of them.
    end: () => { if (line?.end) line.end(); else line?.close(); line = null; },
  };
}
