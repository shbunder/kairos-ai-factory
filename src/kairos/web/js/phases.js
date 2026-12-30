// The flow of a project in its settings, as a list from top to bottom: each state with its steps under it, then the
// limits. Only the row that is open has fields. Each change makes a new draft of the settings; the page saves it with
// the rest (settings.js).
import { html, useState, act, ago, Switch, useData } from './lib.js';
import { OUTCOME, OWNER, nameOf, steps } from './flow.js';
import { hasTickets } from './agents.js';
import { Row, Part, Adder, focusOn } from './rows.js';
import { TITLES } from './unsaved.js';

const SLUG = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');
const TOGETHER = 5; // as the hub takes it where no number is set (projects.TOGETHER)
const MOST_STEPS = 10; // as in projects.py
const STEP = {
  agent: { kind: 'agent' },
  command: { kind: 'command', command: '', minutes: 30, where: 'ticket', branch: '', to: '', one_at_a_time: false },
  person: { kind: 'person', who: OWNER, look: false },
};
const swap = (list, a, b) => list.map((x, i) => (i === a ? list[b] : i === b ? list[a] : x));
const without = (one, id) => Object.fromEntries(Object.entries(one || {}).filter(([name]) => name !== id));

export const flowOps = {
  // A new state in progress, after the last one, with one step.
  add(s, title, agent) {
    const id = SLUG(title);
    const at = s.states.findLastIndex((x) => x.column === 'active') + 1 || s.states.length;
    const states = [...s.states];
    states.splice(at, 0, { id, title, column: 'active' });
    return flowOps.steps({ ...s, states, workers: { ...s.workers, [id]: agent } }, id, [agent ? STEP.agent : STEP.command]);
  },
  // Why no state can have this name, or nothing.
  cannot(s, title) {
    const there = s.states.find((x) => x.id === SLUG(title) || x.title.toLowerCase() === title.toLowerCase());
    return there ? `${there.title} is there already.` : SLUG(title) ? '' : 'Its name needs a letter.';
  },
  // The steps of a state. With none left, its tickets are moved by hand. The first ones also say where a failure goes: to
  // the state in progress before it, or to itself when it is the first.
  steps(s, id, next) {
    if (!next.length) return { ...s, phases: without(s.phases, id) };
    const before = s.states.slice(0, s.states.findIndex((x) => x.id === id)).filter((x) => x.column === 'active' && !x.owner).at(-1);
    const was = s.phases?.[id];
    const agent = next.some((step) => step.kind === 'agent') ? s.workers[id] || '' : '';
    const workers = (s.workers[id] || '') === agent ? s.workers : { ...s.workers, [id]: agent };
    return { ...s, workers, phases: { ...s.phases, [id]: { ...(was?.steps ? was : {}), steps: next, back: was ? was.back : before?.id || id } } };
  },
  // Changes places with the state in progress before or after it.
  move(s, id, by) {
    const active = s.states.map((x, n) => [x, n]).filter(([x]) => x.column === 'active');
    const at = active.findIndex(([x]) => x.id === id);
    return active[at + by] ? { ...s, states: swap(s.states, active[at][1], active[at + by][1]) } : s;
  },
  // A failure that went back to it goes to where a new state would send it.
  remove(s, id) {
    const states = s.states.filter((x) => x.id !== id);
    const first = states.find((x) => x.column === 'active' && !x.owner);
    const phases = Object.fromEntries(Object.entries(without(s.phases, id)).map(([one, spec]) => {
      const before = states.slice(0, states.findIndex((x) => x.id === one)).filter((x) => x.column === 'active' && !x.owner).at(-1);
      return [one, spec.back === id ? { ...spec, back: (before || first).id } : spec];
    }));
    return { ...s, states, phases, workers: without(s.workers, id), at_most: without(s.at_most, id) };
  },
  back: (s, id, back) => ({ ...s, phases: { ...s.phases, [id]: { ...s.phases[id], back } } }),
  agent: (s, id, agent) => ({ ...s, workers: { ...s.workers, [id]: agent } }),
  most: (s, id, n) => ({ ...s, at_most: n ? { ...s.at_most, [id]: Number(n) } : without(s.at_most, id) }),
};

