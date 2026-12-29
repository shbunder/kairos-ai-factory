// The flow of a project (KAI-317): the phases a ticket goes through, with each step and every round of it; the names
// of the steps, for the board; and the setup of the phases in the settings.
import { html, useState, Icon, act, ago, Dialog, Markdown, useData } from './lib.js';
import { spent } from './time.js';

// What a round or a step came to, in words, with its colour and icon: green is alive, red is trouble, bronze waits.
const OUTCOME = { success: ['Success', 'check', 'c-alive'], failed: ['Failed', 'x', 'c-trouble'], 'could not run': ['Could not run', 'triangle-alert', 'c-trouble'] };
const SAID = { success: ['Yes', ...OUTCOME.success.slice(1)], failed: ['No', ...OUTCOME.failed.slice(1)] }; // a round of a person
const cameTo = (r) => (r.role === 'person' && SAID[r.outcome]) || OUTCOME[r.outcome] || [r.outcome, 'circle-dot', 'faint'];
const STEP = { done: ['Done', 'check', 'c-alive'], now: ['Now', 'circle-dot', 'c-alive'], next: ['Next', 'circle', 'faint'], failed: ['Failed', 'triangle-alert', 'c-trouble'] };
const WHERE = { now: 'Now', passed: 'Passed', later: 'Later' };
const KIND = { agent: ['bot', 'An agent'], command: ['terminal', 'A command'], person: ['user', 'A person'], wait: ['clock', 'A wait'] };

// The sentence of the ticket, the phases with their steps; the rounds of each step, one button each.
export function TicketFlow({ flow }) {
  const [report, setReport] = useState(null);
  if (!flow?.phases?.length) return null;
  return html`<section class="flow" aria-label="Phases of this ticket">
    <p class="flow-now">${flow.sentence}</p>
    <div class="phases">${flow.phases.map((phase) => html`<section class="phase ${phase.at}" key=${phase.state} aria-label=${phase.title}>
      <header><h3>${phase.title}</h3><span class="faint">${WHERE[phase.at]}</span></header>
      ${phase.steps.map((step) => html`<div class="step" key=${step.index}>
        <div class="row" style="min-width:0"><${Icon} name=${KIND[step.kind][0]} size=${13} cls="faint" /><span class=${step.kind === 'command' ? 'mono cut grow' : 'cut grow'} title=${step.label}>${step.label}</span>
          <span class="row ${STEP[step.status][2]}" style="gap:4px;"><${Icon} name=${STEP[step.status][1]} size=${12} />${STEP[step.status][0]}</span></div>
        ${step.with?.length > 0 && html`<span class="dim round-none">Together with ${step.with.join(', ')}</span>`}
        ${step.rounds.length === 0 && html`<span class="faint round-none">${step.kind === 'person' ? 'Not answered yet' : 'Not run yet'}</span>`}
        ${step.rounds.map((r, n) => html`<button class="round" key=${n} onClick=${() => setReport({ r, n: n + 1, step, phase })} aria-label=${`Round ${n + 1} of ${step.label}: ${cameTo(r)[0]}. Open the report`}>
          <span class="faint">Round ${n + 1}</span><span class="row ${cameTo(r)[2]}" style="gap:4px"><${Icon} name=${cameTo(r)[1]} size=${12} />${cameTo(r)[0]}</span>
          <span class="faint">${spent(Math.round(r.seconds))}, ${ago(r.at)}${r.with?.length ? `, with ${r.with.join(', ')}` : ''}</span></button>`)}
      </div>`)}
    </section>`)}</div>
    ${report && html`<${Report} ...${report} close=${() => setReport(null)} />`}
  </section>`;
}

