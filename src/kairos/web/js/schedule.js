// The Horae, sessions on a schedule: the list of one project, in its settings. Each change is saved at once.
import { html, useState, Icon, Dialog, Problem, Switch, useData, act, moment, mayRule, STATE_WORDS } from './lib.js';

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const HERE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const FRESH = { name: '', role: 'sweeper', look: '', every: 'week', day: 0, at: '06:00', zone: HERE, minutes: 60, cost: 0, findings: 1, days: 7, commands: '', branch: '', starts: 'time', moves: '' };

const when = (l) => `${l.every === 'day' ? 'Every day' : l.every === 'week' ? `Every ${DAYS[l.day]}` : `Day ${l.day} of every month`} at ${l.at}${l.zone === HERE ? '' : ` (${l.zone})`}`;
const aWeek = (n) => (n < 1 ? 'less than one session a week' : `about ${Math.round(n)} session${Math.round(n) === 1 ? '' : 's'} a week`);
// What became of the last one. One that is still being stopped is at work.
export const cameOf = (last) => (last.reached && ['ended', 'failed'].includes(last.state) ? `Stopped at its limit of ${last.reached}` : STATE_WORDS[last.state]);
// What a command run came to, in one word.
const outcomeWords = (run) => (run.pending ? 'Judging its push' : run.outcome === 'success' ? 'Passed' : run.outcome === 'could not run' ? 'Could not run' : 'Failed');
// What a line of commands runs, in plain words: `make prove, then make promote → main`.
const runs = (l) => `${l.commands.split('\n').filter((x) => x.trim()).join(', then ')}${l.moves ? ` → ${l.moves}` : ''}`;
// When a line of commands starts: at its time, or when its branch has something new that passed.
const whenCommands = (l) => (l.starts === 'new' ? `When ${l.branch || 'the project branch'} has something new that passed` : null);
// How late, in words, from seconds: 45 min, 2 h 5 min, 3 d 4 h.
const lateWords = (s) => (s >= 86400 ? `${Math.floor(s / 86400)} d ${Math.round((s % 86400) / 3600)} h` : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);

// What its last sessions brought. A line of commands, and one that never ran, has none.
const foundWords = (f) => (f.added ? `${f.added} finding${f.added === 1 ? '' : 's'}: ${f.taken} taken up, ${f.dropped} dropped${f.added > f.taken + f.dropped ? `, ${f.added - f.taken - f.dropped} waiting` : ''}` : 'no findings');
const lastRuns = (f) => `In its last ${f.runs === 1 ? 'run' : `${f.runs} runs`} ${foundWords(f)}`;

// How often, on which day and at what time: the same for a job, a role and a line of commands.
function When({ l, set, put }) {
  const often = (e) => set({ ...l, every: e.target.value, day: e.target.value === 'month' ? 1 : 0 });
  return html`<div class="pair"><label class="lab"><span>How often</span><select class="field" value=${l.every} onChange=${often}><option value="day">Every day</option><option value="week">Every week</option><option value="month">Every month</option></select></label>
      ${l.every === 'week' && html`<label class="lab"><span>On</span><select class="field" value=${l.day} onChange=${put('day', Number)}>${DAYS.map((name, i) => html`<option value=${i}>${name}</option>`)}</select></label>`}
      ${l.every === 'month' && html`<label class="lab"><span>On day, 1 to 28</span><input class="field" type="number" min="1" max="28" value=${l.day} onInput=${put('day', Number)} /></label>`}
      <label class="lab"><span>At, by the clock in ${l.zone}</span><input class="field" type="time" value=${l.at} onInput=${put('at')} /></label></div>`;
}

// The most one session of a role or a job may use and add.
const Most = ({ l, put }) => html`<div class="pair"><label class="lab"><span>At most this many minutes</span><input class="field" type="number" min="1" max="1440" value=${l.minutes} onInput=${put('minutes', Number)} /></label>
      <label class="lab"><span>At most this many dollars, 0 for no limit</span><input class="field" type="number" min="0" step="0.01" value=${l.cost} onInput=${put('cost', Number)} /></label></div>
    <div class="pair"><label class="lab"><span>At most this many findings each time, 1 to 5</span><input class="field" type="number" min="1" max="5" value=${l.findings} onInput=${put('findings', Number)} /></label>
      <label class="lab"><span>Days a finding may wait to be taken up, 0 for ever</span><input class="field" type="number" min="0" max="90" value=${l.days} onInput=${put('days', Number)} /></label></div>
    <p class="dim">Rely on the minutes: Kairos counts them itself. The dollars are what Claude Code reckons the same work would cost at API prices. On a Claude plan nobody pays them, and they do not say how much of the plan is used. Claude Code looks at them only between its steps, so a session can end somewhat above.</p>`;

