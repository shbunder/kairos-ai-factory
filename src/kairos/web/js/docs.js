// The project's documents: a tree beside the text, every version kept.
import { html, useState, useMemo, useEffect, useRef, Icon, useData, call, act, go, ago, moment, Markdown, remembered, toast, Dialog, Problem, mayChange, mayRule, useTyped } from './lib.js';
import { Changed, MINE, LATE } from './changed.js';
import { Screen } from './screens.js';

function grow(docs) {
  const root = { folders: {}, docs: [] };
  for (const doc of docs) { const parts = doc.path.split('/'); let at = root; for (const part of parts.slice(0, -1)) at = at.folders[part] ||= { folders: {}, docs: [] }; at.docs.push(doc); }
  return root;
}
const words = (path) => { const s = path.replace(/[-_]/g, ' '); return s[0].toUpperCase() + s.slice(1); };

function Folder({ node, open, base, depth = 0, path = '', project }) {
  return html`${node.docs.map((d) => html`<a key=${d.path} class="item row ${open === d.path ? 'on' : ''}" style=${`padding-left:${10 + depth * 16}px;display:flex`} href=${`${base}/${d.path}`}><${Icon} name="file-text" size=${14} cls="faint" /><span class="cut" title=${d.title}>${d.title}</span></a>`)}
    ${Object.entries(node.folders).map(([name, inside]) => html`<${Branch} key=${name} name=${name} node=${inside} open=${open} base=${base} depth=${depth} path=${`${path}${name}/`} project=${project} />`)}`;
}
function Branch({ name, node, open, base, depth, path, project }) {
  const [shut, set] = remembered(`docs.${project}.${path}`, depth > 0);
  const count = (n) => n.docs.length + Object.values(n.folders).reduce((sum, f) => sum + count(f), 0);
  const showing = !shut || (open || '').startsWith(path);
  return html`<button class="item row" style=${`padding-left:${10 + depth * 16}px;display:flex`} aria-expanded=${String(showing)} onClick=${() => set(!shut)}><${Icon} name=${showing ? 'chevron-down' : 'chevron-right'} size=${14} cls="faint" /><b class="cut grow" style="font-weight:600">${words(name)}</b><small>${count(node)}</small></button>${showing && html`<${Folder} node=${node} open=${open} base=${base} depth=${depth + 1} path=${path} project=${project} />`}`;
}

// `links`: the links are open. Every project has them, so they stand at the end of this list.
export function Docs({ project, part, overview, links }) {
  const base = `/p/${project.id}/docs`;
  const open = part.join('/');
  const { data, error } = useData(`projects/${project.id}/docs`, project.id, ['docs']);
  const [adding, setAdding] = useState(false);
  const [find, setFind] = useState('');
  const tree = useMemo(() => grow((data || []).filter((d) => !find || `${d.title} ${d.path}`.toLowerCase().includes(find.toLowerCase()))), [data, find]);
  if (!data) return html`<${Problem} error=${error} />`;
  return html`<div class="split ${open || links ? 'open' : ''}"><nav class="tree" aria-label="Documents">
      <div class="row" style="padding:2px 2px 8px"><input class="field grow" placeholder="Find a document" aria-label="Find a document" value=${find} onInput=${(e) => setFind(e.target.value)} />${mayChange(project) && html`<button class="tool" title="New document" aria-label="New document" onClick=${() => setAdding(true)}><${Icon} name="plus" /></button>`}</div>
      ${!data.length && html`<div class="empty" style="padding:18px 8px"><h2>No documents yet</h2><p>Design, decisions, research, how you work: what used to be in a wiki or in the repository goes here.</p></div>`}
      <${Folder} node=${tree} open=${open} base=${base} project=${project.id} />
      ${'links'.includes(find.toLowerCase()) && html`<h2 class="cap">Elsewhere</h2><a class="item ${links ? 'on' : ''}" aria-current=${links ? 'page' : undefined} href=${`/p/${project.id}/screens/links`}>Links</a>`}</nav>
    <section>${links ? html`<${Screen} project=${project} id="links" />` : open ? html`<${Doc} key=${open} project=${project} path=${open} base=${base} me=${overview.me?.id} />` : html`<div class="page"><div class="empty"><h2>Pick a document</h2><p>Every version is kept, whoever wrote it. Sessions read and write the same documents.</p></div></div>`}</section>
    ${adding && html`<${NewDoc} project=${project} base=${base} close=${() => setAdding(false)} />`}</div>`;
}

