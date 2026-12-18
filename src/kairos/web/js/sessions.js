// Who works on what, and what they say while they do.
import { html, useRef, useEffect, useState, Icon, ROLE, MACHINE, useData, act, ago, lasted, Markdown, Status, STATE_WORDS, Say, Ask, Problem } from './lib.js';

const GROUPS = [['Waits for you', ['waiting']], ['At work', ['working', 'starting', 'queued']], ['Quiet', ['idle']], ['Finished', ['ended', 'failed']]];

export const Where = ({ machines, id, size = 13 }) => { const m = machines.find((x) => x.id === id); return html`<span class="row" style="gap:5px" title=${m && !m.on ? 'This machine is off' : ''}><${Icon} name=${MACHINE[m?.kind] || 'server'} size=${size} /><span class="cut">${m?.name || id}${m && !m.on ? ' (off)' : ''}</span></span>`; };

export function Sessions({ project, part, sessions, overview, asks }) {
  const order = GROUPS.flatMap(([, states]) => sessions.filter((s) => states.includes(s.state)));
  // Beside the list there is room for one, so the first that matters is already open.
  const open = part[0] || (matchMedia('(min-width: 761px)').matches ? order[0]?.id : undefined);
  const base = `/p/${project.id}/sessions`;
  return html`<div class="split ${open ? 'open' : ''}">
    <nav aria-label="Sessions">
      ${!sessions.length && html`<div class="empty" style="padding:18px 8px"><h2>No sessions yet</h2><p>Open a ticket and start one, or ask the orchestrator to hand out work. Claude sessions you open yourself in this repository show up here too.</p></div>`}
      ${GROUPS.map(([title, states]) => { const here = sessions.filter((s) => states.includes(s.state)); return here.length > 0 && html`<h2 class="cap">${title}</h2>${here.map((s) => html`<a key=${s.id} class="item ${open === s.id ? 'on' : ''}" href=${`${base}/${s.id}`}>
        <div class="row"><${Icon} name=${ROLE[s.role] || 'terminal'} size=${14} cls=${s.state === 'waiting' ? 'c-bronze' : s.state === 'working' ? 'c-alive' : 'faint'} /><span class="name cut grow">${s.role === 'orchestrator' ? `Orchestrator of ${project.name}` : s.name || 'Session without a name'}</span>${s.role === 'orchestrator' && project.settings.coordinator && html`<span class="chip">coordinator</span>`}</div>
        ${s.about && html`<div class="dim cut">${s.about}</div>`}<div class="row faint" style="font-size:12px"><${Where} machines=${overview.machines} id=${s.machine} /><span class="grow"></span><span>${states[0] === 'ended' ? ago(s.updated) : lasted(s.started)}</span></div>
        ${s.state === 'working' && html`<div class="meander" style="opacity:.5;margin-top:2px"></div>`}</a>`)}`; })}
    </nav>
    <section>${open ? html`<${Session} key=${open} id=${open} project=${project} overview=${overview} ask=${asks.filter((a) => a.session === open)} />` : html`<div class="page"><div class="empty"><h2>Pick a session</h2><p>You see what it does, and you can say something to it.</p></div></div>`}</section>
  </div>`;
}

function Line({ line }) {
  if (line.kind === 'said') return html`<${Markdown} text=${line.text} />`;
  if (line.kind === 'tool') { const [name, ...rest] = line.text.split(' '); const what = rest.join(' '); const short = name.replace(/^mcp__kairos__/, 'kairos ').replace(/_/g, ' ');
    return what.length > 90 || what.includes('\n') ? html`<details class="tool-line"><summary class="row"><${Icon} name="terminal" size=${13} /><b>${short}</b><span>${what}</span></summary><pre style="white-space:pre-wrap;margin:6px 0 0 22px">${what}</pre></details>` : html`<div class="tool-line"><${Icon} name="terminal" size=${13} /><b>${short}</b><span>${what}</span></div>`; }
  if (line.kind === 'trouble') return html`<div class="trouble-line row" style="align-items:flex-start"><${Icon} name="triangle-alert" /><span>${line.text}</span></div>`;
  return html`<div class="you">${line.text}</div>`;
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
  return html`<div class="head">
      <a class="tool phone-only" aria-label="All sessions" href=${`/p/${project.id}/sessions`}><${Icon} name="chevron-left" size=${18} /></a>
      <${Status} state=${s.state} /><div class="grow"><h1 class="cut">${s.name || 'Session without a name'}</h1></div>
      ${s.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${s.ticket}`}>${s.ticket}</a>`}
      ${s.ours === 1 && !over && html`<button class="btn quiet stop" disabled=${stopping} onClick=${async () => { setStopping(true); if (!(await act('POST', `sessions/${id}/stop`))) setStopping(false); }}><${Icon} name="circle-stop" size=${14} />${stopping ? 'Stopping' : 'Stop'}</button>`}
    </div>
    <div class="row dim" style="padding:8px 16px;border-bottom:1px solid var(--line);flex-wrap:wrap;gap:4px 18px;font-size:12px">
      <span class=${s.state === 'waiting' ? 'c-bronze' : ''}>${STATE_WORDS[s.state]}${s.state === 'waiting' && s.waiting ? `: ${s.waiting}` : ''}</span><${Where} machines=${overview.machines} id=${s.machine} />
      ${s.branch && html`<span class="row mono" style="gap:5px"><${Icon} name="git-branch" size=${13} />${s.branch}</span>`}
      <span title="How long it ran">${lasted(s.started, over ? s.updated : undefined)}</span>${s.cost > 0 && html`<span title="What this would cost at API prices. A Claude plan is not billed this way.">$${s.cost.toFixed(2)} at API prices</span>`}</div>
    <div class="log" ref=${log} onScroll=${(e) => { atEnd.current = e.target.scrollHeight - e.target.scrollTop - e.target.clientHeight < 60; }}>
      ${!s.ours && html`<div class="empty"><h2>Opened by hand</h2><p>Somebody started this session at the machine, so Kairos sees that it is there and what state it is in, but not what it says.</p><p class="mono">${s.folder}</p></div>`}
      ${s.log.map((line) => html`<${Line} key=${line.id} line=${line} />`)}
      ${ask.map((a) => html`<${Ask} key=${a.id} ask=${a} />`)}
      ${s.state === 'failed' && s.waiting && html`<div class="trouble-line">${s.waiting}</div>`}
      ${s.state === 'working' && html`<div class="meander" style="max-width:96px"></div>`}
    </div>
    ${s.ours === 1 && html`<${Say} hint=${over ? 'Say something to wake it up again' : 'Say something to this session'} onSay=${async (text) => { atEnd.current = true; const ok = await act('POST', `sessions/${id}/say`, { text }); again(); return ok; }} />`}`;
}