// One round in full: its sentence, its report or output, and where and when it came.
function Report({ r, n, step, phase, close }) {
  const [word, , colour] = cameTo(r);
  return html`<${Dialog} title=${`${phase.title}: ${step.label}, round ${n}`} close=${close} onSubmit=${close}>
    <p class="row" style="gap:6px"><strong class=${colour}>${word}</strong><span class="faint">${spent(Math.round(r.seconds))} long, ${ago(r.at)}${r.machine ? `, on ${r.machine}` : ''}${r.with?.length ? `, together with ${r.with.join(', ')}` : ''}</span></p>
    <p style="overflow-wrap:anywhere">${r.summary}</p>
    ${r.commit && html`<p class="faint mono">Commit ${r.commit.slice(0, 7)}</p>`}
    ${r.report && (r.role === 'command' ? html`<pre class="mono report" style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:50vh;overflow:auto">${r.report}</pre>` : html`<${Markdown} text=${r.report} />`)}
    <div class="row"><span class="grow"></span><button class="btn main-act">Close</button></div><//>`;
}

// The steps of a state's phase, each with its kind and its name: its agent, or the first line of its command. None
// without a phase.
export function stepsOf({ settings, team }, state) {
  const spec = settings.phases?.[state];
  if (!spec) return [];
  const agent = (settings.agents || []).find((one) => one.id === settings.workers?.[state])?.name || 'An agent';
  return steps(spec).map(({ kind, command, who, on }) => ({ kind, name: kind === 'agent' ? agent : kind === 'person' ? nameOf(team, who) : kind === 'wait' ? `Until it is on ${on}` : command.split('\n')[0] }));
}
const nameOf = (team, who) => (team || []).find((one) => one.id === who)?.name || (who === OWNER ? 'The owner' : 'Somebody who left');
const steps = (spec) => spec.steps || [{ kind: 'command', ...spec, back: undefined }];

// The phases of the project, set up by the owner: added, ordered, removed, their steps and where a failure goes back.
const SLUG = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');
const TOGETHER = 5; // as the hub takes it where no number is set (projects.TOGETHER)
const COMMAND = { kind: 'command', command: '', minutes: 30, where: 'ticket', branch: '', to: '', one_at_a_time: false };
const OWNER = '@owner'; // as the hub names the owner (crew.OWNER)
const PERSON = { kind: 'person', who: OWNER, look: false };

// Each change makes a new settings draft; the page saves it with the rest of the project's settings.
export const flowOps = {
  add(s, title, agent) {
    const there = flowOps.named(s, title);
    if (there) return flowOps.resume(s, there, agent);
    const id = SLUG(title.trim());
    const active = s.states.map((x, n) => [x, n]).filter(([x]) => x.column === 'active');
    const at = active.length ? active[active.length - 1][1] + 1 : s.states.length;
    const states = [...s.states];
    states.splice(at, 0, { id, title: title.trim(), column: 'active' });
    const before = active.length ? active[active.length - 1][0].id : id;
    const step = agent ? { kind: 'agent' } : COMMAND;
    return { ...s, states, phases: { ...s.phases, [id]: { steps: [step], back: before } }, workers: { ...s.workers, [id]: agent || s.workers[id] || '' } };
  },
  // The state that has this name already, or would get the same id.
  named: (s, title) => s.states.find((x) => x.id === SLUG(title.trim()) || x.title.toLowerCase() === title.trim().toLowerCase()),
  // A state in progress that is there gets a phase, and keeps its place and its agent. A failure goes back to the state
  // in progress before it, or to itself when it is the first.
  resume(s, { id }, agent) {
    const before = s.states.slice(0, s.states.findIndex((x) => x.id === id)).filter((x) => x.column === 'active' && !x.owner).at(-1);
    const works = s.workers[id] || agent;
    return { ...s, phases: { ...s.phases, [id]: { steps: [works ? { kind: 'agent' } : COMMAND], back: before?.id || id } }, workers: { ...s.workers, [id]: works || '' } };
  },
  // Why this name cannot become a phase, or nothing.
  cannot(s, title) {
    const there = flowOps.named(s, title);
    return !there ? '' : there.column !== 'active' ? `${there.title} is not a state in progress, so it cannot have a phase.` : s.phases?.[there.id] ? `${there.title} has a phase already.` : '';
  },
  remove: (s, state) => ({ ...s, phases: Object.fromEntries(Object.entries(s.phases).filter(([id]) => id !== state)) }),
  move(s, state, by) {
    const phased = s.states.map((x, n) => [x, n]).filter(([x]) => s.phases[x.id]);
    const at = phased.findIndex(([x]) => x.id === state);
    const other = phased[at + by];
    if (!other) return s;
    const states = [...s.states];
    [states[phased[at][1]], states[other[1]]] = [states[other[1]], states[phased[at][1]]];
    return { ...s, states };
  },
  back: (s, state, back) => ({ ...s, phases: { ...s.phases, [state]: { ...s.phases[state], back } } }),
  steps(s, state, next) {
    const spec = { ...s.phases[state], steps: next, back: s.phases[state].back };
    const agent = next.some((step) => step.kind === 'agent');
    return { ...s, phases: { ...s.phases, [state]: spec }, workers: { ...s.workers, [state]: agent ? s.workers[state] || '' : '' } };
  },
  agent: (s, state, id) => ({ ...s, workers: { ...s.workers, [state]: id } }),
};

