// Who works on what, and what they say while they do.
import { html, useRef, useEffect, useState, Icon, MACHINE, whoIcon, DOING, Open, moment, useData, act, go, ago, lasted, Markdown, Status, STATE_WORDS, Say, Problem, mayChange, mayRule, offMachine, stateWord, dotOf } from './lib.js';
import { Ask } from './asks.js';
import { withChat } from './orchestrator.js';
import { Weeks } from './time.js';
import { Pace } from './pace.js';
import { labelOf } from './places.js';
import { MachineLines } from './machines.js';

// A session that is still live on a machine that is off stands in a group of its own: it is not at work.
const GROUPS = [['Waits for you', ['waiting']], ['At work', ['working', 'starting', 'queued']], [STATE_WORDS.held, ['held']], ['Quiet', ['idle']], ['Finished', ['ended', 'failed']]];
const AWAY = 'On a machine that is off';

// Where a session works: the place outside its machine when it works there, in the words the page uses everywhere;
// else the machine, or that it is on the owner's own computer.
export const Where = ({ machines, id, place, size = 13 }) => { if (place) return html`<span class="row" style="gap:5px" title="It takes a place outside its machine, and has none of the factory's tools"><${Icon} name="cloud" size=${size} /><span class="cut">${place}</span></span>`; if (!id) return html`<span title="No machine of the factory sees this session">On their own computer</span>`; const m = machines.find((x) => x.id === id); return html`<span class="row" style="gap:5px" title=${m && !m.on ? 'This machine is off' : ''}><${Icon} name=${MACHINE[m?.kind] || 'server'} size=${size} /><span class="cut">${m?.name || id}${m && !m.on ? ' (off)' : ''}</span></span>`; };

const OVER = ['ended', 'failed'];
const Doing = ({ s }) => html`<span class=${s.ticket ? 'mono' : 'dim'}>${DOING(s)}</span>`;

// One session of one agent or person: what it is on, since when, and where.
export function Run({ s, project, machines, named }) {
  const over = OVER.includes(s.state);
  const off = dotOf(s, machines) === 'off'; // still live, on a machine that is off: the state says since when
  const where = s.project || project?.id; // one opened by hand outside every project has no page
  return html`<div class="item run">${where && html`<a class="over" href=${`/p/${where}/sessions/${s.id}`} aria-label=${`${s.who.name}, ${DOING(s)}`}></a>`}
    <${Status} state=${dotOf(s, machines)} />${named && html`<span class="row" style="gap:6px;flex:none"><${Icon} name=${whoIcon(s.who)} size=${14} cls="dim" /><b class="name">${s.who.name}</b></span>`}
    <${Doing} s=${s} /><span class="cut grow dim">${s.about || (s.ours ? '' : s.name)}</span>
    <span class=${dotOf(s, machines) === 'off' ? 'faint' : s.state === 'waiting' ? 'c-bronze' : s.state === 'working' ? 'c-alive' : 'faint'}>${stateWord(s, machines)}</span>
    <small>${over ? ago(s.updated) : off ? `started ${moment(s.started)}` : `since ${moment(s.started)}, ${lasted(s.started).toLowerCase()}`}</small><small><${Where} machines=${machines} id=${s.machine} place=${s.place} size=${12} /></small>${s.address ? html`<${Open} s=${s} quiet />` : !s.ours && html`<small class="nolink">By hand</small>`}${s.state === 'failed' && s.waiting && html`<div class="dim" style="flex:1 0 100%">${s.waiting}</div>`}
    ${s.stuck && !over && html`<${Stuck} s=${s} where=${where} project=${project} />`}</div>`;
}

