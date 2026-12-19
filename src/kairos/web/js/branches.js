// The branches of a project on every machine, with what is in them.
import { html, useMemo, Icon, useData, ago, Problem } from './lib.js';
import { Where } from './sessions.js';

export function Branches({ project, overview }) {
  const { data, error } = useData(`projects/${project.id}/branches`, project.id, ['branches', 'tickets']);
  const overlap = useMemo(() => overlaps(data || []), [data]);
  if (!data) return html`<${Problem} error=${error} />`;
  const base = project.settings.branch;
  return html`<div class="head"><h1>Branches</h1><span class="faint">next to ${base}</span></div><div class="scroll"><div class="page">
    ${!data.length ? html`<div class="empty"><h2>No branches besides ${base}</h2><p>They appear when a session starts building. A machine shows the branches of the repositories its own settings allow.</p></div>` : html`<div class="wide"><table class="table"><thead><tr><th>Branch</th><th>Ticket</th><th class="num">New</th><th class="num">Behind</th><th>Where</th><th>Last change</th></tr></thead><tbody>
      ${data.map((b) => html`<tr key=${b.name}>
        <td><span class="mono">${b.name}</span><div class="faint cut" style="max-width:380px">${b.subject}</div>
          ${overlap[b.name] && html`<div class="row c-bronze" style="gap:5px;font-size:12px"><${Icon} name="triangle-alert" size=${12} />Changes the same files as ${overlap[b.name].map((o) => o.name).join(', ')}</div>`}</td>
        <td>${b.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${b.ticket}`}>${b.ticket}</a>`}</td>
        <td class="num">${b.ahead ? html`<span class="c-alive">${b.ahead}</span>` : html`<span class="faint">all on ${base}</span>`}</td><td class="num">${b.behind || html`<span class="faint">0</span>`}</td>
        <td><div style="display:grid;gap:2px">${b.places.map((p) => html`<div class="row" style="gap:6px">${p.folder ? html`<${Where} machines=${overview.machines} id=${p.machine} />` : html`<span class="faint">Repository only</span>`}${p.dirty && html`<span class="chip bronze">Not committed</span>`}${p.folder && !p.remote && html`<span class="chip">Not pushed</span>`}</div>`)}</div></td>
        <td class="dim" style="white-space:nowrap">${ago(b.at)}</td></tr>`)}
    </tbody></table></div>`}
  </div></div>`;
}

// Two branches that both have something new in the same file will meet when they land.
function overlaps(branches) {
  const out = {};
  const live = branches.filter((b) => b.ahead && b.files?.length);
  for (const a of live) for (const b of live) if (a !== b) { const same = a.files.filter((f) => b.files.includes(f)); if (same.length) (out[a.name] ||= []).push({ name: b.name, files: same }); }
  return out;
}
