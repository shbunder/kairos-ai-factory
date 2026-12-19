// The screens of a project: its links, and those it brought. Kairos draws scores, tables, galleries and text; a page draws itself.
import { Panels } from './panels.js';
import { withLead } from './leads.js';
import { html, useState, Icon, useData, act, go, Markdown, day, moment, Dialog, Problem, mayChange, mayRule } from './lib.js';

export const KIND_ICON = { scores: 'gauge', table: 'table-2', gallery: 'images', markdown: 'file-text', page: 'app-window', panels: 'layout-dashboard', links: 'link' };

export function Screen({ project, id }) {
  const [adding, setAdding] = useState(false);
  const { data: screen, error } = useData(`projects/${project.id}/screens/${id}`, project.id, ['screens']);
  if (!screen) return html`<${Problem} error=${error} />`;
  const api = `projects/${project.id}/screens/${id}`;
  const links = screen.kind === 'links';
  const keeper = project.team.find((one) => one.id === screen.settings.kept_by);
  const remove = async () => { if (confirm(`Remove the page ${screen.title}? You can bring it back in the project settings.`) && await act('DELETE', api)) go(`/p/${project.id}/board`); };
  const Kind = { scores: Scores, table: Table, gallery: Gallery, markdown: Text, links: Links }[screen.kind];
  const tools = html`${keeper && html`<span class="faint wide-only" title=${screen.settings.changes || ''}>Kept by ${keeper.name}</span>`}
      ${screen.settings.link && html`<a class="btn quiet" href=${safe(screen.settings.link)} target="_blank" rel="noreferrer">${screen.settings.link_title || 'Open'}<${Icon} name="external-link" size=${13} /></a>`}
      ${links && mayChange(project) && html`<button class="btn" onClick=${() => setAdding(true)}><${Icon} name="plus" size=${14} />Add a link</button>`}
      ${!screen.standard && mayRule(project) && html`<button class="btn quiet stop" onClick=${remove}>Remove</button>`}`;
  if (screen.kind === 'panels') return html`<${Panels} screen=${screen} project=${project} tools=${tools} />`;
  return html`<div class="head"><h1><${Icon} name=${screen.settings.icon || KIND_ICON[screen.kind]} size=${14} cls="dim" />${screen.title}</h1><span class="faint cut grow">${screen.settings.about}</span>${tools}</div>
    ${Kind ? html`<div class="scroll"><div class="page">${!screen.entries.length && screen.kind !== 'markdown' ? html`<div class="empty"><h2>Nothing here yet</h2><p>${links ? 'Claude artifacts, designs, dashboards: what belongs to this project and is kept elsewhere. You add links here, and sessions do with the tool post_to_screen.' : 'A session adds to this screen with the tool post_to_screen.'}</p></div>` : html`<${Kind} screen=${screen} project=${project} />`}</div></div>`
      : html`<iframe class="own ${screen.settings.style === 'kairos' ? 'kit' : ''}" title=${screen.title} sandbox="allow-scripts" src=${`/api/projects/${project.id}/screens/${id}/page?theme=${document.documentElement.dataset.theme}`}></iframe>`}
    ${adding && html`<${NewLink} api=${api} close=${() => setAdding(false)} />`}`;
}