const names = (text) => text.split(/[\s,]+/).filter(Boolean);

// The project's branches, and the one new tickets start from. One name, or none, is a project with one branch.
function Branches({ s, set }) {
  const [typed, setTyped] = useState((s.branches || []).join(' ') || s.branch);
  const listed = names(typed);
  const put = (text) => {
    setTyped(text);
    const next = names(text);
    set({ ...s, branches: next.length > 1 ? next : [], start: next.length > 1 && next.includes(s.start) ? s.start : '' });
  };
  return html`<section><h2 style="margin-bottom:6px">Branches</h2>
    <p class="dim" style="max-width:70ch;margin-bottom:10px">What sessions are told, such as the memory and <span class="mono">.claude</span>, is always read from the main branch, ${s.branch}: a rule counts once it is there. A finished ticket's branch is removed once all of it is on ${s.branch}.</p>
    <div class="pair"><label class="lab"><span>The project's branches, with spaces between them</span><input class="field mono" aria-label="The project's branches" value=${typed} onInput=${(e) => put(e.target.value)} /></label>
      ${listed.length > 1 && html`<label class="lab"><span>New tickets start from</span><select class="field" aria-label="Where new tickets start" value=${s.start || s.branch} onChange=${(e) => set({ ...s, start: e.target.value })}>${listed.map((name) => html`<option value=${name}>${name}</option>`)}</select></label>`}</div>
    ${listed.length > 1 && !listed.includes(s.branch) && html`<p class="c-trouble">List the main branch, ${s.branch}, among them.</p>`}
  </section>`;
}

// A step that waits until the ticket's work is on a branch: a command of a job moves that branch, not Kairos.
function Wait({ s, step, n, title, set }) {
  const all = [...new Set([s.branch, ...(s.branches || []), step.on])];
  return html`<div class="pair">
    <label class="lab"><span>Waits until the work is on</span><select class="field" aria-label=${`Branch step ${n} of ${title} waits for`} value=${step.on} onChange=${(e) => set({ on: e.target.value })}>${all.map((name) => html`<option value=${name}>${name}</option>`)}</select></label>
    <p class="faint" style="grid-column:1/-1;margin:0">It succeeds once the machines see all of the ticket's work there. A job on the schedule that moves that branch puts it there.</p>
  </div>`;
}

