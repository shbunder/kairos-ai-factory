// The page of one ticket (design/the-page, "Ticket"): the way back, its title, and its way through the steps of the
// flow as the same line as on the board, with one sentence under it; the question that waits for you right under that;
// then the text, Done when, and the last things that happened. The facts stand beside it, or under it on a phone, and
// the rest under "More about it". Edit opens all fields at once, and what was typed there stays when the page is left.
import { html, useState, useEffect, Icon, useData, act, call, go, ago, moment, day, Markdown, Status, STATE_WORDS, Open, Dialog, toast, mayChange, mayRule, stateWord, dotOf, useTyped } from './lib.js';
import { spent, Spent } from './time.js';
import { cutAtSentence } from './cut.js';
import { TicketFlow } from './flow.js';
import { newest, changed, both, same } from './mine.js';
import { Changed, MINE, LATE } from './changed.js';
import { send } from './typed.js';
import { BranchOf } from './branches.js';
import { Way, StepNames, stepsOfWay } from './marks.js';

export const COLUMNS = { backlog: 'Backlog', active: 'In progress', closed: 'Closed' };
export const TYPE = { story: ['bookmark', 'Story'], bug: ['bug', 'Bug'], finding: ['lightbulb', 'Finding'], task: ['list-todo', 'Task'] };
export const PRIORITY = { 1: 'First', 2: 'Soon', 3: 'Normal', 4: 'Later', 5: 'Last' };
const SHOWN = 4; // things that happened that stand before "27 earlier"

// Why nobody works on this ticket. Red is what stops everybody.
const WAITS = { waits: 'lock', phase: 'lock', group: 'boxes', person: 'user', question: 'user', owner: 'user', left: 'user', member: 'user' };
const CEILINGS = ['ticket_full', 'day_full']; // a ceiling is a warning in words too (KAI-44)
const Why = ({ why, flow }) => why && html`<div class="why ${why.starts ? 'dim' : 'c-trouble'}"><${Icon} name=${WAITS[why.rule] || (why.starts ? 'play' : 'triangle-alert')} size=${14} /><span class=${CEILINGS.includes(why.rule) ? 'c-trouble' : ''}>${why.text}</span>${flow && why.rule === 'nobody_next' && html` <a href=${flow}>Flow settings</a>`}</div>`;

const NUMBER = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve'];
const counted = (n, one, more) => `${NUMBER[n] || n} ${n === 1 ? one : more}`;
const times = (n) => (n === 1 ? 'once' : n === 2 ? 'twice' : `${n} times`);

// Where the ticket stands on the way of the board. One in progress has it from the hub (floor/way.py); one that
// waits to start stands before the first step, with the stone of what holds it; a finished one has gone through all.
// The first closed state is where a finished ticket goes; the others, as Dropped, are where it stopped without.
// An idea is not waiting to start yet: it has no stone.
const STONE_OF = { start: 'can', you: 'you', still: 'still' };
export function wayOf(t, steps, states) {
  if (t.way) return t.way;
  const column = states.find((s) => s.id === t.state)?.column;
  if (column === 'closed') return states.find((s) => s.column === 'closed').id === t.state ? { at: steps.length, back: [] } : { at: -1, mark: 'none', back: [] };
  if (column === 'backlog') return { at: -1, mark: states.filter((s) => s.column === 'backlog').at(-1).id === t.state ? STONE_OF[t.held] || 'waits' : 'none', back: [] };
  const first = Math.max(0, steps.findIndex((s) => s.state === t.state));
  return { at: first + (t.step || 0), mark: 'waits', back: [] };
}

// Each step it came back from, with how often: the rounds that failed of a step that sends a ticket back to
// another state, or of a command or a person, which send it back to where its work is done. A run that could not
// run judged nothing, so it sent nothing back.
export function cameBack(flow, steps) {
  const out = [];
  for (const phase of flow?.phases || []) {
    const start = steps.findIndex((s) => s.state === phase.state);
    for (const step of phase.steps) {
      if (step.kind === 'agent' && (!phase.back || phase.back === phase.state)) continue;
      const failed = step.rounds.filter((r) => r.outcome === 'failed').length;
      if (failed) out.push([steps[start + step.index]?.name || step.label, failed]);
    }
  }
  return out;
}

