// The whole floor: what waits for you, every project, every machine.
import { Talos } from './talos.js';
import { Run } from './sessions.js';
import { html, useState, useRef, useEffect, Icon, MACHINE, ago, day, moment, Ask, atWork, offMachine, remembered } from './lib.js';
import { stays } from './stays.js';
import { AddProject } from './add.js';
import { FirstSteps, firstSteps } from './first.js';
import { Pie, Share, useShares, hue } from './pie.js';
import { outsideWords } from './places.js';
import { Yesterday } from './yesterday.js';

// As whom a machine's sessions run, in plain words. The hub says which words each viewer may see: `owner` for
// the owner, `person` for anybody else. Any other word is not known.
const RUN_AS = {
  owner: 'The sessions on this machine run as you. They can read your files, your keys and your sign-in, and the files of other sessions.',
  person: "The sessions on this machine run as the person whose machine it is, so what a session can read is that person's.",
  user: 'The sessions on this machine run as a Linux user of its own, not as the owner. What a session can read is what that user can read: its own files, its own sign-in and keys, and those of the other sessions.',
};
const RUN_AS_NOT_KNOWN = 'This runner does not say as whom its sessions run, so Kairos does not know.';
// The hours a machine keeps for the command lines of any project, in words: each from its start, for its minutes,
// with the project and the line, newest first. `kept` is what the hub gives a machine as `kept`.
const keptWords = (kept) => kept.map((k) => `${moment(k.started)} for ${k.minutes} min, ${k.project_name}: ${k.line}${k.open ? ' (at work)' : ''}`).join('; ');

