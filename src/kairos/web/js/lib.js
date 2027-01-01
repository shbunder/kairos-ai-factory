// Small things every page uses: icons, words for time, Markdown, data that keeps itself fresh.
import { html, useState, useEffect, useRef, useCallback } from '../vendor/preact-htm.js';
import { marked } from '../vendor/marked.js';
import DOMPurify from '../vendor/purify.js';
import { ICONS } from '../vendor/icons.js';
import { keepChat } from './orchestrator.js';
import { typed, type, send, onTyped } from './typed.js';
import { hear } from './news.js';
import { offMachine, dotOf } from './states.js';
import { stays } from './unsaved.js';

export { atWork, offMachine, dotOf } from './states.js';

export * from '../vendor/preact-htm.js';

export const Icon = ({ name, size = 16, width = 1.6, cls = '' }) =>
  html`<svg class=${cls} width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width=${width} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
    dangerouslySetInnerHTML=${{ __html: ICONS[name] || ICONS['app-window'] }} />`;

export const MACHINE = { server: 'server', laptop: 'laptop', computer: 'monitor' };
export const ROLE = { builder: 'hammer', reviewer: 'scan-eye', orchestrator: 'compass' };

// An agent or a person: whoever has a session or a ticket.
export const whoIcon = (who) => (who?.kind === 'person' ? 'user' : ROLE[who?.id] || 'bot');
export const DOING = (s) => s.doing || 'No ticket taken';

// What somebody may do in a project. The hub decides; the page only leaves out what it would refuse.
export const mayChange = (project) => project.role !== 'guest';
export const mayRule = (project) => project.role === 'owner';

// Where Claude's cloud shows a session that works there.
export const Open = ({ s, quiet }) => s.address && html`<a class="btn ${quiet ? 'quiet' : ''}" href=${s.address} target="_blank" rel="noreferrer" title=${s.seen_as ? `In the Claude app it is called ${s.seen_as}` : ''}><${Icon} name="external-link" size=${13} />Open in Claude</a>`;