// Why a session at work seems to hang, as the hub derives it, and the two things to do about it. Being named
// changes nothing by itself.
const STUCK = {
  silent: (s) => `Silent: no line for ${lasted(s.stuck.since)}${s.stuck.last ? `. Its last line, ${lasted(s.stuck.last_at)} ago, is a step that may still run: ${s.stuck.last}` : ''}`,
  gone: (s) => `Gone: its machine went off ${ago(s.stuck.since)}`,
};
function Stuck({ s, where, project }) {
  const [stopping, setStopping] = useState(false);
  const words = (STUCK[s.stuck.how] || STUCK.silent)(s);
  const may = s.ours === 1 && project && mayChange(project);
  return html`<div class="row c-trouble stuck" style="flex:1 0 100%;flex-wrap:wrap;gap:6px 10px"><${Icon} name="triangle-alert" size=${13} /><span class="grow" style="overflow-wrap:anywhere">${words}</span>
    ${may && html`<button class="btn quiet stop" disabled=${stopping} onClick=${async () => { setStopping(true); if (!(await act('POST', `sessions/${s.id}/stop`))) setStopping(false); }}><${Icon} name="circle-stop" size=${13} />${stopping ? 'Stopping' : 'Stop'}</button>
    <a class="btn quiet" href=${`/p/${where}/sessions/${s.id}`}><${Icon} name="message-square" size=${13} />Message</a>`}</div>`;
}

const About = ({ one, machines }) => html`<span class="dim">${[
  one.lead && 'the one agent that hands tickets to the others',
  one.machine && `runs on ${labelOf(machines, one.machine, one.runs)}`,
  one.at_once > 0 && !one.lead && `at most ${one.at_once} at once`].filter(Boolean).join(', ').replace(/^./, (c) => c.toUpperCase())}</span>`;

// Who is at work on what, since when, and where to see it.
function Team({ project, sessions, overview }) {
  const { machines } = overview;
  const known = new Set(project.team.map((one) => one.id));
  const others = [...new Map(sessions.filter((s) => !known.has(s.who.id)).map((s) => [s.who.id, s.who])).values()];
  const live = (one) => sessions.filter((s) => s.who.id === one.id && !OVER.includes(s.state));
  const all = [...project.team, ...others];
  const busy = all.filter((one) => live(one).length);
  const free = all.filter((one) => !one.lead && !live(one).length);
  const over = sessions.filter((s) => OVER.includes(s.state));
  return html`<div class="head"><h1 class="only-sr">At work</h1><span class="grow"></span>${mayRule(project) && html`<a class="btn quiet" href=${`/p/${project.id}/settings/agents`}><${Icon} name="sliders-horizontal" size=${14} />Set up the agents</a>`}</div><div class="scroll"><div class="page">
    ${!busy.length && html`<div class="empty"><h2>Nobody is at work now</h2><p>${mayRule(project) ? 'Open a ticket and start an agent on it, or switch on in the settings that Kairos hands out the work. ' : ''}Claude sessions you open yourself in this repository show here under your name.</p></div>`}
    ${busy.map((one) => html`<section class="member" key=${one.id}><div class="row"><span class="logo"><${Icon} name=${whoIcon(one)} size=${18} /></span><div class="grow"><h2>${one.name}</h2><${About} one=${one} machines=${machines} /></div></div>
      ${live(one).map((s) => html`<${Run} key=${s.id} s=${s} project=${project} machines=${machines} />`)}</section>`)}
    ${free.length > 0 && html`<section class="sec"><h2>Free</h2>${free.map((one) => html`<div class="row" style="padding:5px 10px" key=${one.id}><${Icon} name=${whoIcon(one)} size=${15} cls="faint" /><b style="font-weight:500">${one.name}</b><${About} one=${one} machines=${machines} /></div>`)}</section>`}
    ${over.length > 0 && html`<section class="sec"><h2>Finished in the last three days</h2>${over.map((s) => html`<${Run} key=${s.id} s=${s} project=${project} machines=${machines} named />`)}</section>`}
    ${overview.machines.length > 0 && html`<section class="sec"><h2>Machines</h2><${MachineLines} machines=${overview.machines} plans=${overview.plans} /></section>`}
    <${Weeks} project=${project} />
    <${Pace} project=${project} />
  </div></div>`;
}