// Whether an agent works before this step, in its state or an earlier one: that one hands in the pictures of a look.
const worksBefore = (s, state, n) => s.states.slice(0, s.states.findIndex((x) => x.id === state) + 1).some((x) => s.phases?.[x.id] && steps(s.phases[x.id]).some((step, i) => step.kind === 'agent' && (x.id !== state || i < n)));

export function Flow({ project, s, set, one }) {
  const agents = s.agents.filter(hasTickets);
  const phased = s.states.filter((x) => s.phases?.[x.id]);
  const all = phased.flatMap((x) => steps(s.phases[x.id]));
  const backs = [...new Set(phased.map((x) => s.phases[x.id].back))];
  const same = backs.length === 1 && s.states.find((x) => x.id === backs[0])?.title; // said once, above them all
  const [open, press, show] = one;
  const shared = { project, s, set, agents, one, same };
  const column = (name) => s.states.filter((x) => x.column === name);
  return html`<p class="dim set-text">${phased.length ? `A ticket goes through these from top to bottom. When a step fails, it goes back to ${same || 'the state that is named there'}, twice at most; then the orchestrator looks at it.${all.some((step) => step.kind === 'person') ? ' The no of a person sends it back too, with their words, each time.' : ''}` : 'No state has steps yet, so tickets only move by hand.'}</p>
    <${Row} title=${TITLES.coordinator} now=${s.coordinator ? 'On' : 'Off'} open=${open === '@hands'} press=${press('@hands')}>
      <div class="row"><span class="grow">A free place goes to the ticket nearest to done, a review before a new build, then by priority. The orchestrator hears of new tickets, failures and what people did. Every limit holds.</span><${Switch} label=${TITLES.coordinator} on=${s.coordinator} set=${(coordinator) => set({ ...s, coordinator })} /></div><//>
    <${Branches} s=${s} set=${set} one=${one} />
    <${Part} title="Before the work">${column('backlog').map((x) => html`<${State} key=${x.id} x=${x} ...${shared} />`)}<//>
    ${column('active').map((x) => html`<section class="set-of" key=${x.id} aria-label=${`State ${x.title}`}><${State} x=${x} ...${shared} />
      ${s.phases?.[x.id] && steps(s.phases[x.id]).map((step, n, list) => html`<${Step} key=${n} x=${x} step=${step} n=${n} list=${list} ...${shared} />`)}</section>`)}
    <${Adder} word="Add a state" label="Name of a new state" hint="Name, such as Review" cannot=${(title) => flowOps.cannot(s, title)} add=${(title) => { set(flowOps.add(s, title, agents[0]?.id || '')); show(`state ${SLUG(title)}`); }} />
    ${phased.length > 0 && !all.some((step) => step.to) && html`<p class="dim set-text">Nothing in this flow lands work.</p>`}
    <${Part} title="At the end">${column('closed').map((x) => html`<${State} key=${x.id} x=${x} ...${shared} />`)}<//>
    <${Limits} project=${project} s=${s} set=${set} one=${one} />`;
}