export function ago(at) {
  const s = Math.max(0, Date.now() / 1000 - at);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} d ago`;
  return day(at);
}
// What says how long something took rounds here, once, to whole minutes, before the hours are taken out: who rounds
// the rest after that says "1 h 60 min".
export function split(seconds) {
  const minutes = Math.max(0, Math.round(seconds / 60));
  return { minutes, hours: Math.floor(minutes / 60), rest: minutes % 60 };
}
// How long something took: 20 s, 45 min, 2 h, 1 h 30 min.
export function spent(seconds) {
  if (seconds < 60) return `${seconds} s`;
  const { minutes, hours, rest } = split(seconds);
  return !hours ? `${minutes} min` : rest ? `${hours} h ${rest} min` : `${hours} h`;
}
// The same between two moments, without seconds, and in whole days from a day on.
export function lasted(from, to = Date.now() / 1000) {
  const { minutes, hours } = split(to - from);
  return minutes < 1 ? 'Just now' : hours < 24 ? spent(minutes * 60) : `${Math.floor(hours / 24)} d`;
}
export const day = (at) => new Date(at * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: new Date(at * 1000).getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
export const moment = (at) => new Date(at * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') { node.setAttribute('target', '_blank'); node.setAttribute('rel', 'noreferrer'); }
});
export const Markdown = ({ text }) => html`<div class="md" dangerouslySetInnerHTML=${{
  __html: DOMPurify.sanitize(marked.parse(text || '', { gfm: true }), { FORBID_TAGS: ['style', 'form', 'iframe', 'input', 'button'], FORBID_ATTR: ['style', 'class', 'id'] }),
}} />`;

// Calls to the hub

const listeners = new Set();
let joined = null; // the connection for news as it is now: { at }, the hub's count of changes from where this tab hears
export const toast = { show: null, say(text, kind = '') { this.show?.({ text, kind, at: Date.now() }); } };

// A double click sends once: whoever sends the same again while it is under way, or right after, gets the first
// one's answer. Only the last thing sent counts, so a change and its way back both arrive.
const DOUBLE_CLICK = 500;
let last = null;
export function call(method, path, body) {
  if (method === 'GET' || body instanceof FormData) return request(method, path, body);
  const what = JSON.stringify([method, path, body]);
  if (last?.what === what && (last.open || Date.now() - last.at < DOUBLE_CLICK)) return last.answer;
  const mine = { what, at: Date.now(), open: true, answer: request(method, path, body) };
  last = mine;
  mine.answer.then(() => { mine.open = false; }, () => { if (last === mine) last = null; }); // what failed may go again at once
  return mine.answer;
}
// `count` gets how far the hub's count of changes was before it read this answer, also when it refuses.
async function request(method, path, body, count) {
  const form = body instanceof FormData;
  let answer;
  try {
    answer = await fetch(`/api/${path}`, {
      method, headers: { 'X-Kairos': '1', ...(body && !form ? { 'Content-Type': 'application/json' } : {}) },
      body: form ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch { throw Object.assign(new Error('The factory does not answer. Is the server on?'), { status: 0 }); }
  count?.(Number(answer.headers.get('X-Kairos-News')));
  const told = await answer.json().catch(() => ({}));
  if (!answer.ok) {
    if (answer.status === 401 && path !== 'sign-in') signedOut(told.said || '');
    throw Object.assign(new Error(told.said || `That did not work (${answer.status}).`), { status: answer.status });
  }
  return told;
}
let signedOut = () => {};
export const onSignedOut = (then) => { signedOut = then; };

// For a button: does it, and says so when it fails.
export async function act(method, path, body) {
  try { return (await call(method, path, body)) ?? true; } catch (problem) { toast.say(problem.message, 'trouble'); return null; }
}

// What changed, from the hub. The page then fetches what it shows.
export function listen(onLive, onVersion) {
  const tell = (topics, before) => listeners.forEach((one) => one(topics, before));
  const news = hear(({ version, missed, topics, lost, at }) => {
    if (topics) return tell(topics);
    onLive(!lost);
    // It does not say why it was lost. One ordinary request does: on 401 they may not come in, and the page closes. On
    // anything else, as 503 when the hub cannot check who they are just now, it stays, and the news comes back by itself.
    if (lost) return call('GET', 'overview').catch(() => {});
    onVersion(version);
    joined = { at };
    // After a lost connection the page may have missed news, so it fetches everything again. The first time it has just
    // fetched what it shows, and fetches again only what the hub read before the news that this tab hears begins (KAI-416).
    tell([['*', '*']], missed ? Infinity : at);
  });
  const back = () => { if (!document.hidden) news.look(); };
  // A browser keeps the pages you left, to show them at once when you go back. Those need no news: they would hold a
  // connection that the next page needs (KAI-412). When it is shown again it listens again.
  document.addEventListener('visibilitychange', back);
  addEventListener('pagehide', news.stop);
  addEventListener('pageshow', news.start);
  return () => {
    news.end(); // the page closes only when the sign-in ended
    document.removeEventListener('visibilitychange', back);
    removeEventListener('pagehide', news.stop); removeEventListener('pageshow', news.start);
  };
}

// While the page is in a tab that is not shown, it asks the hub again at most this often (in milliseconds), not on every
// change: with sessions at work that is many times a minute, and a browser reloads a tab that grows too big. It
// still asks now and then, so the title and the notifications of a waiting question come.
const HIDDEN_WAIT = 20000;

// Data from `path`, fetched again when one of `topics` changes in `project`.
export function useData(path, project = '', topics = []) {
  const [got, set] = useState({ path: null, data: null, error: null });
  const want = useRef(path);
  const asked = useRef(0), shown = useRef(0); // which request: an older one's answer never comes over a newer one's
  const read = useRef(Infinity); // the hub's count of changes with what is shown; nothing shown yet cannot be old
  want.current = path;
  const fetchIt = useCallback(async () => {
    if (!path) return;
    const mine = ++asked.current;
    const then = joined;
    let at = 0; // no answer at all is older than any news
    const counts = () => want.current === path && mine > shown.current && !!(shown.current = mine);
    try { const data = await request('GET', path, null, (n) => { at = n; }); if (counts()) { read.current = at; set({ path, data, error: null }); } }
    catch (error) { if (counts()) { read.current = at; set((old) => ({ path, data: old.path === path ? old.data : null, error })); } }
    // The connection came while this was under way, and the hub had read it before: what changed in between, no news tells.
    if (joined !== then && at < joined.at && want.current === path && mine === asked.current) fetchIt();
  }, [path]);
  useEffect(() => {
    fetchIt();
    let timer = null;
    // `before`: only when what is shown was read before that count.
    const heard = (news, before = Infinity) => {
      if (timer || (before < Infinity && read.current >= before) || !news.some(([p, t]) => p === '*' || ((p === project || p === '' || !project) && topics.includes(t)))) return;
      timer = setTimeout(() => { timer = null; fetchIt(); }, document.hidden ? HIDDEN_WAIT : 120);
    };
    // A page nobody looks at is fetched seldom, not on every change. When it is looked at again, what changed comes at once.
    const lookedAt = () => { if (!document.hidden && timer) { clearTimeout(timer); timer = null; fetchIt(); } };
    listeners.add(heard);
    document.addEventListener('visibilitychange', lookedAt);
    return () => { listeners.delete(heard); document.removeEventListener('visibilitychange', lookedAt); clearTimeout(timer); };
  }, [fetchIt, project, topics.join()]);
  const fresh = got.path === path;
  return { data: fresh ? got.data : null, error: fresh ? got.error : null, again: fetchIt };
}

// Addresses

// The conversation that is open stays open beside the next page. Not on a phone, where it would cover that page, and
// not when `exactly` this address is meant, as to close it.
export function go(to, replace = false, exactly = false) {
  const now = location.pathname + location.search;
  if (!exactly && innerWidth > 760) to = keepChat(to, now);
  if (to === now || stays(to, () => go(to, replace, true))) return;
  history[replace ? 'replaceState' : 'pushState'](null, '', to);
  dispatchEvent(new PopStateEvent('popstate'));
}
const plain = (part) => { try { return decodeURIComponent(part); } catch { return part; } }; // a malformed one stays as it was typed
export function useAddress() {
  const [now, set] = useState(location.pathname + location.search);
  const shown = useRef(now);
  useEffect(() => {
    const moved = () => {
      const to = location.pathname + location.search;
      // Back or Forward left a page that asks first: its address goes on top again, so that going back leads there.
      if (to !== shown.current && stays(to, () => history.back())) { history.pushState(null, '', shown.current); return; }
      set(shown.current = to);
    };
    addEventListener('popstate', moved);
    return () => removeEventListener('popstate', moved);
  }, []);
  const { pathname, searchParams } = new URL(location.origin + now);
  return { at: pathname.split('/').filter(Boolean).map(plain), here: now, talking: searchParams.has('chat'), asked: searchParams.get('ask') || '' };
}
addEventListener('click', (event) => {
  const link = event.target.closest?.('a[href^="/"]');
  if (!link || link.target || event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
  event.preventDefault();
  go(link.getAttribute('href'));
});

export function remembered(name, start) {
  const [value, set] = useState(() => { try { return JSON.parse(localStorage.getItem(`kairos.${name}`)) ?? start; } catch { return start; } });
  return [value, (next) => { set(next); localStorage.setItem(`kairos.${name}`, JSON.stringify(next)); }];
}

// Parts

export const Problem = ({ error }) => error && html`<div class="page"><div class="empty broken"><h2>This cannot be shown</h2><p>${error.message}</p></div></div>`;
export const Status = ({ state }) => html`<span class="dot ${state}" title=${state}></span>`;
export const STATE_WORDS = { queued: 'Waiting for the machine', starting: 'Starting', working: 'Working', waiting: 'Waits for you', held: 'Goes on when there is a place', idle: 'Quiet', ended: 'Finished', failed: 'Failed' };
// What a session says of its state. One that is still live on a machine that is off says that the machine is off, and since when.
export const stateWord = (s, machines = []) => { const off = dotOf(s, machines) === 'off' && offMachine(s, machines); return off ? `Machine off since ${moment(off.seen)}` : STATE_WORDS[s.state]; };
export const Switch = ({ on, set, label, disabled }) => html`<button class="switch" type="button" role="switch" disabled=${!!disabled} aria-checked=${String(!!on)} aria-label=${label} onClick=${() => set(!on)}></button>`;

// What was typed at `where` and is not saved yet (typed.js), and what changes it; with null it is dropped.
export function useTyped(where) {
  const [, again] = useState(0);
  useEffect(() => onTyped(() => again((n) => n + 1)), []);
  return [typed(where), (what) => type(where, what)];
}

// `where`: which conversation this box is of. What is typed stays with it.
// `first`: the box you came for, so you can type at once. With a finger, Enter is a new line and the button sends.
const FINGER = !!globalThis.matchMedia?.('(pointer: coarse)').matches;
export function Say({ where, onSay, hint, busy, first }) {
  const [, again] = useState(0);
  const box = useRef(null);
  const text = typed(where);
  useEffect(() => onTyped(() => again((n) => n + 1)), []);
  useEffect(() => { if (first && !FINGER) box.current.focus({ preventScroll: true }); }, []);
  useEffect(() => { box.current.style.height = 'auto'; box.current.style.height = `${box.current.scrollHeight}px`; }, [text]);
  const post = () => { if (!busy) send(where, onSay); };
  return html`<div class="say">
    <textarea ref=${box} rows="1" aria-label=${hint} placeholder=${hint} value=${text} onInput=${(e) => type(where, e.target.value)}
      onKeyDown=${(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !FINGER) { e.preventDefault(); post(); } }}></textarea>
    <button aria-label="Send" disabled=${!text.trim() || busy} onClick=${post}><${Icon} name="arrow-up" size=${18} width=${2} /></button>
  </div>`;
}

export function Copy({ text }) {
  const [done, set] = useState(false);
  return html`<div class="cmd"><code>${text}</code><button class="tool" aria-label="Copy" onClick=${async () => { await navigator.clipboard?.writeText(text); set(true); setTimeout(() => set(false), 1500); }}><${Icon} name=${done ? 'check' : 'copy'} size=${14} /></button></div>`;
}

export function Dialog({ title, close, children, onSubmit }) {
  const inside = useRef(null);
  useEffect(() => {
    const before = document.activeElement;
    inside.current?.querySelector('input, textarea, select, button')?.focus();
    const key = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
    addEventListener('keydown', key, true);
    return () => { removeEventListener('keydown', key, true); before?.focus?.(); };
  }, []);
  return html`<div class="veil" onMouseDown=${(e) => e.target === e.currentTarget && close()}>
    <div class="dialog" role="dialog" aria-modal="true" aria-label=${title} ref=${inside}>
      <form onSubmit=${(e) => { e.preventDefault(); onSubmit?.(); }}><h2>${title}</h2>${children}</form>
    </div></div>`;
}