// A job of the catalogue: when it runs, the most it may use, and what only holds here. Its text comes with Kairos
// and stays the newest one, unless it is changed here.
function Job({ line, job, close, save }) {
  const [l, set] = useState(line);
  const put = (name, kind = (x) => x) => (e) => set({ ...l, [name]: kind(e.target.value) });
  const own = !!l.look.trim() && l.look.trim() !== job?.look;
  return html`<${Dialog} title=${line.id ? line.name : `Turn on: ${line.name}`} close=${close} onSubmit=${() => save(l)}>
    ${job && html`<p class="dim">${job.sentence}.</p>`}
    <${When} l=${l} set=${set} put=${put} />
    <${Most} l=${l} put=${put} />
    <label class="lab"><span>What only holds for this project. Its session reads this beside the text of the job</span><textarea class="field" rows="3" maxlength="4000" placeholder="Leave the folder examples alone" value=${l.own_words} onInput=${put('own_words')}></textarea></label>
    <details open=${line.by_hand}><summary>The text of the job</summary><textarea class="field" rows="9" maxlength="4000" aria-label="The text of the job" value=${l.look} onInput=${put('look')}></textarea>
      <p class="dim">${own ? 'Changed by hand, so it stays as it is here when a later Kairos brings a better one. ' : 'It comes with Kairos, and a later version may bring a better one. Changed here, it stays as you leave it.'}${own && job && html`<button type="button" class="btn quiet" onClick=${() => set({ ...l, look: job.look })}>Take the text of Kairos again</button>`}</p></details>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act">${line.id ? 'Save' : 'Turn it on'}</button></div><//>`;
}

// Every job that comes with Kairos, by group. A switch turns it on or off; what a machine lacks is said beside it.
function Catalogue({ jobs, lines, turnOn, turnOff }) {
  const groups = [...new Set(jobs.map((j) => j.group))];
  return html`<section class="jobs"><h2 style="font-size:13px;margin-bottom:6px">Jobs you can turn on</h2>
    <p class="dim" style="max-width:80ch">Each one looks for one thing on the newest main, at its own hour. It changes no code: what it finds becomes a ticket, and goes the way of all other work. It comes on the list above.</p>
    ${groups.map((g) => html`<div key=${g}><h3>${g}</h3>${jobs.filter((j) => j.group === g).map((j) => { const on = lines.find((l) => l.job === j.id); return html`<div class="job" key=${j.id}><div><b>${j.name}</b><br /><span class="dim">${j.sentence}</span>${!on && j.why && html`<br /><span class="faint">Cannot be turned on. ${j.why}</span>`}</div><${Switch} label=${j.name} on=${!!on} disabled=${!on && !!j.why} set=${() => (on ? turnOff(on) : turnOn(j))} /></div>`; })}</div>`)}</section>`;
}

function Line({ line, agents, roles, close, save, owner }) {
  const [l, set] = useState(line);
  const [mode, setMode] = useState(line.commands ? 'commands' : 'role');
  const put = (name, kind = (x) => x) => (e) => set({ ...l, [name]: kind(e.target.value) });
  const commanded = mode === 'commands';
  return html`<${Dialog} title=${line.id ? line.name : 'A session on a schedule'} close=${close} onSubmit=${() => save(l, mode)}>
    <label class="lab"><span>Its name, such as Docs check</span><input class="field" value=${l.name} onInput=${put('name')} /></label>
    <label class="lab"><span>What it does</span><select class="field" value=${mode} onChange=${(e) => setMode(e.target.value)}><option value="role">A Claude session that follows a role</option><option value="commands">Commands on a machine, with no Claude session</option></select></label>
    ${commanded ? html`<label class="lab"><span>Its commands, one a line, run in order on one commit, stopping at the first that fails. Its project's setup runs first.</span><textarea class="field mono" rows="3" placeholder="make prove" value=${l.commands} onInput=${put('commands')}></textarea></label>
      <div class="pair"><label class="lab"><span>In this branch, empty for the project's</span><input class="field mono" placeholder="next" value=${l.branch} onInput=${put('branch', (x) => x.trim())} /></label>
      <label class="lab"><span>When it starts</span><select class="field" value=${l.starts} onChange=${put('starts')}><option value="time">At its time, below</option><option value="new">When its branch has something new that passed</option></select></label></div>
      ${owner && html`<label class="lab"><span>A branch its commands may move, after they succeed, empty for none. Only you set it.</span><input class="field mono" placeholder="main" value=${l.moves} onInput=${put('moves', (x) => x.trim())} /></label>`}`
      : html`<label class="lab"><span>Its role. ${l.role === 'sweeper' ? 'Kairos brings sweeper: it looks for one thing and adds what it finds' : html`The document roles/<b>${l.role || '…'}</b> says how it works`}</span><input class="field mono" list="schedule-roles" placeholder="sweeper" value=${l.role} onInput=${put('role', (x) => x.trim())} /><datalist id="schedule-roles">${[...new Set(['sweeper', ...roles, ...agents.filter((a) => !a.lead && a.id !== 'orchestrator').map((a) => a.id)])].map((id) => html`<option value=${id} />`)}</datalist></label>
    <label class="lab"><span>What this one looks for, in plain words</span><textarea class="field" rows="3" maxlength="4000" placeholder="Documents that say what no longer holds" value=${l.look} onInput=${put('look')}></textarea></label>`}
    ${(!commanded || l.starts === 'time') && html`<${When} l=${l} set=${set} put=${put} />`}
    ${commanded ? html`<div class="pair"><label class="lab"><span>At most this many minutes, for all its commands</span><input class="field" type="number" min="1" max="1440" value=${l.minutes} onInput=${put('minutes', Number)} /></label></div>
      <p class="dim">Its minutes are kept on its machine from its start: no Claude session starts there in that time that would take the place. A run that reaches them fails, and its last lines become a finding.</p>`
      : html`<${Most} l=${l} put=${put} />`}
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!l.name.trim() || (commanded ? !l.commands.trim() : !l.role)}>Save</button></div><//>`;
}

