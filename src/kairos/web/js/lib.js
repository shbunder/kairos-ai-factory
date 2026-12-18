// Small things every page uses: icons, words for time, Markdown, data that keeps itself fresh.
import { html, useState, useEffect, useRef, useCallback } from '/web/vendor/preact-htm.js';
import { marked } from '/web/vendor/marked.js';
import DOMPurify from '/web/vendor/purify.js';
import { ICONS } from '/web/vendor/icons.js';

export * from '/web/vendor/preact-htm.js';

export const Icon = ({ name, size = 16, width = 1.6, cls = '' }) =>
  html`<svg class=${cls} width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width=${width} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
    dangerouslySetInnerHTML=${{ __html: ICONS[name] || ICONS['app-window'] }} />`;

// A Corinthian helmet that is also the face of a robot. Its eyes tell how the factory is.
export const Helmet = ({ size = 24 }) => html`<svg width=${size} height=${size} viewBox="0 0 32 32" aria-hidden="true">
  <path fill="currentColor" fill-rule="evenodd" d="M14.6 2.2h2.800v2.100C23 4.900 26.600 9 26.600 15v7.200c0 2.600-2.400 5-6.600 7l-2.400.6V19.400h-3.200v10.400l-2.400-.6c-4.200-2-6.600-4.400-6.600-7V15C5.400 9 9 4.900 14.600 4.300zM8 14.600c.4 3 2.200 4.500 6.400 4.500v-2.200C13 14.600 10.600 13.700 8 14.600zm16 0c-2.600-.9-5 0-6.400 2.300v2.200c4.200 0 6-1.500 6.400-4.500z" />
  <path class="eye" d="M9.600 15.600c1.500-.2 2.800.5 3.500 1.700-1.800-.1-3-.6-3.500-1.700zm12.800 0c-1.500-.2-2.800.5-3.500 1.700 1.800-.1 3-.6 3.500-1.700z" />
</svg>`;

export const MACHINE = { server: 'server', laptop: 'laptop', computer: 'monitor' };
export const ROLE = { builder: 'hammer', reviewer: 'scan-eye', tester: 'flask-conical', lander: 'git-merge', orchestrator: 'compass' };

// An agent or a person: whoever has a session or a ticket.
export const whoIcon = (who) => (who?.kind === 'person' ? 'user' : ROLE[who?.id] || 'bot');
export const DOING = (s) => s.doing || 'No ticket taken';

// What somebody may do in a project. The hub decides; the page only leaves out what it would refuse.
export const mayChange = (project) => project.role !== 'guest';
export const mayRule = (project) => project.role === 'owner';

// The same conversation, in the Claude app.
export const Open = ({ s, quiet }) => s.address && html`<a class="btn ${quiet ? 'quiet' : ''}" href=${s.address} target="_blank" rel="noreferrer" title=${s.seen_as ? `In the Claude app it is called ${s.seen_as}` : ''}><${Icon} name="external-link" size=${13} />Open in Claude</a>`;
export function whyNoLink(s, machines) {
  const m = machines.find((x) => x.id === s.machine);
  if (!s.ours) return `Opened by hand, so Kairos does not know its address. With Remote Control on, the Claude app lists it${s.name ? ` as ${s.name}` : ' by its folder'}.`;
  if (m?.report.shows === false) return 'Not in the Claude app: this machine has no tmux, so its sessions run hidden.';
  return ['ended', 'failed'].includes(s.state) ? 'It never said where the Claude app shows it.' : 'It has not said yet where the Claude app shows it.';
}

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

// Calls to the hub

const listeners = new Set();
export const toast = { show: null, say(text, kind = '') { this.show?.({ text, kind, at: Date.now() }); } };

