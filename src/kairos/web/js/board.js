// The board: every ticket in three columns, grouped by state. Drag one to change its state or its place.
import { html, useState, useMemo, useRef, useEffect, Icon, whoIcon, useData, act, call, go, ago, moment, remembered, Markdown, Status, STATE_WORDS, Open, whyNoLink, Dialog, Problem, toast, mayChange, mayRule } from './lib.js';

const COLUMNS = { backlog: 'Backlog', active: 'In progress', closed: 'Closed' };
const TYPE = { story: ['bookmark', 'Story'], bug: ['bug', 'Bug'], finding: ['lightbulb', 'Finding'], task: ['list-todo', 'Task'], gate: ['git-merge', 'Gate'] };
const FIRST_ROWS = 25;

const PRIORITY = { 1: 'First', 2: 'Soon', 3: 'Normal', 4: 'Later', 5: 'Last' };
const Priority = ({ n }) => n === 3 ? null : html`<span title=${`Priority: ${PRIORITY[n]}`} class="row" style="gap:2px">${[1, 2, 3].map((i) => html`<i style=${`width:3px;height:${4 + i * 2}px;border-radius:1px;align-self:flex-end;background:${i <= (n === 1 ? 3 : n === 2 ? 2 : n === 4 ? 1 : 0) ? (n === 1 ? 'var(--trouble)' : 'var(--dim)') : 'var(--line-strong)'}`}></i>`)}</span>`;

// Who has this ticket. In the backlog only when somebody was given it.
function Has({ has, session, column }) {
  if (has?.how === 'at work') return html`<div class="live"><${Icon} name=${whoIcon(has)} size=${13} cls=${session?.state === 'waiting' ? 'c-bronze' : 'c-alive'} /><span>${has.name}${session?.state === 'waiting' ? ' waits for you' : session?.state === 'held' ? ' goes on when there is a place' : ''}</span><span class="meander ${session?.state === 'working' ? '' : session?.state === 'waiting' ? 'waiting' : 'still'}"></span></div>`;
  if (column === 'closed' || (column === 'backlog' && has?.how !== 'assigned')) return null;
  return html`<div class="live">${has && html`<${Icon} name=${whoIcon(has)} size=${13} />`}<span>${!has ? 'Nobody has it' : has.how === 'assigned' ? `For ${has.name}` : `${has.name} is next`}</span></div>`;
}

// Why nobody works on this ticket. Red is what stops everybody; the rest only keeps it from starting by itself.
const WAITS = { waits: 'lock', person: 'user', owner: 'user' };
const Why = ({ why, size }) => why && html`<div class="why ${why.starts ? '' : 'c-trouble'}"><${Icon} name=${WAITS[why.rule] || (why.starts ? 'play' : 'triangle-alert')} size=${size} /><span>${why.text}</span></div>`;

