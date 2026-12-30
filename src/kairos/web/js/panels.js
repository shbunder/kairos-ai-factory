// A page a project made with the kairos-sdk: panels in columns, drawn from data. The hub checked it: see sdk.py.
import { html, useState, Icon, useData, Markdown } from './lib.js';
import { Choose, Subpages } from './menu.js';

const safe = (url) => (/^https?:\/\//.test(url || '') ? url : undefined);
const TONE = { good: ['check', 'c-alive'], wait: ['hand', 'c-bronze'], trouble: ['triangle-alert', 'c-trouble'] };
const Tone = ({ tone }) => TONE[tone] ? html`<${Icon} name=${TONE[tone][0]} size=${14} cls=${TONE[tone][1]} />` : null;
const Nothing = ({ children }) => html`<p class="faint">${children}</p>`;
const said = (v) => (v === null || v === undefined ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v));

const Rows = ({ columns, rows }) => {
  const number = columns.map((_, i) => rows.length > 0 && rows.every((r) => r[i] === null || r[i] === undefined || typeof r[i] === 'number'));
  return html`<div class="wide"><table class="table"><thead><tr>${columns.map((c, i) => html`<th class=${number[i] ? 'num' : ''}>${c}</th>`)}</tr></thead><tbody>${rows.map((r) => html`<tr>${columns.map((_, i) => html`<td class=${number[i] ? 'num' : ''}>${said(r[i])}</td>`)}</tr>`)}</tbody></table></div>`;
};

function Tickets({ part, project }) {
  const { data } = useData(`projects/${project.id}/tickets`, project.id, ['tickets']);
  const state = Object.fromEntries(project.settings.states.map((s) => [s.id, s]));
  const mine = (data || []).filter((t) => (part.state ? t.state === part.state : state[t.state]?.column !== 'closed') && ['type', 'area', 'milestone'].every((k) => !part[k] || t[k] === part[k]));
  if (!data) return null;
  return mine.length ? html`<div class="things">${mine.map((t) => html`<a key=${t.key} href=${`/p/${project.id}/board/${t.key}`}><span class="mono faint">${t.key}</span><span class="grow">${t.title}</span><span class="dim">${state[t.state]?.title}</span></a>`)}</div>` : html`<${Nothing}>No tickets<//>`;
}

const DRAW = {
  text: ({ part }) => html`<${Markdown} text=${said(part.text)} />`,
  notice: ({ part }) => html`<div class="notice"><${Tone} tone=${part.tone || 'wait'} /><div class="grow"><${Markdown} text=${said(part.text)} /></div></div>`,
  facts: ({ part }) => html`<dl class="facts">${part.items.map((x) => html`<div><dt>${x.label}</dt><dd>${said(x.value)}${x.note && html` <small>${x.note}</small>`}</dd></div>`)}</dl>`,
  table: ({ part }) => (part.rows.length ? html`<${Rows} ...${part} />` : html`<${Nothing}>Nothing here yet<//>`),
  list: ({ part }) => html`<div class="things">${part.items.map((x) => { const inside = html`<${Tone} tone=${x.tone} /><span class="grow"><b>${x.title}</b>${x.text && html`<span class="dim"> ${x.text}</span>`}</span>`; return safe(x.link) ? html`<a href=${x.link} target="_blank" rel="noreferrer">${inside}<${Icon} name="external-link" size=${13} cls="faint" /></a>` : html`<div>${inside}</div>`; })}</div>`,
  bars: ({ part }) => { const most = Math.max(1, ...part.items.map((x) => Number(x.of ?? x.value) || 0)); return html`<div class="bars">${part.items.map((x) => html`<span>${x.label}</span><i><b style=${`width:${Math.max(0, Math.min(100, (Number(x.value) / (x.of || most)) * 100))}%`}></b></i><span class="num">${x.value}${x.of ? ` of ${x.of}` : ''}${x.note && html` <small>${x.note}</small>`}</span>`)}</div>`; },
  pictures: ({ part }) => html`<div class="gallery">${part.items.map((x) => html`<figure><a href=${safe(x.link) || `/api/files/${x.file}`} target="_blank" rel="noreferrer"><img loading="lazy" src=${`/api/files/${x.file}`} alt=${x.title || ''} /></a>${x.title && html`<figcaption>${x.title}</figcaption>`}${x.text && html`<p class="dim">${x.text}</p>`}</figure>`)}</div>`,
  tickets: Tickets,
  entries: ({ part, screen }) => { const rows = screen.entries.slice(0, part.most || 100).map((e) => e.data); const columns = part.columns || [...new Set(rows.flatMap((r) => Object.keys(r)))]; return rows.length ? html`<${Rows} columns=${columns} rows=${rows.map((r) => columns.map((c) => r[c]))} />` : html`<${Nothing}>Nothing here yet<//>`; },
};

// What a panel shows, or one of its tabs.
const Shown = ({ open, ...more }) => html`<div class="scroll"><div class="parts">${open.parts.map((part) => html`<${DRAW[part.part]} part=${part} ...${more} />`)}${!open.parts.length && html`<${Nothing}>Nothing here yet<//>`}</div></div>`;

// One panel. Its title is that of what it shows; with several tabs it is a word that opens the others.
function Panel({ panel, tools, whole, ...more }) {
  const tabs = panel.tabs || [panel];
  const [at, setAt] = useState(0);
  const open = tabs[at] || tabs[0];
  const groups = [{ items: tabs.map((one, i) => ({ id: i, title: one.title, on: one === open, press: () => setAt(i) })) }];
  if (whole) return html`<${Subpages} label=${more.screen.title} groups=${groups} tools=${tools}><${Shown} open=${open} ...${more} /><//>`;
  return html`<section class="panel" aria-label=${open.title}><div class="head">${tabs.length > 1 ? html`<${Choose} label="In this panel" groups=${groups} />` : html`<h1>${open.title}</h1>`}<span class="grow"></span>${tools}</div><${Shown} open=${open} ...${more} /></section>`;
}

export function Panels({ screen, project, tools }) {
  const { columns } = JSON.parse(screen.content);
  const [only, ...others] = columns.flatMap((c) => c.panels);
  // A page of one panel with tabs is a page with subpages: they stand in a list at the left.
  if (!others.length && only?.tabs?.length > 1) return html`<${Panel} whole panel=${only} screen=${screen} project=${project} tools=${tools} />`;
  return html`<div class="fit"><div class="panels" style=${`--columns:${columns.map((c) => `minmax(0,${c.width || 1}fr)`).join(' ')}`}>${columns.map((c, i) => html`<div class="stack">${c.panels.map((panel, j) => html`<${Panel} panel=${panel} screen=${screen} project=${project} tools=${i === 0 && j === 0 && tools} />`)}</div>`)}</div></div>`;
}