export async function call(method, path, body) {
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
export function listen(onLive) {
  const tell = (topics) => listeners.forEach((one) => one(topics));
  let source = null, again = null, pause = 2000, over = false;
  const open = () => {
    clearTimeout(again);
    source?.close();
    source = new EventSource('/api/news');
    source.addEventListener('open', () => { pause = 2000; onLive(true); tell([['*', '*']]); });
    source.onmessage = (event) => tell(JSON.parse(event.data));
    // A browser gives up for good when the hub answers with an error, as while it restarts. Then ask again.
    source.onerror = () => { onLive(false); if (!over && source.readyState === EventSource.CLOSED) { again = setTimeout(open, pause); pause = Math.min(pause * 2, 30000); } };
  };
  const back = () => { if (!document.hidden && source.readyState === EventSource.CLOSED) open(); };
  open();
  document.addEventListener('visibilitychange', back);
  return () => { over = true; clearTimeout(again); document.removeEventListener('visibilitychange', back); source.close(); };
}

// Data from `path`, fetched again when one of `topics` changes in `project`.
export function useData(path, project = '', topics = []) {
  const [got, set] = useState({ path: null, data: null, error: null });
  const want = useRef(path);
  want.current = path;
  const fetchIt = useCallback(async () => {
    if (!path) return;
    try { const data = await call('GET', path); if (want.current === path) set({ path, data, error: null }); }
    catch (error) { if (want.current === path) set((old) => ({ path, data: old.path === path ? old.data : null, error })); }
  }, [path]);
  useEffect(() => {
    fetchIt();
    let timer = null;
    const heard = (news) => {
      if (timer || !news.some(([p, t]) => p === '*' || ((p === project || p === '' || !project) && topics.includes(t)))) return;
      timer = setTimeout(() => { timer = null; fetchIt(); }, 120);
    };
    listeners.add(heard);
    return () => { listeners.delete(heard); clearTimeout(timer); };
  }, [fetchIt, project, topics.join()]);
  const fresh = got.path === path;
  return { data: fresh ? got.data : null, error: fresh ? got.error : null, again: fetchIt };
}

// Addresses

export function go(to, replace = false) {
  if (to === location.pathname + location.search) return;
  history[replace ? 'replaceState' : 'pushState'](null, '', to);
  dispatchEvent(new PopStateEvent('popstate'));
}
export function useAddress() {
  const [at, set] = useState(location.pathname);
  useEffect(() => { const moved = () => set(location.pathname); addEventListener('popstate', moved); return () => removeEventListener('popstate', moved); }, []);
  return at.split('/').filter(Boolean).map(decodeURIComponent);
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

export const Problem = ({ error }) => error && html`<div class="page"><div class="empty"><h2>This cannot be shown</h2><p>${error.message}</p></div></div>`;
export const Status = ({ state }) => html`<span class="dot ${state}" title=${state}></span>`;
export const STATE_WORDS = { queued: 'Waiting for the machine', starting: 'Starting', working: 'Working', waiting: 'Waits for you', held: 'Goes on when there is a place', idle: 'Quiet', ended: 'Finished', failed: 'Failed' };
export const Switch = ({ on, set, label }) => html`<button class="switch" type="button" role="switch" aria-checked=${String(!!on)} aria-label=${label} onClick=${() => set(!on)}></button>`;

export function Say({ onSay, hint, busy }) {
  const [text, set] = useState('');
  const box = useRef(null);
  const send = async () => { const said = text.trim(); if (!said || busy) return; set(''); if (box.current) box.current.style.height = 'auto'; if (!(await onSay(said))) set(said); };
  return html`<div class="say">
    <textarea ref=${box} rows="1" aria-label=${hint} placeholder=${hint} value=${text}
      onInput=${(e) => { set(e.target.value); e.target.style.height = 'auto'; e.target.style.height = `${e.target.scrollHeight}px`; }}
      onKeyDown=${(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } }}></textarea>
    <button aria-label="Send" disabled=${!text.trim() || busy} onClick=${send}><${Icon} name="arrow-up" size=${18} width=${2} /></button>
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

// One question, with its answers for whoever may give one.
export function Ask({ ask, where }) {
  const [words, set] = useState('');
  const [busy, setBusy] = useState(false);
  const answer = async (text) => { if (!text.trim()) return; setBusy(true); await act('POST', `asks/${ask.id}`, { answer: text }); setBusy(false); };
  const permission = ask.kind === 'permission';
  return html`<article class="ask">
    <div class="row"><${Icon} name=${permission ? 'lock' : 'hand'} cls="c-bronze" /><span class="dim cut">${where ? `${where} · ` : ''}${ask.by} · ${ago(ask.at)}</span><span class="grow"></span>
      ${ask.ticket && html`<a class="chip mono" href=${`/p/${ask.project}/board/${ask.ticket}`}>${ask.ticket}</a>`}</div>
    <h3>${ask.question}</h3>
    ${ask.advice && (permission ? html`<pre>${ask.advice}</pre>` : html`<p class="advice">${ask.advice}</p>`)}
    ${!ask.yours ? html`<p class="faint">${ask.owners ? 'This one is for the owner.' : 'This waits for the owner or a member.'}</p>` : html`<div class="answers">
      ${ask.options.map((one, i) => html`<button class="btn ${i === 0 && !permission ? 'main-act' : ''}" disabled=${busy} onClick=${() => answer(one)}>${one}</button>`)}
      ${!permission && html`<form onSubmit=${(e) => { e.preventDefault(); answer(words); }}><input class="field grow" aria-label="Your own answer" placeholder="Or answer in your own words" value=${words} onInput=${(e) => set(e.target.value)} /><button class="btn" disabled=${busy || !words.trim()}>Answer</button></form>`}
    </div>`}</article>`;
}