function Card({ ticket, session, column, selected, drag, base }) {
  const [icon, word] = TYPE[ticket.type];
  return html`<a class="card ${column} ${selected ? 'sel' : ''} ${drag.key === ticket.key ? 'drag' : ''} ${drag.before === ticket.key ? 'above' : ''}" href=${`${base}/${ticket.key}`}
    draggable=${drag.able ? 'true' : 'false'} data-key=${ticket.key}
    onDragStart=${(e) => { e.dataTransfer.setData('text/plain', ticket.key); e.dataTransfer.effectAllowed = 'move'; drag.begin(ticket.key); }} onDragEnd=${drag.end}>
    <div class="meta">${ticket.type !== 'story' && html`<span title=${word}><${Icon} name=${icon} size=${13} /></span>`}<span class="mono dim">${ticket.key}</span>${ticket.repo && html`<span class="faint">${ticket.repo}</span>`}${ticket.gate && html`<span class="row faint" style="gap:3px" title=${`Under the gate ${ticket.gate}: it is landed and tested with it, and closes with it`}><${Icon} name="git-merge" size=${12} />${ticket.gate}</span>`}<span class="grow"></span>
      ${ticket.waits_for.length > 0 && ticket.why?.rule !== 'waits' && html`<span class="row c-trouble" style="gap:4px" title=${`Waits for ${ticket.waits_for.join(', ')}`}><${Icon} name="lock" size=${12} />${ticket.waits_for.length === 1 ? ticket.waits_for[0] : ticket.waits_for.length}</span>`}<${Priority} n=${ticket.priority} /></div>
    <div class="title">${ticket.title}</div>
    ${ticket.type === 'gate' && column !== 'closed' && html`<div class="meta"><span>Over ${ticket.covers.length} ${ticket.covers.length === 1 ? 'ticket' : 'tickets'}${ticket.covers.length ? `, ${ticket.covers.filter((k) => !ticket.waits_for.includes(k)).length} of them here or further` : ''}</span></div>`}
    ${column !== 'closed' && (ticket.area || ticket.milestone) && html`<div class="meta">${ticket.milestone && html`<span>${ticket.milestone}</span>`}${ticket.milestone && ticket.area && html`<span>·</span>`}${ticket.area && html`<span>${ticket.area}</span>`}</div>`}
    ${ticket.at_ceiling > 0 && !ticket.why && html`<div class="meta c-trouble"><${Icon} name="triangle-alert" size=${12} /><span>Had ${ticket.at_ceiling} ${ticket.at_ceiling === 1 ? 'session' : 'sessions'}: no more start</span></div>`}
    ${ticket.no_gate && html`<div class="meta c-trouble" title="On main under no gate: no tester starts on it, so it never reaches done"><${Icon} name="triangle-alert" size=${12} /><span>On main under no gate</span></div>`}
    ${ticket.unproven.why && html`<div class="meta c-trouble" title=${ticket.unproven.why}><${Icon} name="triangle-alert" size=${12} /><span>Did not close: not on the main branch</span></div>`}
    ${ticket.why?.rule !== 'person' && html`<${Has} has=${ticket.has} session=${session} column=${column} />`}
    <${Why} why=${ticket.why} size=${12} />
  </a>`;
}

function Group({ state, tickets, most, sessions, column, selected, drag, base, project }) {
  const [shut, setShut] = remembered(`shut.${project}.${state.id}`, false);
  const [all, setAll] = useState(false);
  const shown = all ? tickets : tickets.slice(0, FIRST_ROWS);
  return html`<div class="group ${shut ? 'shut' : ''} ${drag.over === state.id ? 'over' : ''}"
    onDragOver=${(e) => { e.preventDefault(); const card = e.target.closest('.card'); drag.move(state.id, card && card.dataset.key !== drag.key ? card.dataset.key : null); }}
    onDrop=${(e) => { e.preventDefault(); drag.drop(state.id); }}>
    <button aria-expanded=${String(!shut)} onClick=${() => setShut(!shut)}><${Icon} name="chevron-down" size=${14} />${state.title}<span class="faint">${tickets.length}${most ? ` of ${most}` : ''}</span></button>
    ${!shut && shown.map((t) => html`<${Card} key=${t.key} ticket=${t} column=${column} session=${sessions[t.session]} selected=${selected === t.key} drag=${drag} base=${base} />`)}
    ${!shut && !tickets.length && html`<div class="none">Nothing here</div>`}
    ${!shut && shown.length < tickets.length && html`<button class="none" onClick=${() => setAll(true)}>Show ${tickets.length - shown.length} more</button>`}
  </div>`;
}

