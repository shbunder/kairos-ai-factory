// Kairos's field: he stands in it with one line, and it finds tickets, documents and pages. It is in the same place on
// every page. It opens only when somebody presses it or Ctrl K, never by itself.
import { html, useState, useEffect, useLayoutEffect, useRef, Icon, call, go, mayRule } from './lib.js';
import { Talos } from './talos.js';
import { PAGES } from './bar.js';
import { FINDS } from './face.js';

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

function Finder({ face, close, project, projects, screens, owner }) {
  const [words, setWords] = useState('');
  const [everywhere, setEverywhere] = useState(false);
  const [found, setFound] = useState([]);
  const [failed, setFailed] = useState('');
  const [at, setAt] = useState(0);
  const box = useRef(null), input = useRef(null);
  const scope = everywhere ? null : project;
  useEffect(() => { input.current.focus({ preventScroll: true }); }, [everywhere]);
  useEffect(() => {
    setAt(0); setFailed('');
    if (!words.trim()) { setFound([]); return; }
    let live = true;
    const timer = setTimeout(async () => { try { const rows = await call('GET', `search?words=${encodeURIComponent(words)}&project=${scope?.id || ''}`); if (live) setFound(rows); } catch (problem) { if (live) { setFound([]); setFailed(problem.message); } } }, 120);
    return () => { live = false; clearTimeout(timer); };
  }, [words, scope?.id]);
  useEffect(() => { const away = (e) => { if (!box.current.contains(e.target)) close(); }; for (const kind of ['mousedown', 'focusin']) addEventListener(kind, away); return () => { for (const kind of ['mousedown', 'focusin']) removeEventListener(kind, away); }; }, []);

  const name = (id) => projects.find((p) => p.id === id)?.name || id;
  const typed = words.trim().toLowerCase();
  const pages = pagesOf({ project, projects, screens, owner }).filter((one) => one.title.toLowerCase().includes(typed));
  const AT = { doc: 'docs', ticket: 'board', page: 'screens' };
  const ofHub = found.map((f) => ({ to: `/p/${f.project}/${AT[f.kind]}/${f.ref}`, title: f.title, part: f.part, what: f.kind === 'page' ? `Page of ${name(f.project)}` : [f.kind === 'doc' && 'Document', !scope && name(f.project)].filter(Boolean).join(', ') }));
  // Pages first: they are known at once, so the row that is lit does not move when the hub answers. Each one once.
  const rows = [...pages, ...(typed ? ofHub : []).filter((one) => !pages.some((p) => p.to === one.to))];
  const pick = (row) => { if (row) { close(); go(row.to); } };
  const keys = {
    ArrowDown: () => setAt(Math.min(at + 1, rows.length - 1)), ArrowUp: () => setAt(Math.max(at - 1, 0)), Enter: () => pick(rows[at]),
  };
  return html`<div class="sheet-of" role="dialog" aria-label="Kairos" ref=${box} onKeyDown=${(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } }}>
    <div class="asked"><${Talos} face=${face} />${scope && html`<button type="button" class="scope" title="Find in all projects" aria-label=${`Only in ${scope.name}. Find in all projects`} onClick=${() => setEverywhere(true)}><span class="cut">${scope.name}</span><${Icon} name="x" size=${12} width=${2} /></button>`}
      <input ref=${input} role="combobox" aria-expanded="true" aria-controls="found" aria-activedescendant=${rows.length ? `found-${at}` : undefined} aria-label="Find tickets, documents and pages" placeholder="Find tickets, documents and pages" value=${words} onInput=${(e) => setWords(e.target.value)}
        onKeyDown=${(e) => { if (keys[e.key] && !e.isComposing) { e.preventDefault(); keys[e.key](); } }} />
      <button type="button" class="tool" aria-label="Close" title="Close (Esc)" onClick=${close}><${Icon} name="x" /></button></div>
    <p class="dim">${typed ? 'Found' : 'Pages'}</p>
    ${failed && html`<p class="c-trouble" role="alert">${failed}</p>`}
    <ul role="listbox" id="found" aria-label=${typed ? 'Found' : 'Pages'}>${rows.map((r, i) => html`<li key=${r.to} id=${`found-${i}`} role="option" aria-selected=${String(i === at)} ref=${(el) => i === at && el?.scrollIntoView({ block: 'nearest' })} onMouseMove=${() => at !== i && setAt(i)} onClick=${() => pick(r)}><span class="cut title">${r.title}</span><span class="cut grow dim">${r.part}</span><span class="dim cut what">${r.what}</span></li>`)}</ul>
    ${!rows.length && !failed && html`<p class="dim">Nothing found</p>`}</div>`;
}