// The phase's steps as the page edits them: a phase from before steps is one command.
export function FlowSetup({ project, s, set, agents }) {
  const [title, setTitle] = useState('');
  const phased = s.states.filter((x) => s.phases?.[x.id]);
  const change = (next) => set(next);
  const cannot = title.trim() && flowOps.cannot(s, title);
  const lands = phased.some((x) => steps(s.phases[x.id]).some((step) => step.to));
  const add = () => {
    if (!title.trim() || cannot) return;
    change(flowOps.add(s, title, agents[0]?.id || ''));
    setTitle('');
  };
  return html`<${Branches} s=${s} set=${set} /><section><h2 style="margin-bottom:6px">Phases</h2>
    <p class="dim" style="max-width:70ch;margin-bottom:10px">When every step of a phase succeeded, the ticket goes to the next state. A failed step sends it back to the state you choose here, with its report, at most twice; the third failure goes to the orchestrator. The no of a person sends it back too, with their words, each time. Steps run from top to bottom.</p>
    ${phased.length === 0 && html`<p class="faint">No phase yet: tickets only move by hand.</p>`}
    <div style="display:grid;gap:12px">${phased.map((x, n) => html`<${Phase} key=${x.id} project=${project} s=${s} state=${x} first=${n === 0} last=${n === phased.length - 1} agents=${agents} change=${change} />`)}</div>
    <div class="row" style="margin-top:10px;flex-wrap:wrap"><input class="field" style="width:220px" aria-label="Name of a new phase" placeholder="Name, such as Review" value=${title} onInput=${(e) => setTitle(e.target.value)} onKeyDown=${(e) => e.key === 'Enter' && add()} />
      <button type="button" class="btn" disabled=${!title.trim() || !!cannot} onClick=${add}><${Icon} name="plus" size=${14} />Add a phase</button>${cannot && html`<span class="c-trouble">${cannot}</span>`}</div>
    ${!lands && phased.length > 0 && html`<p class="faint" style="margin-top:10px">Nothing in this flow lands work.</p>`}
  </section>`;
}

