// Kairos's field: he stands in it with one line, and it finds tickets, documents and pages,
// and does what the buttons do (acts.js). It is in the same place on every page. It opens only when somebody presses it or Ctrl K, never by itself.
import { html, useState, useEffect, useLayoutEffect, useRef, Icon, useData, call, go, mayRule } from './lib.js';
import { Talos } from './talos.js';
import { PAGES } from './bar.js';
import { FINDS } from './face.js';
import { toDo, meant, carryOut } from './acts.js';
import { typed as draft } from './typed.js';

const KEY = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform || '') ? '⌘K' : 'Ctrl K';

export function Field({ face, line, open, set, ...more }) {
  const button = useRef(null);
  const before = useRef(null); // where the keyboard was: it goes back there when he closes
  useLayoutEffect(() => { // at once, so that the next key goes there
    if (open) return;
    // Not when somebody pressed something else, which has the keyboard already.
    if (before.current?.isConnected && [null, document.body].includes(document.activeElement)) before.current.focus({ preventScroll: true });
    before.current = null;
  }, [open]);
  if (open && !before.current) before.current = document.activeElement === document.body ? button.current : document.activeElement;
  return html`<div class="kairos ${open ? 'open' : ''}">
    <button type="button" class="field-of" ref=${button} aria-haspopup="dialog" aria-expanded=${String(open)} aria-label=${line === FINDS ? line : `${line}. ${FINDS}`} aria-keyshortcuts="Control+K Meta+K" title=${line} onClick=${() => set(true)}><${Talos} face=${face} /><span class="cut grow line">${line}</span>${!line.startsWith(FINDS) && html`<span class="hint">Find</span>`}<kbd>${KEY}</kbd></button>
    ${open && html`<${Finder} face=${face} close=${() => set(false)} ...${more} />`}</div>`;
}

// The pages there are, each with what it is. Those of the project you look at come first.
function pagesOf({ project, projects, screens, owner }) {
  const base = project && `/p/${project.id}`;
  return [
    ...(project ? [
      ...PAGES.map(([id, title]) => ({ to: `${base}/${id}`, title, what: project.name })),
      { to: `${base}/screens/links`, title: 'Links', what: project.name },
      ...screens.map((s) => ({ to: `${base}/screens/${s.id}`, title: s.title, what: `Page of ${project.name}` })),
      ...(mayRule(project) ? [{ to: `${base}/settings`, title: `Settings of ${project.name}`, what: 'Settings' }, ...['Flow', 'Agents', 'Jobs'].map((title) => ({ to: `${base}/settings/${title.toLowerCase()}`, title, what: `Settings of ${project.name}` })), { to: `${base}/settings/branches`, title: 'Branches', what: `Settings of ${project.name}` }] : []),
    ] : []),
    ...projects.filter((p) => p.id !== project?.id).map((p) => ({ to: `/p/${p.id}/board`, title: p.name, what: 'Project' })),
    { to: '/', title: 'All projects', what: '' }, { to: '/settings', title: 'Settings', what: 'You, your devices and machines' }, ...(owner ? [{ to: '/settings/people', title: 'People', what: 'Settings' }] : []), { to: '/settings/claude-code', title: 'Claude Code', what: 'Settings' },
  ];
}

// The word for the page you look at, beside the name of the project.
function pageWord(at, screens) {
  if (at[2] === 'screens') return screens.find((s) => s.id === at[3])?.title || 'Links';
  if (at[3] && at[2] === 'board') return at[3];
  return PAGES.find(([id]) => id === (at[2] || 'board'))?.[1] || 'Settings';
}

const FEW = 4, SOME = 5; // of what you can do: with nothing typed, and beside what is found
const CALM = 400; // milliseconds in which a second tap was still meant for the row that stood there before

