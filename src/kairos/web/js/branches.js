// The branches of a project on every machine, with what is in them, and those that are finished and removed.
import { html, useMemo, Icon, useData, ago, Problem, Strip } from './lib.js';
import { Where } from './sessions.js';

export function Branches({ project, overview, part }) {
  const { data, error } = useData(`projects/${project.id}/branches`, project.id, ['branches', 'tickets']);
  const overlap = useMemo(() => overlaps((data || []).filter((b) => !b.gone)), [data]);
  if (!data) return html`<${Problem} error=${error} />`;
  const base = project.settings.branch;
  const old = part[0] === 'archive';
  const rows = data.filter((b) => b.gone === old);
  const tab = (on, name, to) => html`<a class="tab ${on ? 'on' : ''}" aria-current=${on ? 'page' : undefined} href=${`/p/${project.id}/branches${to}`}>${name}</a>`;
  return html`<div class="head"><${Strip} label="Branches" open=${old}>${tab(!old, 'Open', '')}${tab(old, 'Archive', '/archive')}<//></div><div class="scroll"><div class="page">
    ${!rows.length ? html`<div class="empty">${old ? html`<h2>Nothing in the archive yet</h2><p>A branch comes here when all of its work is on ${base} and nobody is at work on its ticket.</p>` : html`<h2>No branches besides ${base}</h2><p>They appear when a session starts building. A machine shows them when its own settings allow this repository.</p>`}</div>`
      : old ? html`<p class="dim" style="margin-bottom:12px">Removed from the machines and the repository. All of their work is on ${base}.</p><${Archive} project=${project} rows=${rows} />`
      : html`<${Open} project=${project} overview=${overview} rows=${rows} overlap=${overlap} />`}
  </div></div>`;
}

const Name = ({ b, room = 380, children }) => html`<td><span class="mono">${b.name}</span><div class="faint cut" style=${`max-width:min(${room}px, 48vw)`}>${b.subject}</div>${children}</td>`;
const Ticket = ({ b, project }) => html`<td>${b.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${b.ticket}`}>${b.ticket}</a>`}</td>`;
const When = ({ b }) => html`<td class="dim" style="white-space:nowrap">${ago(b.at)}</td>`;

const Archive = ({ project, rows }) => html`<div class="wide"><table class="table"><thead><tr><th>Branch</th><th>Ticket</th><th>Last commit</th><th>Last change</th></tr></thead><tbody>
  ${rows.map((b) => html`<tr key=${b.name}><${Name} b=${b} room=${560} /><${Ticket} b=${b} project=${project} /><td class="mono">${(b.commit || '').slice(0, 8)}</td><${When} b=${b} /></tr>`)}
</tbody></table></div>`;

function Open({ project, overview, rows, overlap }) {
  const base = project.settings.branch;
  const states = Object.fromEntries(project.settings.states.map((one) => [one.id, one.title]));
  return html`<div class="wide"><table class="table"><thead><tr><th>Branch</th><th>Ticket</th><th>Stands at</th><th class="num">New</th><th class="num">Behind</th><th>Where</th><th>Last change</th></tr></thead><tbody>
    ${rows.map((b) => html`<tr key=${b.name}>
      <${Name} b=${b}>${overlap[b.name] && html`<div class="row c-bronze" style="gap:5px;font-size:12px"><${Icon} name="triangle-alert" size=${12} />Changes the same files as ${overlap[b.name].map((o) => o.name).join(', ')}</div>`}<//>
      <${Ticket} b=${b} project=${project} />
      <td class="dim">${b.ticket ? states[b.state] || b.state : html`<span class="faint">No ticket</span>`}</td>
      <td class="num">${b.ahead ? html`<span class="c-alive">${b.ahead}</span>` : html`<span class="faint">all on ${base}</span>`}</td><td class="num">${b.behind || html`<span class="faint">0</span>`}</td>
      <td><div style="display:grid;gap:2px">${b.places.map((p) => html`<div class="row" style="gap:6px">${p.folder ? html`<${Where} machines=${overview.machines} id=${p.machine} />` : html`<span class="faint">Repository only</span>`}${p.dirty && html`<span class="chip bronze">Not committed</span>`}${p.folder && !p.remote && html`<span class="chip">Not pushed</span>`}</div>`)}</div></td>
      <${When} b=${b} /></tr>`)}
  </tbody></table></div>`;
}

// Two branches that both have something new in the same file will meet when they land.
function overlaps(branches) {
  const out = {};
  const live = branches.filter((b) => b.ahead && b.files?.length);
  for (const a of live) for (const b of live) if (a !== b) { const same = a.files.filter((f) => b.files.includes(f)); if (same.length) (out[a.name] ||= []).push({ name: b.name, files: same }); }
  return out;
}