function Phase({ project, s, state, first, last, agents, change }) {
  const spec = s.phases[state.id];
  const list = steps(spec);
  const earlier = s.states.filter((x, n) => x.column === 'active' && !x.owner && n <= s.states.indexOf(state));
  const agent = list.some((step) => step.kind === 'agent');
  const put = (next) => change(flowOps.steps(s, state.id, next));
  return html`<article class="phase-edit" aria-label=${`Phase ${state.title}`}>
    <header class="row" style="gap:6px;flex-wrap:wrap"><h3 style="margin:0" class="grow">${state.title}</h3>
      <button type="button" class="tool" aria-label=${`Earlier: ${state.title}`} title="Earlier" disabled=${first} onClick=${() => change(flowOps.move(s, state.id, -1))}><${Icon} name="chevron-down" size=${14} cls="rot" /></button>
      <button type="button" class="tool" aria-label=${`Later: ${state.title}`} title="Later" disabled=${last} onClick=${() => change(flowOps.move(s, state.id, 1))}><${Icon} name="chevron-down" size=${14} /></button>
      <button type="button" class="btn quiet" onClick=${() => change(flowOps.remove(s, state.id))}>Remove the phase</button></header>
    <ol style="list-style:none;padding:0;margin:8px 0 0;display:grid;gap:8px">${list.map((step, n) => html`<li key=${n} class="step-edit">
      <div class="row" style="gap:6px;flex-wrap:wrap"><span class="faint">${n + 1}.</span><${Icon} name=${KIND[step.kind][0]} size=${13} cls="faint" /><span class="grow">${KIND[step.kind][1]}</span>
        <button type="button" class="tool" aria-label=${`Move step ${n + 1} up`} disabled=${n === 0} onClick=${() => put(swap(list, n, n - 1))}><${Icon} name="chevron-down" size=${14} cls="rot" /></button>
        <button type="button" class="tool" aria-label=${`Move step ${n + 1} down`} disabled=${n === list.length - 1} onClick=${() => put(swap(list, n, n + 1))}><${Icon} name="chevron-down" size=${14} /></button>
        <button type="button" class="tool" aria-label=${`Remove step ${n + 1} of ${state.title}`} disabled=${list.length === 1} onClick=${() => put(list.filter((_, i) => i !== n))}><${Icon} name="x" size=${14} /></button></div>
      ${step.kind === 'agent' ? html`<label class="lab"><span>Agent</span><select class="field" style="width:220px" value=${s.workers[state.id] || ''} onChange=${(e) => change(flowOps.agent(s, state.id, e.target.value))}>${!s.workers[state.id] && html`<option value="">Choose one</option>`}${agents.map((one) => html`<option value=${one.id}>${one.name}</option>`)}</select></label>`
      : step.kind === 'person' ? html`<${Person} step=${step} n=${n + 1} title=${state.title} team=${project.team} pictured=${worksBefore(s, state.id, n)} set=${(fields) => put(list.map((x, i) => (i === n ? { ...x, ...fields } : x)))} />`
      : step.kind === 'wait' ? html`<${Wait} s=${s} step=${step} n=${n + 1} title=${state.title} set=${(fields) => put(list.map((x, i) => (i === n ? { ...x, ...fields } : x)))} />`
      : html`<${Command} key=${n} project=${project} step=${step} state=${state.title} id=${state.id} set=${(fields) => put(list.map((x, i) => (i === n ? { ...x, ...fields } : x)))} />`}
    </li>`)}</ol>
    <div class="row" style="gap:8px;flex-wrap:wrap;margin-top:8px">
      ${list.length < 10 && html`<button type="button" class="btn" onClick=${() => put([...list, { kind: 'agent' }])}><${Icon} name="bot" size=${14} />Agent step</button>`}
      ${list.length < 10 && html`<button type="button" class="btn" onClick=${() => put([...list, COMMAND])}><${Icon} name="terminal" size=${14} />Command step</button>`}
      ${list.length < 10 && html`<button type="button" class="btn" onClick=${() => put([...list, PERSON])}><${Icon} name="user" size=${14} />Person step</button>`}
      ${list.length < 10 && (s.branches || []).length > 0 && html`<button type="button" class="btn" onClick=${() => put([...list, { kind: 'wait', on: s.branch }])}><${Icon} name="clock" size=${14} />Wait step</button>`}
      ${agent && !s.workers[state.id] && html`<span class="c-trouble">The agent step needs an agent</span>`}
    </div>
    <label class="lab" style="margin-top:10px"><span>${list.some((step) => step.kind === 'person') ? 'When a step fails, or a person says no, the ticket goes back to' : 'When a step fails, the ticket goes back to'}</span><select class="field" style="width:220px" value=${spec.back} onChange=${(e) => change(flowOps.back(s, state.id, e.target.value))}>${earlier.map((x) => html`<option value=${x.id}>${x.title}</option>`)}</select></label>
  </article>`;
}

const swap = (list, a, b) => list.map((x, i) => (i === a ? list[b] : i === b ? list[a] : x));

// Whether an agent works before this step, in its phase or an earlier one: that one hands in the pictures of a look.
const worksBefore = (s, state, n) => s.states.slice(0, s.states.findIndex((x) => x.id === state) + 1).some((x) => s.phases[x.id] && steps(s.phases[x.id]).some((step, i) => step.kind === 'agent' && (x.id !== state || i < n)));

// A step that is a person: who is asked, and whether it is about how the work looks.
function Person({ step, n, title, team, pictured, set }) {
  const people = (team || []).filter((one) => one.kind === 'person');
  const all = people.some((one) => one.id === step.who) ? people : [...people, { id: step.who, name: nameOf(team, step.who) }];
  return html`<div class="pair">
    <label class="lab"><span>Who is asked</span><select class="field" aria-label=${`Who step ${n} of ${title} asks`} value=${step.who} onChange=${(e) => set({ who: e.target.value })}>${all.map((one) => html`<option value=${one.id}>${one.name}</option>`)}</select></label>
    <label class="row" style="gap:6px"><input type="checkbox" aria-label=${`Step ${n} of ${title} is about how it looks`} checked=${step.look} onChange=${(e) => set({ look: e.target.checked })} /><span>It is about how it looks</span></label>
    <p class="faint" style="grid-column:1/-1;margin:0">${step.look ? 'The question shows the pictures that the agent before this step hands in. Without one nobody is asked, and the ticket goes back for them.' : 'The ticket waits for a yes to the commit it is at. A new commit is asked again.'}${step.who === OWNER ? '' : ' You can answer too.'}</p>
    ${step.look && !pictured && html`<p class="c-trouble" style="grid-column:1/-1;margin:0">Put an agent before this step: it hands in the pictures.</p>`}
  </div>`;
}

