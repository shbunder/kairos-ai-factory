// Small things every page uses: icons, words for time, Markdown, data that keeps itself fresh.
import { html, useState, useEffect, useRef, useCallback } from '../vendor/preact-htm.js';
import { marked } from '../vendor/marked.js';
import DOMPurify from '../vendor/purify.js';
import { ICONS } from '../vendor/icons.js';
import { keepChat } from './orchestrator.js';
import { typed, type, send, onTyped } from './typed.js';
import { offMachine, dotOf } from './states.js';

export { atWork, offMachine, dotOf } from './states.js';

export * from '../vendor/preact-htm.js';

export const Icon = ({ name, size = 16, width = 1.6, cls = '' }) =>
  html`<svg class=${cls} width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width=${width} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
    dangerouslySetInnerHTML=${{ __html: ICONS[name] || ICONS['app-window'] }} />`;

// The helmet of Talos (talos.js), small: the same outline. The mark in its crest and its eyes tell how the factory is.
// The mask cuts the eye holes and the gap around the mark. Its id counts for the whole page, so each helmet has its own.
let helmets = 0;
export const Helmet = ({ size = 24, colour = 'currentColor' }) => {
  const [id] = useState(() => `helmet-${++helmets}`);
  return html`<svg width=${size} height=${size} viewBox="0 0 32 32" aria-hidden="true">
    <defs><mask id=${id} maskUnits="userSpaceOnUse" x="-20" y="-20" width="160" height="170"><rect x="-20" y="-20" width="160" height="170" fill="#fff" /><path fill="#000" d="M30 55c5-5.500 17-4.500 22.500 4.500V68C39 69 32 64 30 55zm56 0c-5-5.500-17-4.500-22.500 4.500V68C77 69 84 64 86 55z" /><path fill="#000" d="M54 0H62V15H54z" /></mask></defs>
    <g transform="translate(1 .941) scale(.2586)">
      <g mask="url(#${id})" fill=${colour}><path d="M20 34C22 13 38 3 58 3s36 10 38 31l-9-3C83 19 72 13.500 58 13.500S33 19 29 31z" /><path d="M58 16c22 0 35 14 35 37v31c0 10-8 19-22 26l-6 2.500V70H51v42.500L45 110c-14-7-22-16-22-26V53c0-23 13-37 35-37z" /></g>
      <g class="eye"><path d="M35.500 57.500c5-1.800 10.500.2 13.500 5-6.500.6-11.500-.8-13.500-5zm45 0c-5-1.800-10.500.2-13.500 5 6.500.6 11.500-.8 13.500-5z" /><rect x="55.5" y="-1" width="5" height="15.5" rx="2.5" /></g>
    </g>
  </svg>`;
};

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
export function lasted(from, to = Date.now() / 1000) {
  const m = Math.max(0, Math.round((to - from) / 60));
  return m < 1 ? 'Just now' : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.floor(m / 1440)} d`;
}
export const day = (at) => new Date(at * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: new Date(at * 1000).getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
export const moment = (at) => new Date(at * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') { node.setAttribute('target', '_blank'); node.setAttribute('rel', 'noreferrer'); }
});
export const Markdown = ({ text }) => html`<div class="md" dangerouslySetInnerHTML=${{
  __html: DOMPurify.sanitize(marked.parse(text || '', { gfm: true }), { FORBID_TAGS: ['style', 'form', 'iframe', 'input', 'button'], FORBID_ATTR: ['style', 'class', 'id'] }),
}} />`;

// The tabs of a panel. When they do not all fit they slide, by a swipe or the wheel, and an edge fades where there are more.
export function Strip({ label, open, children }) {
  const strip = useRef(null);
  const look = () => { const e = strip.current; if (!e) return; e.classList.toggle('more-before', e.scrollLeft > 2); e.classList.toggle('more-after', e.scrollLeft + e.clientWidth < e.scrollWidth - 2); };
  const show = () => { const on = strip.current?.querySelector('.on'); if (on) strip.current.scrollLeft = on.offsetLeft - strip.current.offsetLeft - (strip.current.clientWidth - on.offsetWidth) / 2; look(); }; // only the strip, never the page
  const wheel = (e) => { const it = strip.current; if (it.scrollWidth > it.clientWidth && Math.abs(e.deltaY) > Math.abs(e.deltaX)) { e.preventDefault(); it.scrollLeft += e.deltaY; } };
  useEffect(() => { const e = strip.current; const seen = new ResizeObserver(show); seen.observe(e); e.addEventListener('wheel', wheel, { passive: false }); return () => { seen.disconnect(); e.removeEventListener('wheel', wheel); }; }, []);
  useEffect(show, [open, children?.length]);
  return html`<nav class="tabs" aria-label=${label} ref=${strip} onScroll=${look}>${children}</nav>`;
}

// Calls to the hub

const listeners = new Set();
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
async function request(method, path, body) {
  const form = body instanceof FormData;
  let answer;
  try {
    answer = await fetch(`/api/${path}`, {
      method, headers: { 'X-Kairos': '1', ...(body && !form ? { 'Content-Type': 'application/json' } : {}) },
      body: form ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch { throw Object.assign(new Error('The factory does not answer. Is the server on?'), { status: 0 }); }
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
  const tell = (topics) => listeners.forEach((one) => one(topics));
  let source = null, again = null, pause = 2000, over = false, opened = false;
  const open = () => {
    clearTimeout(again);
    source?.close();
    source = new EventSource('/api/news');
    // The browser's own `open` comes first, with no data; then the hub's `open`, with its version. Only the hub's
    // counts. The first one asks for nothing: the page has just fetched what it shows. A later one may have
    // missed news, so everything is fetched again.
    source.addEventListener('open', (event) => {
      pause = 2000; onLive(true);
      if (!event.data) return;
      onVersion(JSON.parse(event.data).version);
      if (opened) tell([['*', '*']]);
      opened = true;
    });
    source.onmessage = (event) => tell(JSON.parse(event.data));
    // A browser gives up for good when the hub answers with an error, as while it restarts. Then ask again.
    // It does not say which error. One ordinary request does: on 401 they may not come in, and the page closes. On
    // anything else, as 503 when the hub cannot check who they are just now, it stays and asks again.
    source.onerror = () => { onLive(false); if (!over) call('GET', 'overview').catch(() => {}); if (!over && source.readyState === EventSource.CLOSED) { again = setTimeout(open, pause); pause = Math.min(pause * 2, 30000); } };
  };
  const back = () => { if (!document.hidden && source.readyState === EventSource.CLOSED) open(); };
  open();
  document.addEventListener('visibilitychange', back);
  return () => { over = true; clearTimeout(again); document.removeEventListener('visibilitychange', back); source.close(); };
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
  want.current = path;
  const fetchIt = useCallback(async () => {
    if (!path) return;
    const mine = ++asked.current;
    const counts = () => want.current === path && mine > shown.current && !!(shown.current = mine);
    try { const data = await call('GET', path); if (counts()) set({ path, data, error: null }); }
    catch (error) { if (counts()) set((old) => ({ path, data: old.path === path ? old.data : null, error })); }
  }, [path]);
  useEffect(() => {
    fetchIt();
    let timer = null;
    const heard = (news) => {
      if (timer || !news.some(([p, t]) => p === '*' || ((p === project || p === '' || !project) && topics.includes(t)))) return;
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
  if (to === now) return;
  history[replace ? 'replaceState' : 'pushState'](null, '', to);
  dispatchEvent(new PopStateEvent('popstate'));
}
const plain = (part) => { try { return decodeURIComponent(part); } catch { return part; } }; // a malformed one stays as it was typed
export function useAddress() {
  const [now, set] = useState(location.pathname + location.search);
  useEffect(() => { const moved = () => set(location.pathname + location.search); addEventListener('popstate', moved); return () => removeEventListener('popstate', moved); }, []);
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

// One question, with its answers for whoever may give one. Once it is answered it keeps its place and its height:
// its answers stay in their space but cannot be pressed, and the line of the answer lies over them (see stays.js).
// The keyboard focus goes to the card, since the buttons it had can no longer be used.
export function Ask({ ask, where }) {
  const [words, set] = useState('');
  const [busy, setBusy] = useState(false);
  const card = useRef(null);
  const sent = useRef(false);
  useEffect(() => { if (sent.current && ask.on_its_way) { sent.current = false; card.current?.focus({ preventScroll: true }); } }, [ask.on_its_way]);
  const answer = async (text) => { if (!text.trim()) return; sent.current = true; setBusy(true); const done = await act('POST', `asks/${ask.id}`, { answer: text }); setBusy(false); if (!done) sent.current = false; };
  const permission = ask.kind === 'permission';
  const said = !!ask.on_its_way;
  return html`<article class="ask" data-ask=${ask.id} tabIndex=${-1} ref=${card}>
    <div class="row"><${Icon} name=${permission ? 'lock' : 'hand'} cls="c-bronze" /><span class="dim cut">${where ? `${where} · ` : ''}${ask.number ? `Question ${ask.number} · ` : ''}${ask.by} · ${ago(ask.at)}</span><span class="grow"></span>
      ${ask.ticket && html`<a class="chip mono" href=${`/p/${ask.project}/board/${ask.ticket}`}>${ask.ticket}</a>`}</div>
    <h3>${ask.question}</h3>
    ${ask.advice && (permission ? html`<pre>${ask.advice}</pre>` : html`<p class="advice">${ask.advice}</p>`)}
    ${ask.refused && !said && html`<p class="refused" role="alert"><${Icon} name="triangle-alert" cls="c-trouble" /> Not sent: ${ask.refused}</p>`}
    <div class=${said ? 'answers said' : 'answers'}>
      ${!ask.yours && html`<p class="faint">${ask.owners ? 'This one is for the owner.' : 'This waits for the owner or a member.'}</p>`}
      ${ask.yours && ask.options.map((one, i) => { const advised = one === ask.advised; return html`<button class="opt" disabled=${busy} onClick=${() => answer(one)}><span class="num">${i + 1}</span><span><b>${one}</b>${advised && html`<span class="advised">Advised</span>`}${ask.explains?.[i] && html`<small>${ask.explains[i]}</small>`}</span></button>${ask.steps?.[i] && html`<div class="steps"><small>What you do when you pick this</small><pre>${ask.steps[i]}</pre></div>`}`; })}
      ${ask.yours && !permission && html`<form class="opt" onSubmit=${(e) => { e.preventDefault(); answer(words); }}><span class="num">${ask.options.length + 1}</span><input aria-label="Your own answer" placeholder="Something else" value=${words} onInput=${(e) => set(e.target.value)} />${words.trim() && html`<button class="btn" disabled=${busy}>Send</button>`}</form>`}
      ${ask.chat && ask.number > 0 && !permission && !said && html`<a class="about" href=${`/p/${ask.project}/board?chat=1&about=${ask.id}`}><${Icon} name="message-square" size=${14} />Ask about this</a>`}
      ${said && html`<p class="onway" role="status"><${Icon} name="clock" cls="c-bronze" /> Answered: ${ask.answer}. ${ask.heard ? 'A session heard it.' : ask.nobody ? 'No session waits for this answer any more.' : `On its way: ${ask.waits || 'it waits for its session to take it'}.`}</p>`}
    </div>
  </article>`;
}