// How many tickets wait for this one: the sentence and the facts say the same number. A closed one waits for nothing.
const behindIt = (t, tickets, states) => tickets.filter((x) => (x.waits_for || []).includes(t.key) && states.find((s) => s.id === x.state)?.column !== 'closed').length;

// The one sentence under the line.
export function sentenceOf(back, waiting) {
  const parts = [];
  if (back.length) parts.push(`Came back from ${back.map(([name, n]) => `${name} ${times(n)}`).join(' and from ')}.`);
  if (waiting) parts.push(`${counted(waiting, 'ticket waits', 'tickets wait')} behind it.`);
  return parts.join(' ');
}

// How long, in days and hours once it is more than two days.
function howLong(seconds) {
  if (seconds < 2 * 86400) return spent(Math.round(seconds));
  const hours = Math.round(seconds / 3600);
  return `${Math.floor(hours / 24)} days${hours % 24 ? `, ${hours % 24} h` : ''}`;
}
const soFar = (time) => {
  const all = ['working', 'checks', 'waiting', 'held', 'gap'].reduce((n, part) => n + (time?.[part] || 0), 0);
  return all > 0 && `${howLong(all)}${time.waiting >= 60 ? `, ${howLong(time.waiting)} of it waiting for you` : ''}`;
};

// When something happened, as short as the list has room for.
function when(at) {
  const then = new Date(at * 1000), today = new Date();
  if (then.toDateString() === today.toDateString()) return then.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  if (then.toDateString() === new Date(today - 86400000).toDateString()) return 'Yesterday';
  return day(at);
}

// What an edit holds: every field of the ticket, as its field shows it.
const fieldsOf = (t, own) => ({ title: t.title, body: t.body, done_when: t.done_when, type: t.type, priority: String(t.priority), area: t.area, milestone: t.milestone, state: t.state, assignee: t.assignee, look: t.look ? 'yes' : '', waits: own.join(', ') });
const NAMES = { title: 'Title', body: 'Text', done_when: 'Done when', type: 'Type', priority: 'Priority', area: 'Area', milestone: 'Milestone', state: 'State', assignee: 'For', look: 'Owner’s look', waits: 'Waits for' };
// What the hub is sent for the fields that changed. The state is a move of its own.
const toHub = (fields) => Object.fromEntries(Object.entries(fields).filter(([name]) => name !== 'state').map(([name, value]) => (
  name === 'priority' ? [name, Number(value)] : name === 'look' ? [name, !!value] : name === 'waits' ? ['blocked_by', value.split(/[\s,]+/).filter(Boolean)]
    : ['area', 'milestone'].includes(name) ? [name, value.trim()] : [name, value])));