export function Schedule({ project, agents, Brief }) {
  const path = `projects/${project.id}/schedule`;
  const { data, error, again } = useData(path, project.id, ['schedule', 'sessions', 'tickets']);
  const docs = useData(`projects/${project.id}/docs`, project.id, ['docs']).data || [];
  const [open, setOpen] = useState(null);
  const [brief, setBrief] = useState(null);
  if (!data) return html`<${Problem} error=${error} />`;
  const roles = docs.filter((d) => d.path.startsWith('roles/')).map((d) => d.path.slice(6));
  const save = async (l, mode) => {
    const { name, role, look, every, day, at, zone, minutes, cost, findings, days, commands, branch, starts, moves } = l;
    const commanded = mode === 'commands';
    const body = commanded ? { name, role: '', look: '', every, day, at, zone, minutes, cost: 0, findings: 1, days: 0, commands, branch, starts, moves: owner ? moves : undefined }
      : { name, role, look, every, day, at, zone, minutes, cost, findings, days, commands: '', branch: '', starts: 'time', moves: '' };
    if (await act(open.id ? 'PATCH' : 'POST', open.id ? `${path}/${open.id}` : path, body)) { setOpen(null); again(); }
  };
  // The text of a job is sent only when it was changed here: what is not sent stays that of the Kairos that runs.
  const saveJob = async (l) => {
    const body = Object.fromEntries(['name', 'every', 'day', 'at', 'zone', 'minutes', 'cost', 'findings', 'days', 'own_words'].map((k) => [k, l[k]]));
    if (l.look !== open.look) body.look = l.look;
    if (!open.id) body.job = l.job;
    if (await act(open.id ? 'PATCH' : 'POST', open.id ? `${path}/${open.id}` : path, body)) { setOpen(null); again(); }
  };
  const turnOn = ({ id, name, every, day, at, minutes, cost, findings, look }) => setOpen({ ...FRESH, job: id, name, every, day, at, minutes, cost, findings, look, own_words: '' });
  const retry = async (l) => { if (await act('POST', `${path}/${l.id}/again`)) again(); };
  const remove = async (l) => { if (confirm(`Take ${l.name} off the schedule?${l.own_words || l.by_hand ? ' What you wrote for this project goes with it.' : ''}`) && (await act('DELETE', `${path}/${l.id}`))) again(); };
  const acts = (l) => html`<button type="button" class="btn quiet" onClick=${() => setBrief({ id: l.role, name: l.name })}>Brief</button><button type="button" class="btn quiet" onClick=${() => setOpen(l)}>Change</button><button type="button" class="tool" aria-label=${`Take ${l.name} off the schedule`} title="Remove" onClick=${() => remove(l)}><${Icon} name="x" size=${14} /></button>`;  // on a phone below the name: the last column is out of sight there
  const owner = mayRule(project);
  const keptWords = (kept) => [...new Set(kept.map((k) => k.machine))].map((m) => `${m}: ${kept.filter((k) => k.machine === m).map((k) => `${moment(k.started)} for ${k.minutes} min, ${k.line}${k.open ? ' (at work)' : ''}`).join('; ')}`).join('. ');
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">The Horae</h2>
    <p class="dim" style="margin-bottom:6px;max-width:80ch">The sessions that come at a set time, for the regular upkeep of the project. One of them starts at its time without a ticket, adds what it finds as findings, and changes nothing else. It counts for the sessions of the day and takes a place as a ticket does, on the machine Kairos picks for it. A due one waits while a ticket that could start wants that place. One that is late by half its rhythm (half a day, or half a week) goes before new builds, but not before a review or a landing. One that was missed is done once. A job of the catalogue may work in a place outside the machines when you let the worker with the id sweeper do so, under Agents: add a worker named Sweeper there if there is none. A job that needs a program only a machine has, that reads the board, or whose text you changed, stays on a machine, and so does every other line. This list is saved as you change it.${data.agents.lines ? ` The orchestrator and your own sessions may keep ${data.agents.lines} line${data.agents.lines === 1 ? '' : 's'} on it, up to $${data.agents.dollars} a day together.` : ''}</p>
    ${data.lines.length > 0 && html`<div class="wide"><table class="table mid"><thead><tr><th>Name</th><th>When</th><th>At most</th><th>Next</th><th>Last</th><th class="wide-only"></th></tr></thead><tbody>${data.lines.map((l) => html`<tr key=${l.id}>
      <td><b>${l.name}</b><br />${l.commands ? html`<span class="mono faint">${runs(l)}</span>` : l.job ? html`<span class="faint">${l.by_hand ? 'A job with a text of your own' : 'A job of the catalogue'}</span>` : html`<span class="mono faint">roles/${l.role}</span>`}${l.by && l.by !== 'the owner' ? html`<span class="faint">, put here by ${l.by}</span>` : ''}${l.found && html`<br /><span class="dim">${lastRuns(l.found)}</span>`}<br /><span class="phone-only" style="white-space:nowrap">${acts(l)}</span></td><td>${(l.commands && whenCommands(l)) || when(l)}</td><td>${l.minutes} min${l.commands ? '' : html`${l.cost ? html`<br />$${l.cost} at API prices` : ''}<br />${l.findings} finding${l.findings === 1 ? '' : 's'}`}</td>
      <td>${l.why ? html`<span class="c-bronze">It is time. ${l.why}</span>${l.stuck ? html` <button type="button" class="btn quiet" onClick=${() => retry(l)}>Try again</button>` : ''}` : l.starts === 'new' ? 'Nothing new yet' : moment(l.due)}</td><td>${l.last?.command ? html`${outcomeWords(l.last)}, ${moment(l.last.started)}, ${lateWords(l.last.seconds)} on ${l.last.machine}${l.last.finding ? html`<br /><span class="faint">Finding ${l.last.finding}</span>` : ''}` : l.last ? html`<a href=${`/p/${project.id}/sessions/${l.last.id}`}>${cameOf(l.last)}, ${moment(l.last.started)}</a>${l.last.late ? html`<br /><span class="faint">Due ${moment(l.last.late.due)}, so it ran ${lateWords(l.last.late.by)} late. ${l.last.late.why ? html`Why: ${l.last.late.why}` : 'Nothing held it that Kairos saw.'}</span>` : ''}${l.last.left ? html`<br /><span class="c-bronze">${l.last.left}</span>` : ''}` : html`<span class="faint">Not yet</span>`}</td>
      <td class="wide-only" style="white-space:nowrap">${acts(l)}</td></tr>`)}</tbody></table></div>
      <p class="dim" style="margin-top:6px">Together this comes to ${aWeek(data.a_week)}. They use your Claude plan, like every other session.</p>`}
    <div class="row" style="margin-top:8px;flex-wrap:wrap"><button type="button" class="btn" style="flex:none" onClick=${() => setOpen(FRESH)}><${Icon} name="plus" size=${14} />Put a session on the schedule</button><span class="dim">For what the jobs below do not look for.</span></div>
    ${data.kept?.length > 0 && html`<p class="dim" style="margin-top:6px">Hours kept on the machines by these lines, which no Claude session takes: ${keptWords(data.kept)}.</p>`}
    <${Catalogue} jobs=${data.catalogue} lines=${data.lines} turnOn=${turnOn} turnOff=${remove} />
    ${open && open.job && html`<${Job} line=${open} job=${data.catalogue.find((j) => j.id === open.job)} close=${() => setOpen(null)} save=${saveJob} />`}
    ${open && !open.job && html`<${Line} line=${open} agents=${agents} roles=${roles} owner=${owner} close=${() => setOpen(null)} save=${save} />`}
    ${brief && html`<${Brief} project=${project} one=${brief} close=${() => setBrief(null)} />`}</section>`;
}