export function Sessions({ project, part, sessions, overview, asks }) {
  const open = part[0];
  const base = `/p/${project.id}/sessions`;
  if (!open) return html`<${Team} project=${project} sessions=${sessions} overview=${overview} />`;
  const machines = overview.machines;
  const away = (s) => !OVER.includes(s.state) && offMachine(s, machines);
  const groups = [...GROUPS.map(([title, states]) => [title, (s) => states.includes(s.state) && !away(s)]), [AWAY, away]];
  return html`<div class="split open">
    <nav aria-label="Sessions"><a class="item" style="display:flex;align-items:center" href=${base}><${Icon} name="chevron-left" size=${14} cls="dim" /><span class="name">Everybody</span></a>
      ${groups.map(([title, pick]) => { const here = sessions.filter(pick); return here.length > 0 && html`<h2 class="cap">${title}</h2>${here.map((s) => html`<a key=${s.id} class="item ${open === s.id ? 'on' : ''}" href=${`${base}/${s.id}`}>
        <div class="row"><${Icon} name=${whoIcon(s.who)} size=${14} cls=${dotOf(s, machines) === 'off' ? 'faint' : s.state === 'waiting' ? 'c-bronze' : s.state === 'working' ? 'c-alive' : 'faint'} /><span class="name cut">${s.who.name}</span><span class="grow"></span><${Doing} s=${s} /></div>
        ${(s.about || !s.ours) && html`<div class="dim cut">${s.about || s.name}</div>`}<div class="row faint"><${Where} machines=${machines} id=${s.machine} place=${s.place} /><span class="grow"></span><span>${OVER.includes(s.state) ? ago(s.updated) : lasted(s.started)}</span></div>
        ${s.state === 'working' && !away(s) && html`<div class="meander" style="opacity:.5;margin-top:2px"></div>`}</a>`)}`; })}
    </nav>
    <section><${Session} key=${open} id=${open} project=${project} overview=${overview} ask=${asks.filter((a) => a.session === open)} /></section>
  </div>`;
}

function Line({ line }) {
  if (line.kind === 'said') return html`<${Markdown} text=${line.text} />`;
  if (line.kind === 'tool') { const [name, ...rest] = line.text.split(' '); const what = rest.join(' '); const short = name.replace(/^mcp__kairos__/, 'kairos ').replace(/_/g, ' ');
    return what.length > 90 || what.includes('\n') ? html`<details class="tool-line"><summary class="row"><${Icon} name="terminal" size=${13} /><b>${short}</b><span>${what}</span></summary><pre style="white-space:pre-wrap;margin:6px 0 0 22px">${what}</pre></details>` : html`<div class="tool-line"><${Icon} name="terminal" size=${13} /><b>${short}</b><span>${what}</span></div>`; }
  if (line.kind === 'trouble') return html`<div class="trouble-line row" style="align-items:flex-start"><${Icon} name="triangle-alert" /><span>${line.text}</span></div>`;
  return html`<div class="you">${line.by && html`<small class="faint">${line.by}</small><br />`}${line.text}</div>`;
}

