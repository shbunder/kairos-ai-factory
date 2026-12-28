// The home page: what matters most now, how every project stands, and how the compute is divided over them.
import { html, useState, useRef, useEffect, Ask, atWork, remembered } from './lib.js';
import { stays } from './stays.js';
import { AddProject } from './add.js';
import { FirstSteps, firstSteps } from './first.js';
import { Pillar, useShares } from './pillar.js';
import { Project, Work } from './project.js';
import { News } from './yesterday.js';
import { headline } from './stands.js';

export function Home({ overview }) {
  const { projects, machines, me } = overview;
  const asks = overview.asks.filter((a) => a.yours);
  const shown = useRef([]); // what this page showed last: a card keeps its place (see stays.js)
  const cards = stays(shown.current, asks, overview.on_its_way || []);
  shown.current = cards;
  const [answering, setAnswering] = useState(false);
  const [wanted, setWanted] = useState(null); // the question that was pressed in a row: its card comes into view
  const list = useRef(null);
  useEffect(() => {
    const card = wanted && [...(list.current?.children || [])].find((one) => one.dataset.ask === wanted.id);
    if (card) { card.scrollIntoView({ block: 'nearest' }); card.focus({ preventScroll: true }); }
  }, [wanted]);
  const show = (id) => { setAnswering(true); setWanted({ id }); };
  const [adding, setAdding] = useState(false);
  // The first steps show for an owner of an empty factory, until all three are done: then they are gone for good.
  // `kept` remembers on this device that they were shown, so that a project added in the first step does not end them.
  const [kept, keep] = remembered('first-steps', null);
  const steps = me.owner ? firstSteps(overview) : [];
  const allDone = steps.length > 0 && steps.every((s) => s.done);
  const showSteps = me.owner && kept !== 'done' && !allDone && (kept === 'open' || projects.length === 0);
  useEffect(() => {
    if (!me.owner) return;
    if (allDone && kept !== 'done') keep('done');
    else if (showSteps && kept !== 'open') keep('open');
  }, [me.owner, allDone, showSteps, kept]);

  // A session on a machine that is off is not at work, nor waits for a place: its row says that the machine is off.
  const live = overview.sessions.filter((s) => !['ended', 'failed'].includes(s.state));
  const busy = live.filter((s) => atWork(s, machines));
  // In the order they were made, on the pillar and beside it: neighbours then have colours that are easy to tell apart.
  const listed = [...projects].sort((a, b) => a.number - b.number);
  const division = useShares(overview.shares || []);
  const paused = (p) => division.shares[p.id] === 0;
  const rows = [...listed.filter((p) => !paused(p)), ...listed.filter(paused)];
  const divides = me.owner && (overview.shares || []).length > 1;
  const [over, setOver] = useState(null); // the row that is pointed at: the pillar dims the other parts
  // The projects share one scale, so that a high bar means the same in each row.
  const most = Math.max(1, ...projects.flatMap((p) => p.glance?.finished_days || []));
  const outside = live.filter((s) => !projects.some((p) => p.id === s.project));
  const still = listed.filter((p) => p.standstill);
  const given = listed.flatMap((p) => p.given || []);
  // The first steps have the headline only when nothing else does; the line under it goes with the headline.
  const first = showSteps && !(asks.length || given.length || still.length || busy.length);
  const on = machines.filter((m) => m.on).length;
  const small = !machines.length ? 'No machine has joined yet.' : `${on} of ${machines.length} ${machines.length === 1 ? 'machine' : 'machines'} on.`;
  return html`<div class="scroll home"><div class="page">
    <header class="now"><div><h1>${headline({ asks, given, still, busy, first })}</h1>
        ${first ? html`<p class="dim">Each one opens when the one before it is done. Kairos ticks each one by itself.</p>` : projects.some((p) => p.yesterday) ? html`<${News} projects=${listed} />` : html`<p class="dim">${small}</p>`}</div>
      ${cards.length > 0 && html`<button type="button" class="btn ${asks.length ? 'main-act' : 'quiet'} answer" aria-expanded=${String(answering)} onClick=${() => { setAnswering(!answering); setWanted(null); }}>${asks.length ? 'Answer' : 'Your last answers'}</button>`}</header>
    ${answering && cards.length > 0 && html`<div class="asks" ref=${list}>${cards.map((a) => html`<${Ask} key=${a.id} ask=${a} where=${projects.find((p) => p.id === a.project)?.name} />`)}
      ${given.length > 0 && html`<ul class="news-of" aria-label="Tickets given to you">${listed.flatMap((p) => (p.given || []).map((g) => html`<li key=${`${p.id} ${g.ticket}`}><a href=${`/p/${p.id}/board/${g.ticket}`}><b>${p.name}</b> <span class="dim">${g.what}</span></a></li>`))}</ul>`}</div>`}
    ${showSteps && html`<${FirstSteps} steps=${steps} project=${projects[0]} />`}
    ${(!showSteps || projects.length > 0) && html`<div class="floor ${divides ? 'divided' : ''}">
      <section class="rows" aria-label="Projects">
        ${projects.length > 0 && html`<div class="proj-heads dim" aria-hidden="true"><span></span><span>Open</span><span>At work</span><span>For you</span></div>`}
        ${rows.map((p) => html`<${Project} key=${p.id} p=${p} most=${most} sessions=${live.filter((s) => s.project === p.id)} machines=${machines} asks=${asks.filter((a) => a.project === p.id)} told=${divides && overview.shares.find((s) => s.id === p.id)} division=${division} show=${show} point=${setOver} />`)}
        ${!projects.length && html`<div class="empty"><p>${me.owner ? 'No projects yet. Add one by asking Claude, in its own folder.' : 'You are in no project yet. The owner can add you to one.'}</p></div>`}
        ${me.owner && html`<button type="button" class="add dim" onClick=${() => setAdding(true)}>Add a project</button>`}
        ${outside.length > 0 && html`<div class="outside"><h2 class="dim">At work in no project</h2>${outside.map((s) => html`<${Work} key=${s.id} s=${s} machines=${machines} />`)}</div>`}
      </section>
      ${divides && html`<${Pillar} projects=${listed.filter((p) => p.id in division.shares)} division=${division} told=${overview.shares} over=${over} plan=${planOf(machines)} />`}
    </div>`}
  </div></div>${adding && html`<${AddProject} close=${() => setAdding(false)} />`}`;
}

// The limit of the Claude plan that is nearest to its end, of the machines that are on.
export const planOf = (machines) => machines.filter((m) => m.on).flatMap((m) => m.report?.plan || []).sort((a, b) => b.percent - a.percent)[0];