function NewLink({ api, close }) {
  const [it, set] = useState({ link: '', title: '', text: '' });
  const put = (name) => (e) => set({ ...it, [name]: e.target.value });
  const add = async () => { if (await act('POST', `${api}/entries`, { link: it.link.trim(), title: it.title.trim(), text: it.text.trim() })) close(); };
  return html`<${Dialog} title="Add a link" close=${close} onSubmit=${add}>
    <label class="lab"><span>Address</span><input class="field" type="url" placeholder="https://claude.ai/artifact/…" value=${it.link} onInput=${put('link')} /></label>
    <label class="lab"><span>Name</span><input class="field" value=${it.title} onInput=${put('title')} /></label>
    <label class="lab"><span>What it is</span><textarea class="field" rows="2" value=${it.text} onInput=${put('text')}></textarea></label>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!it.link.trim() || !it.title.trim()}>Add</button></div><//>`;
}
const safe = (url) => (/^https?:\/\//.test(url || '') ? url : undefined);

function Scores({ screen }) {
  const runs = [...screen.entries].reverse();
  const [at, setAt] = useState(null);
  const run = runs.find((r) => r.id === at) || runs.at(-1);
  const before = runs[runs.indexOf(run) - 1];
  const was = Object.fromEntries((before?.data.items || []).map((i) => [i.name, i.passed]));
  const { passed, total, items = [], label, text } = run.data;
  const change = before ? passed - before.data.passed : 0;
  return html`<div class="score"><b>${passed}</b><span class="dim" style="font-size:20px">of ${total}</span>${change !== 0 && before.data.total === total && html`<span class="chip ${change > 0 ? 'alive' : 'trouble'}">${change > 0 ? `${change} better` : `${-change} worse`} than the run before</span>`}</div>
    <p class="dim">${label ? `${label}, ` : ''}${moment(run.at)}</p>${text && html`<p style="margin-top:8px;max-width:75ch">${text}</p>`}
    ${runs.length > 1 && html`<div class="runs" role="group" aria-label="Runs, oldest first">${runs.slice(-40).map((r) => html`<button key=${r.id} class=${r === run ? 'on' : ''} title=${`${r.data.label || day(r.at)}: ${r.data.passed} of ${r.data.total}`} aria-label=${`${r.data.label || day(r.at)}: ${r.data.passed} of ${r.data.total}`} onClick=${() => setAt(r.id)}><i style="height:100%"><b style=${`height:${(r.data.passed / r.data.total) * 100}%`}></b></i><small>${Math.floor((r.data.passed / r.data.total) * 100)}%</small></button>`)}</div>`}
    ${items.length > 0 && html`<section class="sec"><div class="wide"><table class="table"><tbody>${[...items].sort((a, b) => a.passed - b.passed).map((i) => html`<tr><td style="width:26px"><${Icon} name=${i.passed ? 'check' : 'x'} cls=${i.passed ? 'c-alive' : 'c-trouble'} width=${2.2} /></td><td><div style="font-weight:500">${i.name}</div>${i.text && html`<div class="dim">${i.text}</div>`}</td><td style="text-align:right;padding-right:0">${i.name in was && was[i.name] !== i.passed && html`<span class="chip ${i.passed ? 'alive' : 'trouble'}">${i.passed ? 'New: passes' : 'New: fails'}</span>`}</td></tr>`)}</tbody></table></div></section>`}`;
}

function Table({ screen }) {
  const columns = screen.settings.columns?.length ? screen.settings.columns : Object.keys(screen.entries[0].data);
  const numbers = new Set(columns.filter((c) => screen.entries.every((e) => e.data[c] === undefined || typeof e.data[c] === 'number')));
  return html`<div class="wide"><table class="table"><thead><tr>${columns.map((c) => html`<th class=${numbers.has(c) ? 'num' : ''}>${c}</th>`)}</tr></thead><tbody>${screen.entries.map((e) => html`<tr key=${e.id}>${columns.map((c) => html`<td class=${numbers.has(c) ? 'num' : ''}>${safe(e.data[c]) ? html`<a class="c-bronze" href=${e.data[c]} target="_blank" rel="noreferrer">Open</a>` : String(e.data[c] ?? '')}</td>`)}</tr>`)}</tbody></table></div>`;
}

const Gallery = ({ screen }) => html`<div class="gallery">${[...screen.entries].sort((a, b) => (a.data.order ?? 0) - (b.data.order ?? 0)).map(({ id, data }) => { const inside = html`${data.file && html`<img loading="lazy" src=${`/api/files/${data.file}`} alt=${data.title || ''} />`}<figcaption>${data.title}</figcaption>${data.text && html`<p class="dim">${data.text}</p>`}`; return html`<figure key=${id}>${safe(data.link) ? html`<a href=${data.link} target="_blank" rel="noreferrer">${inside}</a>` : data.file ? html`<a href=${`/api/files/${data.file}`} target="_blank">${inside}</a>` : inside}</figure>`; })}</div>`;
const Links = ({ screen, project }) => html`<div style="display:grid;gap:8px;max-width:760px">${[...screen.entries].sort((a, b) => (a.data.order ?? 0) - (b.data.order ?? 0)).map(({ id, data, at }) => {
  const name = data.title || data.link;
  const remove = () => { if (confirm(`Remove the link ${name}? The page it goes to stays.`)) act('DELETE', `projects/${project.id}/screens/${screen.id}/entries/${encodeURIComponent(id)}`); };
  return html`<div class="row" key=${id}><a class="item grow" href=${safe(data.link)} target="_blank" rel="noreferrer"><div class="row"><${Icon} name=${data.icon || 'external-link'} size=${14} cls="c-bronze" /><span class="name grow">${name}</span><small>${day(at)}</small></div>${data.text && html`<div class="dim">${data.text}</div>`}</a>
    ${mayRule(project) && html`<button class="tool" title="Remove this link" aria-label=${`Remove the link ${name}`} onClick=${remove}><${Icon} name="x" size=${14} /></button>`}</div>`;
})}</div>`;
const Text = ({ screen }) => html`<div style="max-width:760px;font-size:14px"><${Markdown} text=${screen.content} /></div>`;

// The pages of a project, in its settings: which agent looks after which, and those that were removed.
export function Pages({ project }) {
  const here = (useData(`projects/${project.id}/screens`, project.id, ['screens']).data || []).filter((one) => !one.standard);
  const gone = useData(`projects/${project.id}/removed-screens`, project.id, ['screens']).data || [];
  const keeper = (one) => project.team.find((who) => who.id === one.settings.kept_by)?.name;
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">Pages</h2><p class="dim" style="margin-bottom:6px">The agents make these, keep them true and remove them. Tell the orchestrator or Design what you want to see, and which agent keeps it. A page that was removed can come back.</p>
    ${project.team.some((one) => one.lead && one.id === 'design') && html`<a class="btn" style="margin-bottom:10px" href=${withLead(`/p/${project.id}/settings/pages`, 'design')}><${Icon} name="plus" size=${14} />Ask Design for a page</a>`}
    ${here.map((one) => html`<a class="row" key=${one.id} style="padding:5px 0" href=${`/p/${project.id}/screens/${one.id}`}><${Icon} name=${one.settings.icon || KIND_ICON[one.kind]} size=${15} cls="dim" /><b>${one.title}</b><span class="dim cut grow">${keeper(one) ? `Kept by ${keeper(one)}${one.settings.changes ? `: ${one.settings.changes}` : ''}` : 'No agent keeps this one'}</span></a>`)}
    ${gone.map((one) => html`<div class="row" key=${one.id} style="padding:5px 0"><${Icon} name="x" size=${15} cls="faint" /><span class="faint cut grow">${one.title}, removed ${day(one.removed)}</span><button type="button" class="btn quiet" aria-label=${`Bring back ${one.title}`} onClick=${() => act('POST', `projects/${project.id}/removed-screens/${one.id}`)}>Bring back</button></div>`)}</section>`;
}
