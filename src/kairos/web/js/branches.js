// The branches of a project on every machine, with what is in them. Those with something new stand in a list; those
// that are all on the base branch are folded away under one line, since there is nothing in them to land.
import { html, useMemo, Icon, useData, ago, Problem } from './lib.js';
import { Where } from './sessions.js';

export function Branches({ project, overview }) {
  const { data, error } = useData(`projects/${project.id}/branches`, project.id, ['branches', 'tickets']);
  const { open, landed } = useMemo(() => ({ open: (data || []).filter((b) => b.ahead), landed: (data || []).filter((b) => !b.ahead) }), [data]);
  const overlap = useMemo(() => overlaps(open), [open]);
  if (!data) return html`<${Problem} error=${error} />`;
  const base = project.settings.branch;
  const place = (b, p) => html`<div class="row" style="flex-wrap:wrap;gap:4px 8px">${p.folder ? html`<${Where} machines=${overview.machines} id=${p.machine} />` : html`<span class="faint">Repository only</span>`}${p.dirty && html`<span class="chip bronze">Not committed</span>`}${p.folder && !p.remote && html`<span class="chip">Not pushed</span>`}</div>`;
  return html`<div class="head"><h1>Branches</h1><span class="faint">next to ${base}</span></div><div class="scroll"><div class="page" style="max-width:820px">
    ${!data.length ? html`<div class="empty"><h2>No branches besides ${base}</h2><p>They appear when a session starts building. A machine shows them when its own settings allow this repository.</p></div>` : html`
      ${open.map((b, i) => {
        // Two branches that change the same file are said of once: of the one that is listed second.
        const earlier = (overlap[b.name] || []).filter((o) => open.findIndex((x) => x.name === o.name) < i);
        return html`<article class="branch" key=${b.name}>
          <div class="row" style="flex-wrap:wrap;gap:4px 10px"><span class="mono">${b.name}</span>${b.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${b.ticket}`}>${b.ticket}</a>`}<span>${b.ahead} new, ${b.behind ? `${b.behind} behind` : 'none behind'}</span><span class="faint">${ago(b.at)}</span></div>
          <div class="dim" style="overflow-wrap:anywhere">${b.subject}</div>
          ${b.places.map((p) => place(b, p))}
          ${earlier.length > 0 && html`<div class="row c-bronze" style="gap:5px;font-size:12px"><${Icon} name="triangle-alert" size=${12} />Changes the same files as ${earlier.map((o) => o.name).join(', ')}</div>`}
        </article>`;
      })}
      ${landed.length > 0 && html`<details class="landed"><summary>${landed.length === 1 ? '1 branch is' : `${landed.length} branches are`} all on ${base}</summary>
        ${landed.map((b) => html`<div class="row" style="flex-wrap:wrap;gap:4px 10px;padding:6px 0" key=${b.name}><span class="mono">${b.name}</span>${b.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${b.ticket}`}>${b.ticket}</a>`}<span class="faint">${ago(b.at)}</span>${b.places.map((p) => place(b, p))}</div>`)}
      </details>`}`}
  </div></div>`;
}

// Two branches that both have something new in the same file will meet when they land.
function overlaps(branches) {
  const out = {};
  const live = branches.filter((b) => b.files?.length);
  for (const a of live) for (const b of live) if (a !== b) { const same = a.files.filter((f) => b.files.includes(f)); if (same.length) (out[a.name] ||= []).push({ name: b.name, files: same }); }
  return out;
}