function Session({ id, project, overview, ask }) {
  const { data: s, error, again } = useData(`sessions/${id}`, project.id, ['sessions']);
  const log = useRef(null);
  const atEnd = useRef(true);
  const [stopping, setStopping] = useState(false);
  useEffect(() => { if (log.current && atEnd.current) log.current.scrollTop = log.current.scrollHeight; }, [s?.log.length, s?.state, ask.length]);
  useEffect(() => setStopping(false), [s?.state]);
  if (!s) return html`<${Problem} error=${error} />`;
  const over = ['ended', 'failed'].includes(s.state);
  // A member speaks to a session at work; to wake one up, and to the orchestrator, only the owner does.
  const speaks = s.ours === 1 && (mayRule(project) || (mayChange(project) && s.lead_of === null));
  // With the orchestrator there is one place to talk: the chat. This page shows what it did.
  const lead = s.lead_of !== null && project.team.find((one) => one.lead);
  return html`<div class="head toolbar">
      <a class="tool phone-only" aria-label="Everybody at work" href=${`/p/${project.id}/sessions`}><${Icon} name="chevron-left" size=${18} /></a>
      <h1><${Status} state=${dotOf(s, overview.machines)} /><span class="cut">${s.called}</span></h1><span class="grow"></span>
      ${!s.ticket && html`<span class="dim">${DOING(s)}</span>`}${s.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${s.ticket}`}>${s.ticket}</a>`}
      <${Open} s=${s} />
      ${speaks && !over && html`<button class="btn quiet stop" disabled=${stopping} onClick=${async () => { setStopping(true); if (!(await act('POST', `sessions/${id}/stop`))) setStopping(false); }}><${Icon} name="circle-stop" size=${14} />${stopping ? 'Stopping' : 'Stop'}</button>`}
    </div>
    <div class="row dim" style="padding:4px 16px 12px;flex-wrap:wrap;gap:4px 18px;">
      <span class=${s.state === 'waiting' ? 'c-bronze' : ''}>${stateWord(s, overview.machines)}${s.state === 'waiting' && s.waiting ? `: ${s.waiting}` : ''}</span>${s.stuck && !over && html`<span class="c-trouble">${(STUCK[s.stuck.how] || STUCK.silent)(s)}</span>`}<${Where} machines=${overview.machines} id=${s.machine} place=${s.place} />
      ${s.branch && html`<span class="row mono" style="gap:5px"><${Icon} name="git-branch" size=${13} />${s.branch}</span>`}
      <span title="How long it ran">${lasted(s.started, over ? s.updated : undefined)}</span>${s.cost > 0 && html`<span title="What Claude Code reckons this would cost at API prices. A Claude plan is not billed this way.">$${s.cost.toFixed(2)} at API prices</span>`}${s.cost === null && html`<span title="This place outside the machine gives no cost. It counts with the project's usual cost in the shares.">cost not known</span>`}
      ${s.folder && html`<span class="row mono" style="gap:5px;overflow-wrap:anywhere"><${Icon} name="folder" size=${13} />${s.folder}</span>`}
      ${s.address && html`<span class="row" style="gap:5px"><${Icon} name="cloud" size=${13} /><span>Its name in the app: <b>${s.seen_as || 'without a name'}</b></span></span>`}</div>
    <div class="log" ref=${log} onScroll=${(e) => { atEnd.current = e.target.scrollHeight - e.target.scrollTop - e.target.clientHeight < 60; }}>
      ${!s.ours && html`<div class="empty"><h2>Opened by hand</h2><p>${s.who.name} opened this session ${s.machine ? 'at the machine' : 'on their own computer'}${s.name ? html`, under the name <b>${s.name}</b>` : ''}. ${s.machine ? 'Kairos sees that it is there, what state it is in and which ticket it took, but not what it says.' : s.told_at ? 'It tells Kairos itself what state it is in. Kairos also knows which ticket it took, but not what it says.' : 'No machine of the factory sees it. Kairos knows only which ticket it took, and counts it as at work as long as it has one.'}</p></div>`}
      ${s.log.map((line) => html`<${Line} key=${line.id} line=${line} />`)}
      ${ask.map((a) => html`<${Ask} key=${a.id} ask=${a} />`)}
      ${s.state === 'failed' && s.waiting && html`<div class="trouble-line">${s.waiting}</div>`}
      ${s.state === 'failed' && s.todo && html`<p class="dim">${s.todo}</p>`}
      ${s.state === 'failed' && s.retry && mayRule(project) && html`<div class="row" style="padding:8px 0"><button class="btn quiet" onClick=${async () => { const one = await act('POST', `sessions/${id}/retry`); if (one) go(`/p/${project.id}/sessions/${one.id}`); }}><${Icon} name="refresh-cw" size=${13} />Try again</button></div>`}
      ${s.state === 'working' && html`<div class="meander" style="max-width:96px"></div>`}
    </div>
    ${speaks && lead && html`<div class="row" style="padding:12px 16px"><a class="btn" href=${withChat(`/p/${project.id}/sessions/${id}`, true)}><${Icon} name="message-square" size=${14} />Talk to ${lead.name}</a></div>`}
    ${speaks && s.lead_of === null && (!over || (mayRule(project) && !s.schedule)) && html`<${Say} where=${`${overview.me.id} sessions/${id}`} hint=${over ? 'Say something to wake it up again' : 'Say something to this session'} onSay=${async (text) => { atEnd.current = true; const ok = await act('POST', `sessions/${id}/say`, { text }); again(); return ok; }} />`}`;
}