// The row of a state: how many tickets it takes, who works there or where a failure goes, and its place in the flow.
function State({ x, s, set, agents, one: [open, press, show], same }) {
  const spec = s.phases?.[x.id];
  const list = spec ? steps(spec) : [];
  const [id, active] = [`state ${x.id}`, x.column === 'active'];
  const name = (state) => s.states.find((one) => one.id === state)?.title || state;
  const worker = s.workers[x.id] && (agents.find((one) => one.id === s.workers[x.id])?.name || s.workers[x.id]);
  const now = [!spec && (worker ? `${worker} takes its tickets` : active && 'moved by hand'), s.at_most[x.id] && `at most ${s.at_most[x.id]} ticket${s.at_most[x.id] === 1 ? '' : 's'}`, spec && !same && `a failure goes back to ${name(spec.back)}`].filter(Boolean).join(', ');
  const inFlow = s.states.filter((one) => one.column === 'active');
  const at = inFlow.indexOf(x);
  const earlier = inFlow.filter((one, n) => !one.owner && n <= at);
  const [up, down] = [`Earlier: ${x.title}`, `Later: ${x.title}`];
  const move = (by) => { set(flowOps.move(s, x.id, by)); focusOn(...(by < 0 ? [up, down] : [down, up])); };
  const add = (kind) => { set(flowOps.steps(s, x.id, [...list, kind === 'wait' ? { kind, on: s.branch } : STEP[kind]])); show(`${x.id}/${list.length}`); };
  const kinds = [['agent', 'An agent'], ['command', 'A command'], ['person', 'A person'], ...(s.branches?.length ? [['wait', 'A wait']] : [])];
  return html`<${Row} cls=${active ? 'state' : ''} title=${x.title} now=${now} hint=${active && 'Change'} open=${open === id} press=${press(id)}>
    <div class="pair">
      <label class="lab"><span>At most this many tickets at once</span><input class="field" type="number" min="0" aria-label=${`At most in ${x.title}`} placeholder="Any" value=${s.at_most[x.id] ?? ''} onInput=${(e) => set(flowOps.most(s, x.id, e.target.value))} /></label>
      ${!spec && html`<label class="lab"><span>Who works on it</span><select class="field" aria-label=${`Who works on ${x.title}`} value=${s.workers[x.id] || ''} onChange=${(e) => set(flowOps.agent(s, x.id, e.target.value))}><option value="">Nobody</option>${agents.map((who) => html`<option value=${who.id}>${who.name}</option>`)}${s.workers[x.id] && !agents.some((who) => who.id === s.workers[x.id]) && html`<option value=${s.workers[x.id]}>${s.workers[x.id]}</option>`}</select></label>`}
      ${spec && html`<label class="lab"><span>${list.some((step) => step.kind === 'person') ? 'When a step fails, or a person says no, the ticket goes back to' : 'When a step fails, the ticket goes back to'}</span><select class="field" aria-label=${`Where a failure in ${x.title} goes`} value=${spec.back} onChange=${(e) => set(flowOps.back(s, x.id, e.target.value))}>${earlier.map((one) => html`<option value=${one.id}>${one.title}</option>`)}</select></label>`}
    </div>
    ${active && html`${!x.owner && list.length < MOST_STEPS && html`<div class="set-does"><span class="dim">Add a step:</span>${kinds.map(([kind, word]) => html`<button type="button" class="btn" onClick=${() => add(kind)}>${word}</button>`)}</div>`}
    <div class="set-does"><button type="button" class="btn quiet" aria-label=${up} disabled=${at === 0} onClick=${() => move(-1)}>Earlier</button><button type="button" class="btn quiet" aria-label=${down} disabled=${at === inFlow.length - 1} onClick=${() => move(1)}>Later</button>
      ${spec && html`<button type="button" class="btn quiet" onClick=${() => set(flowOps.steps(s, x.id, []))}>Remove its steps</button>`}
      ${!x.owner && inFlow.length > 1 && html`<button type="button" class="btn quiet stop" onClick=${() => { set(flowOps.remove(s, x.id)); show(''); }}>Remove the state</button>`}</div>`}<//>`;
}