// A command step: its command, its time limit, where it runs, the branch it moves, and a try that runs it once.
function Command({ project, step, state, id, set }) {
  const { data: counts } = useData(`projects/${project.id}/commands/waited`, project.id, ['jobs']);
  const count = (counts || []).find((one) => one.state === id && one.command === step.command);
  const { data: runs, again } = useData(`projects/${project.id}/commands`, project.id, ['jobs']);
  const [trying, setTrying] = useState(false);
  const last = (runs || []).find((run) => run.command === step.command.trim() && run.finished);
  const tryIt = async () => { setTrying(true); await act('POST', `projects/${project.id}/commands`, { command: step.command, minutes: step.minutes }); setTrying(false); again(); };
  return html`<div class="pair">
    <label class="lab"><span>The command</span><input class="field mono" aria-label=${`Command of ${state}`} placeholder="make check" value=${step.command} onInput=${(e) => set({ command: e.target.value })} /></label>
    <label class="lab"><span>At most this many minutes</span><input class="field" type="number" min="1" max="720" aria-label=${`Minutes of ${state}`} value=${step.minutes} onInput=${(e) => set({ minutes: Number(e.target.value) })} /></label>
    <label class="lab"><span>Runs in</span><select class="field" aria-label=${`Where the command of ${state} runs`} value=${step.where} onChange=${(e) => set({ where: e.target.value, branch: '', together: e.target.value === 'fresh' ? TOGETHER : undefined })}><option value="ticket">The ticket's branch</option><option value="fresh">A fresh copy of a branch</option></select></label>
    ${step.where === 'fresh' && html`<label class="lab"><span>That branch</span><input class="field mono" aria-label=${`Branch of ${state}`} value=${step.branch} onInput=${(e) => set({ branch: e.target.value.trim() })} /></label>`}
    ${step.where === 'fresh' && html`<label class="lab"><span>Tickets together in one run, at most</span><input class="field" type="number" min="1" max="20" aria-label=${`Tickets together in ${state}`} value=${step.together ?? TOGETHER} onInput=${(e) => set({ together: Number(e.target.value) })} />
      <span class="faint">${count ? `Last 30 days: at most ${count.waited} waited at once, and ${count.failed} of ${count.runs} runs failed.` : 'It never waits for more. When a run of several fails, each runs alone.'}</span></label>`}
    <label class="lab"><span>Branch it may move, after it succeeds. Empty: none</span><input class="field mono" aria-label=${`Branch that the command of ${state} moves`} value=${step.to} onInput=${(e) => set({ to: e.target.value.trim() })} /></label>
    <label class="row" style="gap:6px"><input type="checkbox" aria-label=${`One at a time for ${state}`} checked=${step.one_at_a_time} onChange=${(e) => set({ one_at_a_time: e.target.checked })} /><span>Only one runs at a time</span></label>
    <div class="row" style="gap:8px;flex-wrap:wrap;grid-column:1/-1">
      ${!step.to && html`<button type="button" class="btn quiet" disabled=${trying || !step.command.trim()} onClick=${tryIt}><${Icon} name="play" size=${13} />Try it</button>`}
      ${last && html`<span class="row ${OUTCOME[last.result?.outcome]?.[2] || 'faint'}" style="gap:6px;"><${Icon} name=${OUTCOME[last.result?.outcome]?.[1] || 'circle-dot'} size=${12} />${OUTCOME[last.result?.outcome]?.[0] || 'Done'}, ${last.result?.sentence || ''} <span class="faint">${ago(last.finished)}</span></span>`}
    </div>
  </div>`;
}
