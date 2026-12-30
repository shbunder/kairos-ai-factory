// The branches of a project on every machine, with what is in them: one stands with its ticket, and those that have
// none stand in the settings of the project. What was removed is said in both places, with its last commit.
import { html, useMemo, Icon, useData, ago } from './lib.js';
import { Where } from './sessions.js';

const useBranches = (project) => useData(`projects/${project.id}/branches`, project.id, ['branches', 'tickets']).data;

const useRemoved = (project) => useData(`projects/${project.id}/branches/removed`, project.id, ['branches', 'tickets']).data;

// What is in one branch, on which machines, and with which others it will meet when they land.
function Branch({ b, others, machines }) {
  const files = b.files || [];
  const meets = others.filter((o) => o.name !== b.name && o.ahead && o.files?.some((f) => files.includes(f)));
  return html`<article class="branch" key=${b.name}>
    <div class="row"><span class="mono">${b.name}</span><span>${b.ahead} new, ${b.behind ? `${b.behind} behind` : 'none behind'}</span><span class="dim">${ago(b.at)}</span></div>
    <div class="dim">${b.subject}</div>
    ${b.places.map((p) => html`<div class="row dim">${p.folder ? html`<${Where} machines=${machines} id=${p.machine} />` : html`<span>Repository only</span>`}${p.dirty && html`<span>Not committed</span>`}${p.folder && !p.remote && html`<span>Not pushed</span>`}</div>`)}
    ${b.ahead > 0 && meets.length > 0 && html`<div>Changes the same files as ${meets.map((o) => o.name).join(', ')}</div>`}</article>`;
}

// On the ticket. No machine may show it: it was not made yet, or it was removed after all of it was on main.
export function BranchOf({ project, name, machines }) {
  const every = useBranches(project);
  const removed = useRemoved(project)?.find((one) => one.name === name);
  if (!name || !every) return null;
  const b = every.find((one) => one.name === name);
  return html`<section class="part"><h2>Branch</h2>${b ? html`<${Branch} b=${b} others=${every} machines=${machines} />`
    : html`<p class="branch"><span class="mono">${name}</span> <span class="dim">${removed ? html`Removed: all of its work is on ${project.settings.branch}. Its last commit is <span class="mono">${removed.commit}</span>.` : 'No machine has it now.'}</span></p>`}</section>`;
}

// In the settings. Those with nothing new in them are folded away under one line: there is nothing to land.
export function BranchesWithout({ project, machines, shown }) {
  const every = useBranches(project);
  const [open, landed] = useMemo(() => { const mine = (every || []).filter((b) => !b.ticket); return [mine.filter((b) => b.ahead), mine.filter((b) => !b.ahead)]; }, [every]);
  if (!every) return null;
  const base = project.settings.branch;
  // The address of the page Branches, which was one of its own, leads here.
  return html`<section class="set-of set-text" ref=${(el) => { if (el && shown && !el.dataset.seen) { el.dataset.seen = '1'; el.scrollIntoView({ block: 'start' }); } }}><h3>Branches without a ticket</h3>
    <p class="dim">A branch of a ticket stands with that ticket.</p>
    ${!open.length && !landed.length && html`<p>There are none besides ${base}.</p>`}
    ${open.map((b) => html`<${Branch} key=${b.name} b=${b} others=${every} machines=${machines} />`)}
    ${landed.length > 0 && html`<details class="landed"><summary>${landed.length === 1 ? '1 branch is' : `${landed.length} branches are`} all on ${base}</summary>${landed.map((b) => html`<${Branch} key=${b.name} b=${b} others=${[]} machines=${machines} />`)}</details>`}</section>`;
}

// In the settings too: every branch that was removed, folded away, as there may be hundreds.
export function Removed({ project }) {
  const gone = useRemoved(project);
  if (!gone?.length) return null;
  const base = project.settings.branch;
  return html`<section class="set-of set-text"><h3>Removed branches</h3>
    <p class="dim">Kairos removes a branch it named, on the machines and in the repository, once its tickets are closed and every commit of it is on ${base}. To bring one back, push its last commit again. Kairos then leaves it alone.</p>
    <details class="landed removed"><summary>${gone.length === 1 ? '1 branch was' : `${gone.length} branches were`} removed</summary>${gone.map((b) => html`<article class="branch" key=${b.name + b.commit}>
      <div class="row"><span class="mono">${b.name}</span>${b.ticket && html`<a href=${`/p/${project.id}/board/${b.ticket}`}>${b.ticket}</a>`}<span class="dim">${ago(b.at)}</span></div>
      <div class="dim">${b.subject}</div>
      <div class="mono">git push origin ${b.commit}:refs/heads/${b.name}</div></article>`)}</details></section>`;
}