export function Ticket({ project, id, close, sessions, tickets, asks, machines, me }) {
  const path = `projects/${project.id}/tickets/${id}`;
  const base = `/p/${project.id}/board`;
  const { data: t, error, again } = useData(path, project.id, ['tickets', 'sessions', 'activity', 'projects', 'machines']);
  // An edit: `from`, the fields as they were, and `mine`. It is kept from the first change on, also when the page is left.
  const [kept, keep] = useTyped(`${me} ${project.id} edit/${id}`);
  const [opened, setOpened] = useState(null);
  const [more, setMore] = useState(false);
  const [starting, setStarting] = useState(false);
  useEffect(() => {
    const key = (e) => { if (e.key === 'Escape' && !e.target.closest('input, textarea, select, [role=dialog]')) close(); };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, []);
  const back = html`<a class="back-to dim" href=${base}>‹ Board</a>`;
  if (error && !t) return html`<section class="ticket"><div class="scroll"><div class="sheet">${back}<div class="empty broken"><h2>This cannot be shown</h2><p>${error.message}</p></div></div></div></section>`;
  if (!t) return html`<section class="ticket"></section>`;
  const editing = kept || opened;
  const { states } = project.settings;
  const writes = mayChange(project);
  const owner = mayRule(project);
  const state = states.find((s) => s.id === t.state) || { column: 'backlog', title: t.state };
  const live = sessions.find((s) => s.id === t.session);
  // The first of a group waits for what each of them waits for; the field holds, and changes, only its own.
  const own = (t.waits_for || []).filter((key) => (t.blocked_by || []).includes(key));
  const there = fieldsOf(t, own);
  const begin = () => setOpened({ from: there, mine: there });

  return html`<section class="ticket" aria-label=${`Ticket ${t.key}`}>
    <div class="scroll"><div class="sheet ${editing ? 'one' : ''}">
      <div class="top-of">${back}<span class="grow"></span>
        ${owner && !live && !t.at_ceiling && state.column !== 'closed' && !editing && html`<button type="button" class="btn line" onClick=${() => setStarting(true)}>Start an agent</button>`}
        ${writes && !editing && html`<button type="button" class="btn quiet" onClick=${begin}>Edit</button>`}</div>
      ${editing ? html`<${Edit} t=${t} project=${project} tickets=${tickets} editing=${editing} keep=${keep} stop=${() => { keep(null); setOpened(null); }} there=${there} path=${path} again=${again} />`
        : html`<${About} t=${t} project=${project} tickets=${tickets} asks=${asks} base=${base} state=${state} machines=${machines} me=${me} again=${again} />
        <${Facts} t=${t} live=${live} machines=${machines} tickets=${tickets} states=${states} state=${state} more=${more} setMore=${setMore}>
          ${more && html`<${MoreAbout} t=${t} project=${project} machines=${machines} state=${state} own=${own} again=${again} />`}<//>`}
    </div></div>
    ${starting && html`<${Start} ticket=${t} project=${project} machines=${machines} close=${() => setStarting(false)} />`}
  </section>`;
}

// What the ticket is: its title, its way, what waits for you, its text, and what happened.
function About({ t, project, tickets, asks, base, state, machines, me, again }) {
  const owner = mayRule(project);
  const steps = stepsOfWay(project, owner);
  const way = wayOf(t, steps, project.settings.states);
  const waiting = behindIt(t, tickets, project.settings.states);
  const sentence = sentenceOf(cameBack(t.flow, steps), waiting) || t.flow?.sentence || '';
  const mine = (asks || []).filter((a) => a.ticket === t.key);
  const free = !t.session && !t.at_ceiling && state.column !== 'closed';
  const failed = (t.sessions || []).filter((s) => s.retry && free && owner);
  const each = { project, machines, again, ticket: t.key, free };
  return html`<article class="what">
    <h1>${t.title}</h1>
    <div class="line-of">
      <div class="names-of" aria-hidden="true"><${StepNames} steps=${steps} at=${way.at} /></div>
      <${Way} steps=${steps} way=${way} reason=${t.why?.text || ''} />
      ${sentence && html`<p class="dim">${sentence}</p>`}
    </div>
    ${mine.length > 0 && html`<${Waits} ask=${mine[0]} more=${mine.length - 1} go=${() => go(`${base}/${t.key}?ask=${encodeURIComponent(mine[0].id)}`)} />`}
    ${!(t.waits_for || []).length && t.why?.rule !== 'ticket_full' && !t.flow?.phases?.length && !(mine.length && t.why?.rule === 'question') && html`<${Why} why=${t.why} flow=${`/p/${project.id}/settings/flow`} />`}
    ${(t.waits_for || []).length > 0 && html`<div class="why c-trouble"><${Icon} name="lock" size=${14} /><span>Cannot start before these close: ${t.waits_for.map((k) => html`<a class="mono" key=${k} href=${`${base}/${k}`}>${k}</a> `)}</span></div>`}
    ${t.at_ceiling > 0 && html`<div class="why c-trouble"><${Icon} name="triangle-alert" size=${14} /><span>${t.stopped
      ? 'The owner said Stop. Nothing starts on it until the owner or the orchestrator takes it up.'
      : `Had ${t.at_ceiling} builder ${t.at_ceiling === 1 ? 'start' : 'starts'}, the most it may have. No more builder start until the owner says Go on or Stop.`}</span></div>`}
    ${t.unproven?.why && html`<div class="why c-trouble"><${Icon} name="triangle-alert" size=${14} /><span>A session wanted to close this. ${t.unproven.why} This goes by itself when that is no longer so.</span></div>`}
    ${t.group?.length > 0 && html`<div class="why dim"><${Icon} name="boxes" size=${14} /><span>Built as one group, by one builder on one branch, with one check, one review and one landing: ${t.group.map((k) => html`<a class="mono" key=${k} href=${`${base}/${k}`}>${k}</a> `)}</span></div>`}
    ${failed.map((s) => html`<${Past} key=${s.id} s=${s} ...${each} />`)}
    <div class="text">${t.body ? html`<${Markdown} text=${t.body} />` : html`<p class="dim">No text yet.</p>`}
      ${t.done_when && html`<h2>Done when</h2><${Markdown} text=${t.done_when} />`}</div>
    <${WhatHappened} t=${t} project=${project} me=${me} again=${again} />
  </article>`;
}

// The question that waits for you on this ticket, with Answer, which opens its card. The hub counts this ticket
// among those the question holds up; here it says only those behind it, as the sentence above does.
function Waits({ ask, more, go }) {
  const pictures = ask.pictures?.length || 0;
  const behind = (ask.holds || 0) - 1;
  const said = [pictures && `${counted(pictures, 'picture', 'pictures')}.`, behind > 0 && `${counted(behind, 'ticket waits', 'tickets wait')} for it.`, more > 0 && `${counted(more, 'more question', 'more questions')} on this ticket.`].filter(Boolean).join(' ');
  return html`<div class="waits-here"><span class="grow"><b>${ask.question}</b>${said && html`<span class="dim">${said}</span>`}</span>
    <button type="button" class="btn needs-you" onClick=${go}>Answer</button></div>`;
}

// The last things that happened, the rest one press away, and a comment.
export function WhatHappened({ t, project, me, again }) {
  const [all, setAll] = useState(false);
  const saying = `${me} ${project.id} comment/${t.key}`;
  const [comment, setComment] = useTyped(saying);
  const list = t.activity || [];
  const shown = all ? list : list.slice(0, SHOWN);
  return html`<section class="rest happened"><h2>What happened</h2>
    ${shown.map((a) => html`<div class="when-what" key=${a.id}><span class="dim" title=${moment(a.at)}>${when(a.at)}</span><div class="told ${['trouble', 'run_trouble', 'refused', 'silent', 'gone', 'silenced'].includes(a.kind) ? 'c-trouble' : ''}"><${Said} text=${a.text} /> <span class="dim">${a.by}</span></div></div>`)}
    ${list.length > SHOWN && html`<button type="button" class="earlier dim" aria-expanded=${String(all)} onClick=${() => setAll(!all)}>${all ? 'Show less' : `${list.length - SHOWN} earlier`}</button>`}
    <form class="row" onSubmit=${(e) => { e.preventDefault(); send(saying, async (text) => { const done = await act('POST', `projects/${project.id}/tickets/${t.key}/comment`, { text }); if (done) again(); return !!done; }); }}><input class="field grow" aria-label="Comment" placeholder="Write a comment" value=${comment} onInput=${(e) => setComment(e.target.value)} />${comment.trim() && html`<button class="btn">Comment</button>`}</form>
  </section>`;
}

// What happened, as Markdown. A long text stops at the end of a sentence, and a press reads the rest.
function Said({ text }) {
  const [open, setOpen] = useState(false);
  const cut = cutAtSentence(text);
  return html`<${Markdown} text=${cut && !open ? cut : text} />${cut && html`<button type="button" class="btn quiet" style="height:28px;margin-top:4px" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>${open ? 'Show less' : 'Read on'}</button>`}`;
}

// The facts beside it: key, priority, area, milestone, how many wait for it, who works on it and where, how long.
// The rest opens in its place, under them.
function Facts({ t, live, machines, tickets, states, state, more, setMore, children }) {
  const frees = behindIt(t, tickets, states);
  const where = live && (live.machine ? machines.find((m) => m.id === live.machine)?.name || live.machine : 'their own computer');
  const works = live ? `${live.who?.name || 'A session'}, on ${where}${dotOf(live, machines) === 'off' ? `. ${stateWord(live, machines)}` : ''}` : state.column === 'closed' ? '' : t.has?.name ? `${t.has.name}, ${t.has.how === 'at work' ? 'at work' : 'next'}` : 'Nobody yet';
  const facts = [
    ['Ticket', html`<span class="mono">${t.key}</span>`],
    ['Priority', PRIORITY[t.priority] || t.priority],
    ['Area', t.area], ['Milestone', t.milestone],
    ['Frees', frees > 0 && `${frees} ${frees === 1 ? 'ticket' : 'tickets'}`],
    ['Works on it', works],
    ['So far', soFar(t.time)],
  ].filter(([, value]) => value);
  return html`<aside class="about-it" aria-label="About this ticket">
    ${facts.map(([label, value]) => html`<div class="fact" key=${label}><span class="dim">${label}</span><span>${value}</span></div>`)}
    <button type="button" class="more-word dim" aria-expanded=${String(more)} onClick=${() => setMore(!more)}>${more ? 'Less about it' : 'More about it'}</button>${children}</aside>`;
}

// The rest: the facts nobody needs every time, the branch, where the time went, the phases, the results and sessions.
function MoreAbout({ t, project, machines, state, own, again }) {
  const assignee = project.team.find((one) => one.id === t.assignee)?.name || (t.has?.how === 'next' ? `${t.has.name}, who is next` : 'Whoever is next');
  const now = (t.sessions || []).find((s) => s.id === t.session);
  const before = (t.sessions || []).filter((s) => s !== now);
  const each = { project, machines, again, ticket: t.key, free: !t.session && !t.at_ceiling && state.column !== 'closed' };
  const phased = new Set((t.flow?.phases || []).map((p) => p.state));
  const other = (t.results || []).filter((r) => !phased.has(r.state));
  return html`<section class="more-about" aria-label="More about it">
    <div class="facts-more">${[['State', state.title], ['Type', TYPE[t.type]?.[1] || t.type], ['For', assignee], ['Owner’s look', t.look ? 'Needed' : 'Not needed'], ['Waits for', own.length ? own.join(', ') : 'Nothing']]
      .map(([label, value]) => html`<div class="fact" key=${label}><span class="dim">${label}</span><span>${value}</span></div>`)}</div>
    <${BranchOf} project=${project} name=${t.branch} machines=${machines} />
    ${t.time && html`<section class="part"><h2>Where the time went</h2><${Spent} time=${t.time} /></section>`}
    ${t.flow?.phases?.length > 0 && html`<${TicketFlow} flow=${t.flow} />`}
    ${other.length > 0 && html`<section class="part"><h2>Results</h2>${other.map((r) => html`<${Outcome} key=${r.session} r=${r} />`)}</section>`}
    ${(now || before.length > 0) && html`<section class="part"><h2>Sessions</h2>${[now, ...before].filter(Boolean).map((s) => html`<${Past} key=${s.id} s=${s} ...${each} />`)}</section>`}
  </section>`;
}

// Every field at once. A field nobody here changed yet is written on top of what it says now.
function Edit({ t, project, tickets, editing, keep, stop, there, path, again }) {
  const mine = newest(editing.from, editing.mine, there);
  const clash = both(editing.from, editing.mine, there);
  const names = Object.keys(there);
  const write = (name) => (e) => keep({ mine: { ...mine, [name]: e.target.value }, from: Object.fromEntries(names.map((k) => [k, same(editing.mine[k], editing.from[k]) ? there[k] : editing.from[k]])) });
  const save = async () => {
    const fields = changed(there, mine);
    try {
      const rest = toHub(fields);
      if (Object.keys(rest).length) await call('PATCH', path, { ...rest, version: t.version });
      if (fields.state) await call('POST', `${path}/move`, { state: fields.state });
      stop(); again();
    } catch (problem) { if (problem.status === 409) await again(); toast.say(problem.status === 409 ? LATE : problem.message, 'trouble'); }
  };
  const known = (name) => [...new Set(tickets.map((x) => x[name]).filter(Boolean))];
  const pick = (name, options) => html`<label class="lab"><span>${NAMES[name]}</span><select class="field" value=${mine[name]} onChange=${write(name)}>${options}</select></label>`;
  const typed = (name, list) => html`<label class="lab"><span>${NAMES[name]}</span><input class="field" list=${list && `known-${name}`} value=${mine[name]} placeholder=${name === 'waits' ? 'Nothing' : 'None'} onInput=${write(name)} />${list && html`<datalist id=${`known-${name}`}>${list.map((v) => html`<option value=${v} />`)}</datalist>`}</label>`;
  const { states } = project.settings;
  return html`<div class="form">
    ${clash.length > 0 && html`<${Changed} what=${t.key} now=${clash.map((name) => [NAMES[name], there[name]])} />`}
    <label class="lab"><span>Title</span><input class="field" value=${mine.title} onInput=${write('title')} /></label>
    <label class="lab"><span>Text, in Markdown</span><textarea class="field code" rows="14" value=${mine.body} onInput=${write('body')}></textarea></label>
    <label class="lab"><span>Done when</span><textarea class="field code" rows="4" value=${mine.done_when} onInput=${write('done_when')}></textarea></label>
    <div class="pairs">
      ${pick('type', Object.entries(TYPE).map(([k, [, word]]) => html`<option value=${k}>${word}</option>`))}
      ${pick('priority', Object.entries(PRIORITY).map(([n, word]) => html`<option value=${n}>${word}</option>`))}
      ${typed('area', known('area'))}${typed('milestone', known('milestone'))}
      ${pick('state', Object.entries(COLUMNS).map(([c, title]) => html`<optgroup label=${title}>${states.filter((s) => s.column === c).map((s) => html`<option value=${s.id}>${s.title}</option>`)}</optgroup>`))}
      ${pick('assignee', [html`<option value="">${t.has?.how === 'next' ? `${t.has.name}, who is next` : 'Whoever is next'}</option>`, ...project.team.filter((one) => !one.lead).map((one) => html`<option value=${one.id}>${one.name}</option>`)])}
      ${pick('look', [html`<option value="">Not needed</option>`, html`<option value="yes">Needed</option>`])}
      ${typed('waits')}
    </div>
    <div class="row"><button type="button" class="btn main-act" onClick=${save}>${clash.length ? MINE : 'Save'}</button><button type="button" class="btn quiet" onClick=${stop}>Cancel</button></div></div>`;
}

// One session of the ticket: who, what was said last, and what can be done about it.
function Past({ s, project, machines, ticket, free, again }) {
  const over = ['ended', 'failed'].includes(s.state);
  const [busy, setBusy] = useState(false);
  const does = async (to, body) => { setBusy(true); await act('POST', to, body); setBusy(false); again(); };
  const words = s.state === 'failed' ? s.waiting : s.said;
  const off = dotOf(s, machines) === 'off';
  return html`<div class="item run"><a class="over" href=${`/p/${project.id}/sessions/${s.id}`} aria-label=${`${s.who.name}, ${STATE_WORDS[s.state]}`}></a>
    <${Status} state=${dotOf(s, machines)} /><span class="name">${s.who.name}</span><small class="grow">${s.ours ? '' : 'by hand, '}${off ? stateWord(s, machines) : stateWord(s, machines).toLowerCase()}, ${off ? '' : `${over ? ago(s.updated) : `since ${moment(s.started)}`}, `}${s.machine ? `on ${machines.find((m) => m.id === s.machine)?.name || s.machine}` : 'on their own computer'}</small>
    ${s.address ? html`<${Open} s=${s} quiet />` : !s.ours && html`<small class="nolink">By hand</small>`}
    ${s.ours === 1 && !over && mayChange(project) && html`<button class="btn quiet stop" disabled=${busy} onClick=${() => does(`sessions/${s.id}/stop`)}><${Icon} name="circle-stop" size=${13} />Stop</button>`}
    ${s.retry && free && mayRule(project) && html`<button class="btn quiet" disabled=${busy} title=${`Starts ${s.who.name} on ${ticket} once more, under the same limits as any start`} onClick=${() => does(`sessions/${s.id}/retry`)}><${Icon} name="refresh-cw" size=${13} />Try again</button>`}
    ${words && html`<div class="dim ${s.state === 'failed' ? '' : 'cut'}" style="flex:1 0 100%">${words}</div>`}
    ${s.todo && html`<div class="dim" style="flex:1 0 100%">${s.todo}</div>`}</div>`;
}

// One result of a session on the ticket: what it said, how it ended, and the commit, machine and time it has.
const OUTCOME = { success: ['Success', 'check', 'c-alive'], failed: ['Failed', 'x', 'c-trouble'], could_not_run: ['Could not run', 'triangle-alert', 'c-trouble'] };
function Outcome({ r }) {
  const [word, icon, cls] = OUTCOME[r.outcome] || [r.outcome, 'circle-dot', 'faint'];
  const where = [r.role, r.machine, ago(r.at), `${spent(Math.round(r.seconds))} long`].filter(Boolean).join(', ');
  return html`<div style="margin-bottom:14px"><div class="row"><${Icon} name=${icon} size=${14} cls=${cls} /><strong>${word}</strong></div>
    <p style="overflow-wrap:anywhere">${r.summary}</p>
    <small class="faint" style="overflow-wrap:anywhere">${where}${r.commit_sha ? html`, commit <span class="mono">${r.commit_sha.slice(0, 7)}</span>` : ''}</small>
    ${r.report && html`<${Markdown} text=${r.report} />`}</div>`;
}

function Start({ ticket, project, machines, close }) {
  const agents = project.team.filter((one) => one.kind === 'agent' && !one.lead);
  const [role, setRole] = useState((agents.find((one) => one.id === ticket.has?.id) || agents[0])?.id);
  const [machine, setMachine] = useState('');
  const [words, setWords] = useState('');
  const begin = async () => { const one = await act('POST', `projects/${project.id}/tickets/${ticket.key}/start`, { role, machine, words }); if (one) { close(); go(`/p/${project.id}/sessions/${one.id}`); } };
  return html`<${Dialog} title=${`Start an agent on ${ticket.key}`} close=${close} onSubmit=${begin}>
    <div class="pair"><label class="lab"><span>Agent</span><select class="field" value=${role} onChange=${(e) => setRole(e.target.value)}>${agents.map((one) => html`<option value=${one.id}>${one.name}</option>`)}</select></label>
      <label class="lab"><span>Machine</span><select class="field" value=${machine} onChange=${(e) => setMachine(e.target.value)}><option value="">Kairos picks</option>${machines.map((m) => html`<option value=${m.id} disabled=${!m.on}>${m.name}${m.on ? '' : ' (off)'}</option>`)}</select></label></div>
    <label class="lab"><span>Anything else it must know</span><textarea class="field" rows="3" value=${words} onInput=${(e) => setWords(e.target.value)}></textarea></label>
    ${ticket.waits_for.length > 0 && html`<p class="c-trouble">This ticket still waits for ${ticket.waits_for.join(', ')}.</p>`}
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act">Start</button></div>
  <//>`;
}