// What a step is, and what holds for it, in a few words each.
const DOES = { builder: 'writes it', reviewer: 'judges it' };
function words(step, s, state, team, agents, n) {
  if (step.kind === 'agent') {
    const id = s.workers[state];
    return id ? [agents.find((one) => one.id === id)?.name || id, DOES[id] || 'works on it'] : ['An agent', html`<span class="c-trouble">Choose which agent</span>`];
  }
  if (step.kind === 'wait') return [`Until it is on ${step.on}`, 'runs nothing, and goes on once the machines see the work there'];
  if (step.kind === 'person') return [nameOf(team, step.who), step.look && !worksBefore(s, state, n) ? html`<span class="c-trouble">Put an agent before it</span>` : step.look ? 'is asked how it looks' : 'is asked for a yes'];
  return [step.command.split('\n')[0] || 'A command', step.command.trim() ? [step.one_at_a_time && 'one at a time', `at most ${step.minutes} min`, step.where === 'fresh' && step.branch && `in a fresh copy of ${step.branch}`, step.to && `moves ${step.to}`].filter(Boolean).join(', ') : html`<span class="c-trouble">Say which command</span>`];
}

function Step({ project, x, step, n, list, s, set, agents, one: [open, press, show] }) {
  const id = `${x.id}/${n}`;
  const [title, now] = words(step, s, x.id, project.team, agents, n);
  const put = (next) => set(flowOps.steps(s, x.id, next));
  const change = (fields) => put(list.map((one, i) => (i === n ? { ...one, ...fields } : one)));
  const up = (k) => `Move step ${k + 1} of ${x.title} up`, down = (k) => `Move step ${k + 1} of ${x.title} down`;
  const move = (to) => { put(swap(list, n, to)); show(`${x.id}/${to}`); focusOn(...(to < n ? [up(to), down(to)] : [down(to), up(to)])); };
  return html`<${Row} title=${title} now=${now} open=${open === id} press=${press(id)}>
    ${step.kind === 'agent' ? html`<label class="lab"><span>Which agent</span><select class="field some" aria-label=${`Agent of ${x.title}`} value=${s.workers[x.id] || ''} onChange=${(e) => set(flowOps.agent(s, x.id, e.target.value))}>${!s.workers[x.id] && html`<option value="">Choose one</option>`}${agents.map((who) => html`<option value=${who.id}>${who.name}</option>`)}</select></label>`
    : step.kind === 'person' ? html`<${Person} step=${step} n=${n + 1} title=${x.title} team=${project.team} pictured=${worksBefore(s, x.id, n)} set=${change} />`
    : step.kind === 'wait' ? html`<${Wait} s=${s} step=${step} n=${n + 1} title=${x.title} set=${change} />`
    : html`<${Command} project=${project} step=${step} state=${x.title} id=${x.id} set=${change} />`}
    <div class="set-does">
      ${list.length > 1 && html`<button type="button" class="btn quiet" aria-label=${up(n)} disabled=${n === 0} onClick=${() => move(n - 1)}>Move up</button><button type="button" class="btn quiet" aria-label=${down(n)} disabled=${n === list.length - 1} onClick=${() => move(n + 1)}>Move down</button>`}
      <button type="button" class="btn quiet stop" aria-label=${`Remove step ${n + 1} of ${x.title}`} onClick=${() => { put(list.filter((_, i) => i !== n)); show(''); }}>Remove the step</button></div><//>`;
}

// A step that waits until the ticket's work is on a branch: a job on the schedule moves that branch, not Kairos.
function Wait({ s, step, n, title, set }) {
  const all = [...new Set([s.branch, ...(s.branches || []), step.on])];
  return html`<label class="lab"><span>Waits until the work is on</span><select class="field some" aria-label=${`Branch step ${n} of ${title} waits for`} value=${step.on} onChange=${(e) => set({ on: e.target.value })}>${all.map((name) => html`<option value=${name}>${name}</option>`)}</select></label>
    <p class="dim">It goes on once the machines see all of the ticket's work there. A job on the schedule that moves that branch puts it there.</p>`;
}

const names = (text) => text.split(/[\s,]+/).filter(Boolean);