// What stops or changes something asks once more. The keyboard is on the way back, so that Enter alone does nothing.
function Sure({ row, yes, no }) {
  const [busy, setBusy] = useState(false);
  const back = useRef(null), came = useRef(Date.now());
  useLayoutEffect(() => { back.current.focus({ preventScroll: true }); }, []); // at once, so that the next key goes there
  const { says, yes: word } = row.one.asks(row.on);
  const go = async () => { if (busy || Date.now() - came.current < CALM) return; setBusy(true); await yes(); };
  const step = (e) => { if (['ArrowLeft', 'ArrowRight'].includes(e.key)) { e.preventDefault(); [...e.currentTarget.children].find((one) => one !== document.activeElement)?.focus(); } };
  return html`<div class="sure" role="alertdialog" aria-labelledby="sure-what" aria-describedby="sure-says">
    <h2 id="sure-what">${row.title}</h2><p id="sure-says">${says}</p>
    <div class="row" onKeyDown=${step}><button type="button" class="btn main-act" disabled=${busy} onClick=${go}>${word}</button><button type="button" class="btn quiet" ref=${back} onClick=${no}>Leave it</button></div></div>`;
}

function Finder({ face, close, project, at, overview, asks, screens, talking, talk }) {
  const { projects, sessions, me, shares } = overview;
  const [words, setWords] = useState('');
  const [everywhere, setEverywhere] = useState(false);
  const [found, setFound] = useState([]);
  const [failed, setFailed] = useState('');
  const [lit, setLit] = useState(null); // the row that was chosen; until then the first one is lit
  const [asking, setAsking] = useState(null); // the row that asks once more
  const box = useRef(null), input = useRef(null);
  const scope = everywhere ? null : project;
  const only = words.trimStart().startsWith('>'); // only what you can do
  const said = (only ? words.trimStart().slice(1) : words).trim();
  const typed = said.toLowerCase();
  useEffect(() => { if (!asking) input.current.focus({ preventScroll: true }); }, [everywhere, asking]);
  useEffect(() => {
    setLit(null); setFailed('');
    if (!said || only) { setFound([]); return; }
    let live = true;
    const timer = setTimeout(async () => { try { const rows = await call('GET', `search?words=${encodeURIComponent(said)}&project=${scope?.id || ''}`); if (live) setFound(rows); } catch (problem) { if (live) { setFound([]); setFailed(problem.message); } } }, 120);
    return () => { live = false; clearTimeout(timer); };
  }, [said, only, scope?.id]);
  useEffect(() => { const away = (e) => { if (e.target.isConnected && !box.current.contains(e.target)) close(); }; for (const kind of ['mousedown', 'focusin']) addEventListener(kind, away); return () => { for (const kind of ['mousedown', 'focusin']) removeEventListener(kind, away); }; }, []);

  // What you can do, first with what you look at: the ticket, the session or the page that is open.
  const key = scope && at[2] === 'board' ? at[3] : '';
  const { data: ticket } = useData(key ? `projects/${scope.id}/tickets/${key}` : null, scope?.id, ['tickets', 'sessions', 'projects']);
  const can = toDo({
    project: scope, projects, sessions, machines: overview.machines, asks, shares: shares || [], owner: me.owner, talking, talk, ticket,
    editing: !!(ticket && draft(`${me.id} ${scope.id} edit/${ticket.key}`)),
    session: scope && at[2] === 'sessions' ? at[3] : '', links: scope && at[2] === 'screens' && at[3] === 'links',
    screen: scope && at[2] === 'screens' ? screens.find((s) => s.id === at[3]) : null,
  });
  const fits = only || typed ? can.filter((row) => meant(row, typed, only)) : can.filter((row) => row.near < 2);
  const does = only ? fits : fits.slice(0, typed ? SOME : FEW);

  const name = (id) => projects.find((p) => p.id === id)?.name || id;
  const pages = only ? [] : pagesOf({ project: scope, projects, screens: scope ? screens : [], owner: me.owner }).filter((one) => one.title.toLowerCase().includes(typed) && !does.some((row) => row.to === one.to));
  const AT = { doc: 'docs', ticket: 'board', page: 'screens' };
  const ofHub = found.map((f) => ({ to: `/p/${f.project}/${AT[f.kind]}/${f.ref}`, title: f.title, part: f.part, what: f.kind === 'page' ? `Page of ${name(f.project)}` : [f.kind === 'doc' && 'Document', !scope && name(f.project)].filter(Boolean).join(', ') }));
  // Pages first: they are known at once, so the row that is lit does not move when the hub answers. Each one once.
  const finds = [...pages, ...(typed && !only ? ofHub : []).filter((one) => !pages.some((p) => p.to === one.to))].map((one) => ({ ...one, key: one.to }));
  const rows = [...does, ...finds];
  const on = Math.max(0, rows.findIndex((row) => row.key === lit));
  const sure = asking && can.find((row) => row.key === asking); // gone when it can no longer be done
  const pick = (row) => {
    if (!row) return;
    if (row.one?.asks) { setLit(row.key); setAsking(row.key); return; }
    close();
    if (row.one) carryOut(row); else go(row.to);
  };
  const keys = {
    ArrowDown: () => setLit(rows[Math.min(on + 1, rows.length - 1)]?.key), ArrowUp: () => setLit(rows[Math.max(on - 1, 0)]?.key), Enter: () => pick(rows[on]),
  };
  const group = (title, list, from, more) => list.length > 0 && html`<div role="group" aria-label=${title}>
    <p class="dim" aria-hidden="true"><span>${title}</span>${more && html`<span>${more}</span>`}</p>
    <ul role="presentation">${list.map((r, i) => html`<li key=${r.key} id=${`found-${from + i}`} role="option" aria-selected=${String(from + i === on)} ref=${(el) => from + i === on && el?.scrollIntoView({ block: 'nearest' })} onMouseMove=${() => from + i !== on && setLit(r.key)} onClick=${() => pick(r)}><span class="cut title ${r.tone || ''}">${r.title}</span><span class="cut grow dim">${r.part}</span><span class="dim cut what">${r.what}</span></li>`)}</ul></div>`;
  return html`<div class="sheet-of" role="dialog" aria-label="Kairos" ref=${box} onKeyDown=${(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } }}>
    <div class="asked"><${Talos} face=${face} />${scope && html`<button type="button" class="scope" title="What you look at. Press it to look in all projects" aria-label=${`You look at ${scope.name}, ${pageWord(at, screens)}. Look in all projects`} onClick=${() => { setAsking(null); setEverywhere(true); }}><span class="cut">${scope.name}, ${pageWord(at, screens)}</span><${Icon} name="x" size=${12} width=${2} /></button>`}
      <input ref=${input} role="combobox" aria-expanded=${String(!sure)} aria-controls="found" aria-activedescendant=${rows.length && !sure ? `found-${on}` : undefined} aria-label=${FINDS} placeholder=${FINDS} value=${words} onInput=${(e) => { setAsking(null); setWords(e.target.value); }}
        onKeyDown=${(e) => { if (keys[e.key] && !e.isComposing && !sure) { e.preventDefault(); if (e.key !== 'Enter' || !e.repeat) keys[e.key](); } }} />
      <button type="button" class="tool" aria-label="Close" title="Close (Esc)" onClick=${close}><${Icon} name="x" /></button></div>
    ${sure ? html`<${Sure} key=${sure.key} row=${sure} yes=${async () => { await carryOut(sure); close(); }} no=${() => setAsking(null)} />` : html`
    ${failed && html`<p class="c-trouble" role="alert">${failed}</p>`}
    <div role="listbox" id="found" aria-label=${typed ? 'What you can do, and what is found' : 'What you can do, and pages'}>
      ${group('Do', does, 0, typed && fits.length > does.length && `${does.length} of ${fits.length}. A > first shows all`)}
      ${group(typed ? 'Found' : 'Pages', finds, does.length)}</div>
    ${!rows.length && !failed && html`<p class="dim" role="status">${only ? 'Nothing you can do is called that' : 'Nothing found'}</p>`}`}</div>`;
}