// The hub has the rule for a name. It is asked before the text is written, and what it refuses stays here to be changed.
function NewDoc({ project, base, close }) {
  const [path, set] = useState('');
  const [refused, setRefused] = useState('');
  const [asking, setAsking] = useState(false);
  const here = useRef(true); // closed while the hub was asked: the answer then leads nowhere
  useEffect(() => () => { here.current = false; }, []);
  const write = async () => {
    if (asking) return;
    setAsking(true);
    try { await call('GET', `projects/${project.id}/doc-name?path=${encodeURIComponent(path)}`); }
    catch (problem) { setRefused(problem.message); setAsking(false); return; }
    if (here.current) { close(); go(`${base}/${path.split('/').map(encodeURIComponent).join('/')}?new`); }
  };
  return html`<${Dialog} title="New document" close=${close} onSubmit=${write}>
    <label class="lab"><span>Where it goes</span><input class="field mono" placeholder="decisions/why-we-use-sqlite" aria-invalid=${refused ? 'true' : undefined} aria-describedby=${refused ? 'refused-name' : undefined} readOnly=${asking} value=${path} onInput=${(e) => { set(e.target.value.replace(/\s+/g, '-')); setRefused(''); }} /></label>
    ${refused && html`<p id="refused-name" class="c-trouble" role="alert">${refused}</p>`}
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!path || asking}>Write it</button></div><//>`;
}

function Doc({ project, path, base, me }) {
  const api = `projects/${project.id}/docs/${path}`;
  const { data: doc, error, again } = useData(api, project.id, ['docs']);
  const fresh = new URLSearchParams(location.search).has('new');
  // An edit: its `text`, and `from`, the version it was made on. It is kept from the first change on, also when the page is left.
  const [kept, keep] = useTyped(`${me} ${project.id} docs/${path}`);
  const [opened, setOpened] = useState(null);
  const editing = kept || opened;
  const text = editing ? editing.text : null;
  const stop = () => { keep(null); setOpened(null); };
  const [old, setOld] = useState(null); // the version picked in the history: its text comes when it is opened
  const { data: picked } = useData(old ? `projects/${project.id}/doc-versions/${old.version}/${path}` : null, project.id, []);
  const [past, setPast] = useState(false);
  const missing = error?.status === 404;
  useEffect(() => { if (missing && fresh && text === null) setOpened({ text: `# ${words(path.split('/').at(-1))}\n\n`, from: 0 }); }, [missing]);
  if (error && !(missing && text !== null) && !doc) return html`<${Problem} error=${error} />`;
  if (!doc && text === null) return null;
  const now = missing ? 0 : doc?.version ?? editing.from; // the version there is now; 0 for none
  const clash = !!editing && now !== editing.from && (missing || doc.body !== text);
  const save = async () => {
    try { await call('PUT', api, { body: text, version: now }); stop(); go(`${base}/${path}`, true); again(); }
    catch (problem) { if (problem.status === 409) await again(); toast.say(problem.status === 409 ? LATE : problem.message, 'trouble'); }
  };
  const shown = old ? { ...old, updated: old.at, body: picked?.body ?? '' } : doc;
  const writes = mayRule(project) || (mayChange(project) && !path.startsWith('roles/'));
  return html`<div class="head"><a class="tool phone-only" aria-label="All documents" href=${base}><${Icon} name="chevron-left" size=${18} /></a><h1 class="cut">${words(path.split('/').at(-1))}</h1><span class="mono faint cut grow">${path}</span>
      ${text !== null ? html`<button class="btn main-act" onClick=${save}>${clash ? MINE : 'Save'}</button><button class="btn quiet" onClick=${() => { stop(); if (!doc) go(base); }}>Cancel</button>` : html`
        <button class="btn quiet" aria-pressed=${String(past)} onClick=${() => { setPast(!past); setOld(null); }}><${Icon} name="history" size=${14} /><span class="wide-only">Version ${shown.version}</span></button>
        ${!writes ? '' : old ? html`<button class="btn" disabled=${!picked} onClick=${() => { setOpened({ text: picked.body, from: doc.version }); setOld(null); setPast(false); }}>Bring this one back</button>` : html`<button class="btn" onClick=${() => setOpened({ text: doc.body, from: doc.version })}><${Icon} name="pencil" size=${14} />Edit</button>`}`}</div>
    ${clash && html`<${Changed} what="This document" now=${missing ? [] : [['Its text', doc.body]]} gone=${missing} />`}
    <div class="scroll" style="display:flex">
      ${text !== null ? html`<textarea class="field code" aria-label="The document, in Markdown" style="flex:1;border:0;border-radius:0;padding:28px 36px;resize:none;background:var(--surface);line-height:21px" value=${text} onInput=${(e) => keep({ text: e.target.value, from: editing.from })} onKeyDown=${(e) => { if (e.key === 's' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); } }}></textarea>`
      : html`<article class="doc grow">${!/^\s*#\s/.test(shown.body) && html`<h1 style="font-size:24px;line-height:32px;margin-bottom:16px">${shown.title}</h1>`}<${Markdown} text=${shown.body} /><p class="faint" style="margin-top:40px;">${shown.by}, ${moment(shown.updated || shown.at)}</p></article>`}
      ${past && text === null && html`<aside style="flex:none;width:210px;background:var(--container);padding:10px 8px;overflow:auto">${doc.history.map((v) => html`<button class="item ${(old?.version ?? doc.version) === v.version ? 'on' : ''}" onClick=${() => setOld(v.version === doc.version ? null : v)}><span class="name">Version ${v.version}</span><small>${v.by}, ${ago(v.at)}</small></button>`)}</aside>`}
    </div>`;
}