// The project's branches, and the one new tickets start from (KAI-320). One name, or none, is a project with one branch.
function Branches({ s, set, one: [open, press] }) {
  const [typed, setTyped] = useState((s.branches || []).join(' ') || s.branch);
  const listed = names(typed);
  const put = (text) => {
    setTyped(text);
    const next = names(text);
    set({ ...s, branches: next.length > 1 ? next : [], start: next.length > 1 && next.includes(s.start) ? s.start : '' });
  };
  const now = s.branches?.length ? `${s.branches.join(', ')}; new tickets start from ${s.start || s.branch}` : `Only ${s.branch}`;
  return html`<${Row} title="Branches" now=${now} open=${open === '@branches'} press=${press('@branches')}>
    <label class="lab"><span>The project's branches, with spaces between them</span><input class="field mono" aria-label="The project's branches" value=${typed} onInput=${(e) => put(e.target.value)} /></label>
    ${listed.length > 1 && html`<label class="lab"><span>New tickets start from</span><select class="field some" aria-label="Where new tickets start" value=${s.start || s.branch} onChange=${(e) => set({ ...s, start: e.target.value })}>${listed.map((name) => html`<option value=${name}>${name}</option>`)}</select></label>`}
    ${listed.length > 1 && !listed.includes(s.branch) && html`<p class="c-trouble">List the main branch, ${s.branch}, among them.</p>`}
    <p class="dim">What sessions are told, such as the memory and .claude, is always read from the main branch, ${s.branch}: a rule counts once it is there. A finished ticket's branch is removed once all of it is on ${s.branch}.</p><//>`;
}

// A step that is a person: who is asked, and whether it is about how the work looks.
function Person({ step, n, title, team, pictured, set }) {
  const people = (team || []).filter((one) => one.kind === 'person');
  const all = people.some((one) => one.id === step.who) ? people : [...people, { id: step.who, name: nameOf(team, step.who) }];
  return html`<label class="lab"><span>Who is asked</span><select class="field some" aria-label=${`Who step ${n} of ${title} asks`} value=${step.who} onChange=${(e) => set({ who: e.target.value })}>${all.map((one) => html`<option value=${one.id}>${one.name}</option>`)}</select></label>
    <label class="row tick"><input type="checkbox" aria-label=${`Step ${n} of ${title} is about how it looks`} checked=${step.look} onChange=${(e) => set({ look: e.target.checked })} /><span>It is about how it looks</span></label>
    <p class="dim">${step.look ? 'The question shows the pictures that the agent before this step hands in. Without one nobody is asked, and the ticket goes back for them.' : 'The ticket waits for a yes to the commit it is at. A new commit is asked again.'}${step.who === OWNER ? '' : ' You can answer too.'}</p>
    ${step.look && !pictured && html`<p class="c-trouble">Put an agent before this step: it hands in the pictures.</p>`}`;
}