// A machine's card says what is about the machine: on or off, its version, as whom its sessions run, and when its
// sign-in ends. The Claude plan is not on it: see Plan.
// `kairos`: the factory's own version. With it, the card also says which version the runner has.
export function Machine({ m, kairos }) {
  const ends = m.report.signed_in_until;
  const days = ends && (ends - Date.now() / 1000) / 86400;
  const word = m.report.run_as;
  const runs = Object.hasOwn(RUN_AS, word) ? RUN_AS[word] : RUN_AS_NOT_KNOWN;
  return html`<article class="machine ${m.on || m.refused ? '' : 'off'}">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">${m.name}</h3><div class="row dim" style="gap:6px;font-size:12px"><span class="dot ${m.refused ? 'failed' : m.on ? 'on' : 'off'}"></span><span class="cut">${m.refused ? 'Refused' : m.on ? m.report.system || 'On' : m.seen ? `Off, last seen ${ago(m.seen)}` : 'Never seen'}</span></div></div></div>
    ${m.report.trouble && html`<p class="c-trouble">${m.report.trouble}</p>`}
    ${days < 7 && html`<p class="row ${days < 3 ? 'c-trouble' : 'c-bronze'}" style="align-items:flex-start"><${Icon} name="key-round" size=${14} /><span>The Claude sign-in here ends ${day(ends)}. On this machine, run: <span class="mono">claude auth login</span></span></p>`}
    ${m.refused
      ? html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>It gets no work: ${m.refused.split('`').map((part, i) => (i % 2 ? html`<span class="mono">${part}</span>` : part))}</span></p>`
      : kairos && m.report.runner && html`<p class="faint" style="font-size:12px">Kairos ${m.report.runner}</p>`}
    ${m.seen && html`<p class="dim" style="font-size:12px">${runs}</p>`}
    ${m.seen && html`<${Places} report=${m.report} />`}
    ${m.kept?.length > 0 && html`<p class="dim" style="font-size:12px">Hours kept here for command lines, which no Claude session takes: ${keptWords(m.kept)}.</p>`}
  </article>`;
}

// What the runner says of its places: the sessions it takes at once, the Horae at once, and what it offers outside
// itself. A runner that says none of them is shown without them, as it was.
function Places({ report }) {
  const room = Number.isInteger(report.room) ? report.room : null;
  const horae = Number.isInteger(report.horae) ? report.horae : null;
  const outside = Object.values(report.where || {}).filter((w) => w.far).map((w) => w.place);
  const parts = [
    room !== null && `${room} ${room === 1 ? 'place' : 'places'} for sessions`,
    horae !== null && `${horae} of the Horae at once`,
    report.where && (outside.length ? `Also offers ${outside.join(', ')}, outside itself` : 'Works on this machine only'),
  ].filter(Boolean);
  return parts.length ? html`<p class="dim" style="font-size:12px">${parts.join('. ')}.</p>` : null;
}

// A Claude plan, once for each account: the machines that use it are named beside its numbers. The numbers are the
// newest reading of the machines that are on. With none on, they are the newest there is, and it says from when.
export function Plan({ p }) {
  const names = p.machines.map((m) => `${m.name}${m.on ? '' : ' (off)'}`).join(', ');
  return html`<article class="machine plan">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name="gauge" size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">Claude plan</h3><div class="dim cut" style="font-size:12px">Used by ${names}</div></div></div>
    ${p.plan.map((line) => html`<div class="meter ${line.percent >= 90 ? 'full' : line.percent >= 75 ? 'high' : ''}"><div class="row"><span class="cut grow">${line.title.replace('Current ', '').replace(/^./, (c) => c.toUpperCase())}</span><span>${line.percent}%</span></div><i><b style=${`width:${Math.min(100, line.percent)}%`}></b></i>${line.resets && html`<small>Starts again ${line.resets}</small>`}</div>`)}
    ${p.from && html`<p class="dim" style="font-size:12px">The numbers are from ${moment(p.from)}. No machine that uses this plan is on.</p>`}
  </article>`;
}

// The Claude plans, each once, and then the machines.
export function Machines({ machines, plans, kairos }) {
  return html`<div class="machines">${plans.map((p) => html`<${Plan} key=${p.machines.map((m) => m.id).join()} p=${p} />`)}${machines.map((m) => html`<${Machine} key=${m.id} m=${m} kairos=${kairos} />`)}</div>`;
}

export function Home({ overview }) {
  const { projects, machines, sessions, me } = overview;
  const asks = overview.asks.filter((a) => a.yours);
  const shown = useRef([]); // what this page showed last: a card keeps its place (see stays.js)
  const cards = stays(shown.current, asks, overview.on_its_way || []);
  shown.current = cards;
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
  const names = Object.fromEntries(projects.map((p) => [p.id, p.name]));
  // The owner divides the work, once there are two projects to divide it over.
  const told = Object.fromEntries((overview.shares || []).map((s) => [s.id, s]));
  // In the order they were made, on the bar and under it: neighbours then have colours that are easy to tell apart.
  const listed = [...projects].sort((a, b) => a.number - b.number);
  const shared = listed.filter((p) => told[p.id]);
  const division = useShares(overview.shares || []);
  const divides = me.owner && shared.length > 1;
  // The open tickets of the project with the most fill the width of its bar: every project's bar is on this scale.
  const most = Math.max(1, ...projects.map((q) => q.counts.backlog + q.counts.active));
  // A session on a machine that is off is not at work, nor waits for a place: it stands under its machine's name.
  const busy = sessions.filter((s) => atWork(s, machines));
  const resting = sessions.filter((s) => ['waiting', 'held'].includes(s.state) && !offMachine(s, machines));
  const away = sessions.filter((s) => !['ended', 'failed'].includes(s.state) && offMachine(s, machines));
  const runs = (title, list) => list.length > 0 && html`<section class="sec"><h2>${title}</h2>${[...new Set(list.map((s) => s.project))].map((id) => html`<div key=${id}><small style="padding-left:10px">${names[id] || 'Not in a project'}</small>${list.filter((s) => s.project === id).map((s) => html`<${Run} key=${s.id} s=${s} machines=${machines} named />`)}</div>`)}</section>`;
  const off = machines.filter((m) => !m.on);
  // A project with work to do and none at work for half an hour, with why: the hub says it once (floor/standstill.py).
  const still = listed.filter((p) => p.standstill);
  const title = asks.length ? `${asks.length === 1 ? 'One thing waits' : `${asks.length} things wait`} for you` : busy.length ? `${busy.length === 1 ? 'One session is' : `${busy.length} sessions are`} at work` : showSteps ? 'Three first steps' : 'Nothing waits for you';
  return html`<div class="scroll"><div class="page">
    <header class="hero"><${Talos} mood=${asks.length ? 'wants' : off.length || still.length ? 'trouble' : 'calm'} working=${busy.length > 0} /><div><h1>${title}</h1><p class="dim">${showSteps && !asks.length && !busy.length ? 'Each one opens when the one before it is done. Kairos ticks each one by itself.' : html`${busy.length && asks.length ? `${busy.length} at work. ` : ''}${outsideWords(busy, overview.outside_places)}${machines.length ? `${machines.length - off.length} of ${machines.length} ${machines.length === 1 ? 'machine' : 'machines'} on.` : 'No machine has joined yet.'}`}</p></div></header>
    ${still.length > 0 && html`<div class="standstills">${still.map((p) => html`<a key=${p.id} class="row c-trouble standstill" href=${`/p/${p.id}/board`} style="align-items:flex-start"><${Icon} name="pause" size=${16} /><span>${p.standstill.text}</span></a>`)}</div>`}
    ${showSteps && html`<${FirstSteps} steps=${steps} project=${projects[0]} />`}
    ${cards.length > 0 && html`<div class="asks">${cards.map((a) => html`<${Ask} key=${a.id} ask=${a} where=${names[a.project]} />`)}</div>`}
    ${(!showSteps || projects.length > 0) && html`<section class="sec"><h2>Projects<span class="grow"></span>${me.owner && html`<button class="btn" onClick=${() => setAdding(true)}><${Icon} name="plus" size=${14} />Add a project</button>`}</h2>
      ${divides && html`<${Pie} projects=${shared} division=${division} />`}
      ${projects.length ? listed.map((p) => html`<${Project} key=${p.id} p=${p} most=${most} busy=${busy.filter((s) => s.project === p.id).length} told=${divides && told[p.id]} division=${division} />`) : html`<div class="empty"><p>${me.owner ? 'No projects yet. Add one by asking Claude, in its own folder.' : 'You are in no project yet. The owner can add you to one.'}</p></div>`}</section>`}
    ${me.owner && projects.length > 0 && html`<${Yesterday} projects=${listed} />`}
    ${runs('At work now', busy)}${runs('Waiting for an answer or a place', resting)}${runs('On a machine that is off', away)}
    ${(!showSteps || machines.length > 0) && html`<section class="sec"><h2>Machines</h2><${Machines} machines=${machines} plans=${overview.plans} />
      ${!machines.length && me.owner && html`<div class="empty"><p>Work happens on your own machines. Let the first one join in <a class="c-bronze" href="/settings">Settings</a>.</p></div>`}</section>`}
  </div></div>${adding && html`<${AddProject} close=${() => setAdding(false)} />`}`;
}

function Project({ p, most, busy, told, division }) {
  const { backlog, active, closed } = p.counts;
  const none = backlog + active + closed === 0;
  const g = p.glance;
  // The open work in the order it gets done: the states in progress, then the backlog from the nearest to work.
  const states = g ? g.states.filter((s) => s.n > 0 && s.column !== 'closed') : [];
  const work = states.filter((s) => s.column === 'active');
  const waiting = states.filter((s) => s.column === 'backlog').reverse();
  const shade = (s) => {
    if (s.column === 'active') return `background:var(--alive);opacity:${s.id === work[0].id ? 1 : 0.7}`;
    return `background:color-mix(in srgb, var(--text) ${s === waiting[0] ? 40 : 20}%, transparent)`;
  };
  const change = g?.backlog_change ?? 0;
  const when = g?.since ? `since ${day(g.since)}` : 'in the last 7 days';
  const moved = change > 0 ? `+${change} ${when}` : change < 0 ? `−${-change} ${when}` : `no change ${when}`;
  // The whole row opens the project, by the link that lies over it; what can be pressed in the row lies above that.
  return html`<div class=${`proj ${told ? 'shared' : ''}`}><a class="row-link" href=${`/p/${p.id}/board`} aria-label=${p.name}></a><div><h3><i class=${`hue ${hue(p)}`}></i>${p.name}</h3><div class="dim cut">${p.about}</div>${told?.why && division.shares[p.id] > 0 && html`<div class="dim why-less">${told.why}</div>`}</div>
    <div>${none || !g ? html`<div class="faint" style="font-size:12px">No tickets yet</div>` : html`
      <div class="row" style="gap:14px;font-size:13px;flex-wrap:wrap"><span class="row" style="gap:6px" title=${`${g.dropped} dropped`}><${Icon} name="check" size=${14} />${g.done} finished<span class="only-sr">, ${g.dropped} dropped</span></span><span class="dim">${g.finished_week} of them in the last 7 days</span></div>
      <div class="split-bar" aria-hidden="true" style=${`width:max(${((backlog + active) / most) * 100}%, ${states.length * 6}px)`}>${[...work, ...waiting].map((s) => html`<i key=${s.id} style=${`flex:${s.n} 1 0;min-width:6px;${shade(s)}`}></i>`)}</div>
      <div class="dim" style="font-size:12px;margin-top:6px">${[...work, ...waiting].map((s) => `${s.title} ${s.n}`).join(' · ')}</div>
      <div class="row dim" style="gap:14px;font-size:13px;margin-top:4px;flex-wrap:wrap"><span>${backlog} in the backlog</span><span class=${change > 0 ? 'c-bronze' : 'dim'}>${moved}</span></div>`}</div>
    ${told && html`<${Share} p=${p} told=${told} division=${division} />`}
    <div class="row">${p.asks > 0 && html`<span class="chip bronze">${p.asks} for you</span>`}${busy > 0 && html`<span class="chip alive">${busy} at work</span>`}<${Icon} name="chevron-right" cls="faint" /></div></div>`;
}