export function Board({ project, part, sessions, asks, overview }) {
  const base = `/p/${project.id}/board`;
  const { data: tickets, error, again } = useData(`projects/${project.id}/tickets`, project.id, ['tickets', 'projects', 'machines']);
  const [words, setWords] = useState('');
  const [type, setType] = remembered(`type.${project.id}`, '');
  const [area, setArea] = remembered(`area.${project.id}`, '');
  const [milestone, setMilestone] = remembered(`milestone.${project.id}`, '');
  const [adding, setAdding] = useState(false);
  const [dragging, setDragging] = useState({ key: null, over: null, before: null });
  const byId = useMemo(() => Object.fromEntries(sessions.map((s) => [s.id, s])), [sessions]);
  const { states, at_most } = project.settings;

  useEffect(() => {
    const key = (e) => { if (e.key === 'c' && mayChange(project) && !e.metaKey && !e.ctrlKey && !e.target.closest('input, textarea, select, [role=dialog]')) { e.preventDefault(); setAdding(true); } };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, []);

  if (error && !tickets) return html`<${Problem} error=${error} />`;
  if (!tickets) return null;
  const find = words.toLowerCase();
  const seen = tickets.filter((t) => (!find || `${t.key} ${t.title} ${t.area} ${t.milestone}`.toLowerCase().includes(find)) && (!type || t.type === type) && (!area || t.area === area) && (!milestone || t.milestone === milestone));
  const named = (field) => [...new Set(tickets.map((t) => t[field]).filter(Boolean))].sort();
  const writes = mayChange(project);
  const drag = {
    ...dragging, able: writes,
    begin: (key) => setDragging({ key, over: null, before: null }),
    end: () => setDragging({ key: null, over: null, before: null }),
    move: (over, before) => (over !== dragging.over || before !== dragging.before) && setDragging({ ...dragging, over, before }),
    drop: async (state) => { if (!writes) return; const { key, before } = dragging; setDragging({ key: null, over: null, before: null }); if (key && (await act('POST', `projects/${project.id}/tickets/${key}/move`, { state, before }))) again(); },
  };
  const filtered = find || type || area || milestone;
  const open = part[0];

  return html`<div class="head">
      <h1>Board</h1>
      <div class="find" style="max-width:240px"><${Icon} name="filter" size=${14} /><input aria-label="Filter the tickets" placeholder="Filter" value=${words} onInput=${(e) => setWords(e.target.value)} style="background:none;border:0;outline:0;width:100%;color:var(--text)" /></div>
      <${Pick} label="Type" value=${type} set=${setType} options=${Object.entries(TYPE).map(([id, [, word]]) => [id, word])} />
      ${named('area').length > 0 && html`<${Pick} label="Area" value=${area} set=${setArea} options=${named('area').map((a) => [a, a])} />`}
      ${named('milestone').length > 0 && html`<${Pick} label="Milestone" value=${milestone} set=${setMilestone} options=${named('milestone').map((m) => [m, m])} />`}
      ${filtered && html`<button class="btn quiet" onClick=${() => { setWords(''); setType(''); setArea(''); setMilestone(''); }}>Show all</button>`}
      <span class="grow"></span>
      ${writes && html`<button class="btn main-act" onClick=${() => setAdding(true)} title="New ticket (C)"><${Icon} name="plus" size=${15} width=${2} />New ticket</button>`}
    </div>
    ${project.unread.map((line) => html`<p key=${line} class="row dim" style="padding:6px 16px;align-items:flex-start;overflow-wrap:anywhere"><${Icon} name="triangle-alert" size=${14} cls="c-bronze" /><span>${line}</span></p>`)}
    <div class="holds">
      ${tickets.length === 0 ? html`<div class="page"><div class="empty"><h2>No tickets yet</h2><p>${mayRule(project) ? `Add the first one, or tell ${project.team.some((one) => one.lead && one.id === 'product') ? 'Product' : 'the orchestrator'} what you want and let it write them.` : writes ? 'Add the first one.' : 'The owner and the members add them.'}</p></div></div>` : html`<div class="board">
        ${Object.entries(COLUMNS).map(([id, title]) => { const mine = states.filter((s) => s.column === id); const inside = seen.filter((t) => mine.some((s) => s.id === t.state));
          return html`<section class="col" aria-label=${title}><header><h2>${title}</h2><span class="faint">${inside.length}${filtered ? ` of ${tickets.filter((t) => mine.some((s) => s.id === t.state)).length}` : ''}</span></header>
            <div>${(id === 'backlog' ? [...mine].reverse() : mine).map((state) => html`<${Group} key=${state.id} state=${state} column=${id} project=${project.id} tickets=${order(inside.filter((t) => t.state === state.id), id)} most=${at_most[state.id]} sessions=${byId} selected=${open} drag=${drag} base=${base} />`)}</div></section>`; })}
      </div>`}
      ${open && html`<${Ticket} key=${open} project=${project} id=${open} close=${() => go(base)} sessions=${sessions} tickets=${tickets} asks=${asks} machines=${overview.machines} />`}
    </div>
    ${adding && html`<${NewTicket} project=${project} tickets=${tickets} close=${() => setAdding(false)} />`}`;
}

const order = (tickets, column) => (column === 'closed' ? [...tickets].sort((a, b) => b.updated - a.updated) : tickets);
const Pick = ({ label, value, set, options }) => html`<select class="field" style="width:auto;max-width:180px" aria-label=${label} value=${value} onChange=${(e) => set(e.target.value)}><option value="">${label}: all</option>${options.map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select>`;

function NewTicket({ project, close }) {
  const [t, set] = useState({ title: '', body: '', done_when: '', type: 'story', area: '', milestone: '', priority: 3 });
  const put = (name) => (e) => set({ ...t, [name]: name === 'priority' ? Number(e.target.value) : e.target.value });
  const add = async () => { const made = await act('POST', `projects/${project.id}/tickets`, t); if (made) { close(); go(`/p/${project.id}/board/${made.key}`); } };
  return html`<${Dialog} title="New ticket" close=${close} onSubmit=${add}>
    <label class="lab"><span>What must be done</span><input class="field" value=${t.title} onInput=${put('title')} /></label>
    <label class="lab"><span>More about it</span><textarea class="field" rows="5" value=${t.body} onInput=${put('body')}></textarea></label>
    <label class="lab"><span>Done when</span><textarea class="field" rows="2" placeholder="How will you see that it works?" value=${t.done_when} onInput=${put('done_when')}></textarea></label>
    <div class="pair">
      <label class="lab"><span>Type</span><select class="field" value=${t.type} onChange=${put('type')}>${Object.entries(TYPE).map(([id, [, word]]) => html`<option value=${id}>${word}</option>`)}</select></label>
      <label class="lab"><span>Priority</span><select class="field" value=${t.priority} onChange=${put('priority')}>${Object.entries(PRIORITY).map(([n, word]) => html`<option value=${n}>${word}</option>`)}</select></label>
      <label class="lab"><span>Area</span><input class="field" value=${t.area} onInput=${put('area')} /></label>
      <label class="lab"><span>Milestone</span><input class="field" value=${t.milestone} onInput=${put('milestone')} /></label>
    </div>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!t.title.trim()}>Add ticket</button></div>
  <//>`;
}

function Ticket({ project, id, close, sessions, tickets, machines }) {
  const path = `projects/${project.id}/tickets/${id}`;
  const { data: t, error, again } = useData(path, project.id, ['tickets', 'sessions', 'activity', 'projects', 'machines']);
  const [editing, setEditing] = useState(null);
  const [comment, setComment] = useState('');
  const [starting, setStarting] = useState(false);
  useEffect(() => {
    const key = (e) => { if (e.key === 'Escape' && !e.target.closest('input, textarea, select, [role=dialog]')) close(); };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, []);
  if (error && !t) return html`<aside class="drawer"><div class="head"><span class="grow"></span><button class="tool" aria-label="Close" onClick=${close}><${Icon} name="x" /></button></div><${Problem} error=${error} /></aside>`;
  if (!t) return html`<aside class="drawer"></aside>`;
  const { states } = project.settings;
  const early = project.settings.free_when === 'landed';
  const writes = mayChange(project);
  const starts = mayRule(project); // whose machine it is, Kairos cannot tell yet
  const state = states.find((s) => s.id === t.state);
  const live = sessions.find((s) => s.id === t.session);
  const under = tickets.find((x) => x.key === t.key)?.gate;
  const change = async (fields) => { if (await act('PATCH', path, { ...fields, version: t.version })) again(); };
  const save = async () => { try { await call('PATCH', path, { ...editing, version: editing.version }); setEditing(null); again(); } catch (problem) { toast.say(problem.message, 'trouble'); } };
  const fact = (label, name, list) => html`<label class="lab"><span>${label}</span><input class="field" list=${`known-${name}`} value=${t[name]} placeholder="None" onChange=${(e) => change({ [name]: e.target.value.trim() })} /><datalist id=${`known-${name}`}>${list.map((v) => html`<option value=${v} />`)}</datalist></label>`;
  const known = (name) => [...new Set(tickets.map((x) => x[name]).filter(Boolean))];

  return html`<aside class="drawer" aria-label=${`Ticket ${t.key}`}>
    <div class="head"><${Icon} name=${TYPE[t.type][0]} size=${15} cls="dim" /><span class="mono">${t.key}</span><span class="grow"></span>
      ${starts && !live && !t.at_ceiling && state.column !== 'closed' && !editing && html`<button class="btn main-act" onClick=${() => setStarting(true)}><${Icon} name="play" size=${13} width=${2} />Start an agent</button>`}
      ${writes && !editing && html`<button class="tool" title="Edit" aria-label="Edit" onClick=${() => setEditing({ title: t.title, body: t.body, done_when: t.done_when, version: t.version })}><${Icon} name="pencil" size=${15} /></button>`}
      <button class="tool" title="Close (Esc)" aria-label="Close" onClick=${close}><${Icon} name="x" /></button></div>
    <div class="scroll"><div class="inside">
      ${editing ? html`<div class="form">
          <label class="lab"><span>Title</span><input class="field" value=${editing.title} onInput=${(e) => setEditing({ ...editing, title: e.target.value })} /></label>
          <label class="lab"><span>Text, in Markdown</span><textarea class="field code" rows="14" value=${editing.body} onInput=${(e) => setEditing({ ...editing, body: e.target.value })}></textarea></label>
          <label class="lab"><span>Done when</span><textarea class="field code" rows="4" value=${editing.done_when} onInput=${(e) => setEditing({ ...editing, done_when: e.target.value })}></textarea></label>
          <div class="row"><button class="btn main-act" onClick=${save}>Save</button><button class="btn quiet" onClick=${() => setEditing(null)}>Cancel</button></div></div>`
      : html`<h1>${t.title}</h1>
        ${live && html`<a class="ask" style="border-color:var(--line-strong);background:var(--container)" href=${`/p/${project.id}/sessions/${live.id}`}><div class="row"><${Icon} name=${whoIcon(t.has)} cls=${live.state === 'waiting' ? 'c-bronze' : 'c-alive'} /><b>${t.has?.name}</b><span class="dim">${STATE_WORDS[live.state]} on ${machines.find((m) => m.id === live.machine)?.name || live.machine}</span><span class="grow"></span><${Icon} name="chevron-right" size=${14} cls="faint" /></div>${live.said && html`<div class="cut dim">${live.said}</div>`}<div class="meander ${live.state === 'working' ? '' : live.state === 'waiting' ? 'waiting' : 'still'}"></div></a>`}
        <fieldset class="facts" disabled=${!writes}>
          <label class="lab"><span>For</span><select class="field" value=${t.assignee} onChange=${async (e) => { if (!(await act('PATCH', path, { assignee: e.target.value }))) e.target.value = t.assignee; again(); }}><option value="">${t.has?.how === 'next' ? `${t.has.name}, who is next` : 'Whoever is next'}</option>${project.team.filter((one) => !one.lead).map((one) => html`<option value=${one.id}>${one.name}</option>`)}</select></label>
          <label class="lab"><span>State</span><select class="field" value=${t.state} onChange=${async (e) => { if (!(await act('POST', `${path}/move`, { state: e.target.value }))) e.target.value = t.state; again(); }}>${Object.entries(COLUMNS).map(([c, title]) => html`<optgroup label=${title}>${states.filter((s) => s.column === c).map((s) => html`<option value=${s.id}>${s.title}</option>`)}</optgroup>`)}</select></label>
          <label class="lab"><span>Type</span><select class="field" value=${t.type} onChange=${(e) => change({ type: e.target.value })}>${Object.entries(TYPE).map(([k, [, word]]) => html`<option value=${k}>${word}</option>`)}</select></label>
          <label class="lab"><span>Priority</span><select class="field" value=${t.priority} onChange=${(e) => change({ priority: Number(e.target.value) })}>${Object.entries(PRIORITY).map(([n, word]) => html`<option value=${n}>${word}</option>`)}</select></label>
          ${fact('Area', 'area', known('area'))}${fact('Milestone', 'milestone', known('milestone'))}
          <label class="lab"><span>Waits for</span><input class="field mono" value=${t.blocked_by.join(', ')} placeholder="Nothing" onChange=${(e) => change({ blocked_by: e.target.value.split(/[\s,]+/).filter(Boolean) })} /></label>
          ${early && t.blocked_by.length > 0 && html`<label class="lab"><span>Waits until they are</span><select class="field" value=${t.needs_test ? 'done' : 'landed'} onChange=${(e) => change({ needs_test: e.target.value === 'done' })}><option value="landed">On main</option><option value="done">Tested and done</option></select></label>`}
          ${project.repos.length > 0 && html`<label class="lab"><span>Repository</span><select class="field" value=${t.repo} onChange=${(e) => change({ repo: e.target.value })}><option value="">The first</option>${project.repos.map((r) => html`<option value=${r.name}>${r.name}</option>`)}</select></label>`}
          ${t.type === 'gate' && html`<label class="lab" style="grid-column:1/-1"><span>Covers: the tickets that are landed and tested together</span><input class="field mono" value=${t.covers.join(', ')} placeholder="None yet" onChange=${(e) => change({ covers: e.target.value.split(/[\s,]+/).filter(Boolean) })} /></label>`}
        </fieldset>
        ${under && html`<div class="row dim" style="flex-wrap:wrap"><${Icon} name="git-merge" size=${14} />Under the gate <a class="chip mono" href=${`/p/${project.id}/board/${under}`}>${under}</a> and closes with it</div>`}
        ${t.no_gate && html`<${NoGate} ticket=${t} project=${project} tickets=${tickets} path=${path} again=${again} writes=${writes} />`}
        ${!t.waits_for.length && !(t.why?.rule === 'ticket_full') && html`<${Why} why=${t.why} size=${14} />`}
        ${t.waits_for.length > 0 && html`<div class="row c-trouble" style="flex-wrap:wrap"><${Icon} name="lock" size=${14} />${t.type === 'gate' ? 'Waits until these come as far as it stands:' : early && !t.needs_test ? 'Waits until these are on main:' : early ? 'Needs the test of these, so it waits until they are done:' : 'Cannot start before these close:'} ${t.waits_for.map((k) => html`<a class="chip mono" href=${`/p/${project.id}/board/${k}`}>${k}</a>`)}</div>`}
        ${t.at_ceiling > 0 && html`<div class="row c-trouble"><${Icon} name="triangle-alert" size=${14} />Had ${t.at_ceiling} ${t.at_ceiling === 1 ? 'session' : 'sessions'}, the most this project allows on one ticket. No more start until ${starts ? 'you raise' : 'the owner raises'} the number in the project settings.</div>`}
        ${t.unproven.why && html`<div class="row c-trouble"><${Icon} name="triangle-alert" size=${14} /><span class="grow" style="overflow-wrap:anywhere">A session wanted to close this. ${t.unproven.why} This goes by itself when that is no longer so.</span></div>`}
        ${t.body ? html`<${Markdown} text=${t.body} />` : html`<p class="faint">No text yet.</p>`}
        ${t.done_when && html`<section class="part"><h2><${Icon} name="check" size=${14} cls="c-alive" />Done when</h2><${Markdown} text=${t.done_when} /></section>`}
        ${t.sessions.length > 0 && html`<section class="part"><h2>Sessions</h2>${t.sessions.map((s) => html`<${Past} key=${s.id} s=${s} project=${project} machines=${machines} again=${again} free=${!t.session && !t.at_ceiling && state.column !== 'closed'} ticket=${t.key} />`)}</section>`}
        <section class="part"><h2>What happened</h2>
          <form class="row" style="margin-bottom:12px" onSubmit=${async (e) => { e.preventDefault(); if (comment.trim() && (await act('POST', `${path}/comment`, { text: comment }))) { setComment(''); again(); } }}><input class="field grow" aria-label="Comment" placeholder="Write a comment" value=${comment} onInput=${(e) => setComment(e.target.value)} /><button class="btn" disabled=${!comment.trim()}>Comment</button></form>
          <${Happened} list=${t.activity} /></section>`}
    </div></div>
    ${starting && html`<${Start} ticket=${t} project=${project} machines=${machines} close=${() => setStarting(false)} />`}
  </aside>`;
}

// On main under no gate, no tester starts on it, so it never reaches done. Whoever may change it puts it under
// a gate, or marks it done with a reason. Both go through the same rules as any other change.
function NoGate({ ticket, project, tickets, path, again, writes }) {
  const { states } = project.settings;
  const open = tickets.filter((x) => x.type === 'gate' && states.find((s) => s.id === x.state)?.column !== 'closed');
  const [pick, setPick] = useState(open[0]?.key || '');
  const [why, setWhy] = useState('');
  const chosen = open.find((x) => x.key === pick) || open[0];
  const done = states.find((s) => s.column === 'closed');
  const under = async () => { if (chosen && (await act('PATCH', `projects/${project.id}/tickets/${chosen.key}`, { covers: [...chosen.covers, ticket.key], version: chosen.version }))) again(); };
  const finish = async () => { if (why.trim() && (await act('POST', `${path}/move`, { state: done.id, why: why.trim() }))) again(); };
  return html`<div class="row c-trouble" style="flex-wrap:wrap"><${Icon} name="triangle-alert" size=${14} /><span class="grow" style="overflow-wrap:anywhere">On main under no gate. No tester starts on it, so it never reaches done.</span></div>
    ${writes && html`<div class="form">
      ${chosen && html`<div class="row" style="flex-wrap:wrap"><select class="field grow" aria-label="Gate" value=${chosen.key} onChange=${(e) => setPick(e.target.value)}>${open.map((x) => html`<option value=${x.key}>${x.key}: ${x.title}</option>`)}</select><button class="btn" onClick=${under}>Put under this gate</button></div>`}
      <div class="row" style="flex-wrap:wrap"><input class="field grow" aria-label="Reason" placeholder="Why it is done, in one sentence" value=${why} onInput=${(e) => setWhy(e.target.value)} /><button class="btn" disabled=${!why.trim()} onClick=${finish}>Mark done</button></div>
    </div>`}`;
}

// One session in the ticket's list: who, what was said last, and what can be done about it.
function Past({ s, project, machines, ticket, free, again }) {
  const over = ['ended', 'failed'].includes(s.state);
  const [busy, setBusy] = useState(false);
  const does = async (path, body) => { setBusy(true); await act('POST', path, body); setBusy(false); again(); };
  const words = s.state === 'failed' ? s.waiting : s.said;
  return html`<div class="item run"><a class="over" href=${`/p/${project.id}/sessions/${s.id}`} aria-label=${`${s.who.name}, ${STATE_WORDS[s.state]}`}></a>
    <${Status} state=${s.state} /><span class="name">${s.who.name}</span><small class="grow">${s.ours ? '' : 'by hand, '}${STATE_WORDS[s.state].toLowerCase()}, ${over ? ago(s.updated) : `since ${moment(s.started)}`}, ${s.machine ? `on ${machines.find((m) => m.id === s.machine)?.name || s.machine}` : 'on their own computer'}</small>
    ${s.address ? html`<${Open} s=${s} quiet />` : html`<small class="nolink" title=${whyNoLink(s, machines)}>${s.ours ? 'No link' : 'By hand'}</small>`}
    ${s.ours === 1 && !over && mayChange(project) && html`<button class="btn quiet stop" disabled=${busy} onClick=${() => does(`sessions/${s.id}/stop`)}><${Icon} name="circle-stop" size=${13} />Stop</button>`}
    ${s.ours === 1 && over && free && mayRule(project) && html`<button class="btn quiet" disabled=${busy} title=${`Starts ${s.who.name} on ${ticket} once more`} onClick=${() => does(`projects/${project.id}/tickets/${ticket}/start`, { role: s.role })}><${Icon} name="refresh-cw" size=${13} />Try again</button>`}
    ${words && html`<div class="dim cut" style="flex:1 0 100%">${words}</div>`}</div>`;
}

const KIND = { assign: 'user', comment: 'message-square', move: 'circle-dot', start: 'play', stop: 'circle-stop', trouble: 'triangle-alert', run: 'clock', ran: 'check', run_trouble: 'triangle-alert', unproven: 'triangle-alert', fails: 'triangle-alert', fails_more: 'triangle-alert', fails_again: 'triangle-alert', passes: 'check', ask: 'hand', decision: 'check', decided: 'scale', overturned: 'history', new: 'plus', edit: 'pencil', doc: 'book-text', project: 'boxes' };
export const Happened = ({ list, keys, base }) => html`<div style="display:grid;gap:9px">${list.map((a) => html`<div class="row" style="align-items:flex-start"><${Icon} name=${KIND[a.kind] || 'circle-dot'} size=${14} cls=${['trouble', 'run_trouble'].includes(a.kind) ? 'c-trouble' : a.kind === 'ask' ? 'c-bronze' : 'faint'} /><div class="grow" style="margin-top:-2px;overflow-wrap:anywhere">${keys && a.ticket && html`<a class="mono c-bronze" href=${`${base}/board/${a.ticket}`}>${a.ticket}</a> `}<span style="white-space:pre-wrap">${a.text}</span> <small title=${moment(a.at)}>${a.by}, ${ago(a.at)}</small></div></div>`)}</div>`;

function Start({ ticket, project, machines, close }) {
  const agents = project.team.filter((one) => one.kind === 'agent' && !one.lead);
  const [role, setRole] = useState((agents.find((one) => one.id === ticket.has?.id) || agents[0])?.id);
  const [machine, setMachine] = useState('');
  const [words, setWords] = useState('');
  const begin = async () => { const one = await act('POST', `projects/${project.id}/tickets/${ticket.key}/start`, { role, machine, words }); if (one) { close(); go(`/p/${project.id}/sessions/${one.id}`); } };
  return html`<${Dialog} title=${`Start an agent on ${ticket.key}`} close=${close} onSubmit=${begin}>
    <div class="pair"><label class="lab"><span>Agent</span><select class="field" value=${role} onChange=${(e) => setRole(e.target.value)}>${agents.map((one) => html`<option value=${one.id}>${one.name}</option>`)}</select></label>
      <label class="lab"><span>Machine</span><select class="field" value=${machine} onChange=${(e) => setMachine(e.target.value)}><option value="">Where this agent runs</option>${machines.map((m) => html`<option value=${m.id} disabled=${!m.on}>${m.name}${m.on ? '' : ' (off)'}</option>`)}</select></label></div>
    <label class="lab"><span>Anything else it must know</span><textarea class="field" rows="3" value=${words} onInput=${(e) => setWords(e.target.value)}></textarea></label>
    ${ticket.waits_for.length > 0 && html`<p class="c-trouble">This ticket still waits for ${ticket.waits_for.join(', ')}.</p>`}
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act">Start</button></div>
  <//>`;
}