// A command step: its command, its time limit, where it runs, the branch it moves, and a try that runs it once.
function Command({ project, step, state, id, set }) {
  const { data: counts } = useData(`projects/${project.id}/commands/waited`, project.id, ['jobs']);
  const count = (counts || []).find((one) => one.state === id && one.command === step.command);
  const { data: runs, again } = useData(`projects/${project.id}/commands`, project.id, ['jobs']);
  const [trying, setTrying] = useState(false);
  const last = (runs || []).find((run) => run.command === step.command.trim() && run.finished);
  const [word, , colour] = OUTCOME[last?.result?.outcome] || ['Done', '', 'dim'];
  const tryIt = async () => { setTrying(true); await act('POST', `projects/${project.id}/commands`, { command: step.command, minutes: step.minutes }); setTrying(false); again(); };
  return html`<div class="pair">
    <label class="lab"><span>Command</span><input class="field mono" aria-label=${`Command of ${state}`} placeholder="make check" value=${step.command} onInput=${(e) => set({ command: e.target.value })} /></label>
    <label class="lab"><span>At most this many minutes</span><input class="field" type="number" min="1" max="720" aria-label=${`Minutes of ${state}`} value=${step.minutes} onInput=${(e) => set({ minutes: Number(e.target.value) })} /></label>
    <label class="lab"><span>Runs in</span><select class="field" aria-label=${`Where the command of ${state} runs`} value=${step.where} onChange=${(e) => set({ where: e.target.value, branch: '', together: e.target.value === 'fresh' ? TOGETHER : undefined })}><option value="ticket">The ticket's branch</option><option value="fresh">A fresh copy of a branch</option></select></label>
    ${step.where === 'fresh' && html`<label class="lab"><span>That branch</span><input class="field mono" aria-label=${`Branch of ${state}`} value=${step.branch} onInput=${(e) => set({ branch: e.target.value.trim() })} /></label>
    <label class="lab"><span>Tickets together in one run, at most</span><input class="field" type="number" min="1" max="20" aria-label=${`Tickets together in ${state}`} value=${step.together ?? TOGETHER} onInput=${(e) => set({ together: Number(e.target.value) })} /></label>`}
    <label class="lab"><span>Branch it may move after it succeeds</span><input class="field mono" placeholder="None" aria-label=${`Branch that the command of ${state} moves`} value=${step.to} onInput=${(e) => set({ to: e.target.value.trim() })} /></label></div>
    ${step.where === 'fresh' && html`<p class="dim">${count ? `Last 30 days: at most ${count.waited} waited at once, and ${count.failed} of ${count.runs} runs failed.` : 'It never waits for more tickets. When a run of several fails, each runs alone.'}</p>`}
    <label class="row tick"><input type="checkbox" aria-label=${`One at a time for ${state}`} checked=${step.one_at_a_time} onChange=${(e) => set({ one_at_a_time: e.target.checked })} /><span>Only one runs at a time</span></label>
    ${(!step.to || last) && html`<div class="set-does">${!step.to && html`<button type="button" class="btn" disabled=${trying || !step.command.trim()} onClick=${tryIt}>Try it</button>`}
      ${last && html`<span><span class=${colour}>${word}</span><span class="dim">, ${last.result?.sentence || ''} ${ago(last.finished)}</span></span>`}</div>`}`;
}

// The numbers that hold for the whole project. They stay as they are typed until Save, also empty; the hub says what
// they must be.
function Limits({ project, s, set, one: [open, press] }) {
  const limit = (name, now, words, more = {}) => html`<${Row} title=${TITLES[name]} now=${now} says=${name === 'reserve' && project.reserve_gap && html`<span class="c-bronze">${project.reserve_gap}</span>`} open=${open === `@${name}`} press=${press(`@${name}`)}>
      <input class="field few" type="number" min="1" aria-label=${TITLES[name]} value=${s[name]} onInput=${(e) => set({ ...s, [name]: e.target.value })} ...${more} />
      ${words.map((text) => html`<p class="dim">${text}</p>`)}<//>`;
  return html`<${Part} title="Limits">
    ${limit('builder_starts_per_ticket', `At most ${s.builder_starts_per_ticket}`, ['A builder woken up by a message counts too; a review or a landing does not.', 'A ticket at its most asks you on the board: Go on gives it as many builder starts again, on that ticket alone; Stop leaves it where it stands, with its work, until you or the orchestrator take it up.'])}
    ${limit('sessions_per_day', `At most ${s.sessions_per_day}`, ['The sessions of the orchestrator count too.'])}
    ${limit('reserve', Number(s.reserve) ? `${s.reserve}%` : 'Off', [
      'In percent of the plan. Nothing starts by itself or by the orchestrator while less is left. 0 is off. It shrinks to nothing when the window starts again.',
      'It holds on the weekly window (all models), the one Claude Code is seen to report. The five-hour window holds only once Claude Code reports it; a window it does not report holds nothing.',
    ], { min: 0, max: 100 })}<//>`;
}
