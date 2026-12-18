// The screens a project brought. Kairos draws scores, tables, galleries and text; a page draws itself.
import { html, useState, Icon, useData, Markdown, day, moment, Problem } from './lib.js';

export const KIND_ICON = { scores: 'gauge', table: 'table-2', gallery: 'images', markdown: 'file-text', page: 'app-window', links: 'link' };

export function Screen({ project, id }) {
  const { data: screen, error } = useData(`projects/${project.id}/screens/${id}`, project.id, ['screens']);
  if (!screen) return html`<${Problem} error=${error} />`;
  const Kind = { scores: Scores, table: Table, gallery: Gallery, markdown: Text, links: Links }[screen.kind];
  return html`<div class="head"><${Icon} name=${screen.settings.icon || KIND_ICON[screen.kind]} cls="dim" /><h1>${screen.title}</h1><span class="faint cut grow">${screen.settings.about}</span>
      ${screen.settings.link && html`<a class="btn quiet" href=${safe(screen.settings.link)} target="_blank" rel="noreferrer">${screen.settings.link_title || 'Open'}<${Icon} name="external-link" size=${13} /></a>`}</div>
    ${Kind ? html`<div class="scroll"><div class="page">${!screen.entries.length && screen.kind !== 'markdown' ? html`<div class="empty"><h2>Nothing here yet</h2><p>A session adds to this screen with the tool post_to_screen.</p></div>` : html`<${Kind} screen=${screen} project=${project} />`}</div></div>`
      : html`<iframe class="own" title=${screen.title} sandbox="allow-scripts" src=${`/api/projects/${project.id}/screens/${id}/page`}></iframe>`}`;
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
const Links = ({ screen }) => html`<div style="display:grid;gap:8px;max-width:760px">${[...screen.entries].sort((a, b) => (a.data.order ?? 0) - (b.data.order ?? 0)).map(({ id, data, at }) => html`<a key=${id} class="item" href=${safe(data.link)} target="_blank" rel="noreferrer"><div class="row"><${Icon} name=${data.icon || 'external-link'} size=${14} cls="c-bronze" /><span class="name grow">${data.title || data.link}</span><small>${day(at)}</small></div>${data.text && html`<div class="dim">${data.text}</div>`}</a>`)}</div>`;
const Text = ({ screen }) => html`<div style="max-width:760px;font-size:14px"><${Markdown} text=${screen.content} /></div>`;
