// The Horae, sessions on a schedule: the list of one project, in its settings. Each change is saved at once.
import { html, useState, Icon, Dialog, Problem, useData, act, moment, mayRule, STATE_WORDS } from './lib.js';

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const HERE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const FRESH = { name: '', role: '', look: '', every: 'week', day: 0, at: '06:00', zone: HERE, minutes: 60, cost: 0, findings: 1, days: 7, commands: '', branch: '', starts: 'time', moves: '' };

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

function Line({ line, agents, roles, close, save, owner }) {
  const [l, set] = useState(line);
  const [mode, setMode] = useState(line.commands ? 'commands' : 'role');
  const put = (name, kind = (x) => x) => (e) => set({ ...l, [name]: kind(e.target.value) });
  const often = (e) => set({ ...l, every: e.target.value, day: e.target.value === 'month' ? 1 : 0 });
  const commanded = mode === 'commands';
  return html`<${Dialog} title=${line.id ? line.name : 'A session on a schedule'} close=${close} onSubmit=${() => save(l, mode)}>
    <label class="lab"><span>Its name, such as Docs check</span><input class="field" value=${l.name} onInput=${put('name')} /></label>
    <label class="lab"><span>What it does</span><select class="field" value=${mode} onChange=${(e) => setMode(e.target.value)}><option value="role">A Claude session that follows a role</option><option value="commands">Commands on a machine, with no Claude session</option></select></label>
    ${commanded ? html`<label class="lab"><span>Its commands, one a line, run in order on one commit, stopping at the first that fails. Its project's setup runs first.</span><textarea class="field mono" rows="3" placeholder="make prove" value=${l.commands} onInput=${put('commands')}></textarea></label>
      <div class="pair"><label class="lab"><span>In this branch, empty for the project's</span><input class="field mono" placeholder="next" value=${l.branch} onInput=${put('branch', (x) => x.trim())} /></label>
      <label class="lab"><span>When it starts</span><select class="field" value=${l.starts} onChange=${put('starts')}><option value="time">At its time, below</option><option value="new">When its branch has something new that passed</option></select></label></div>
      ${owner && html`<label class="lab"><span>A branch its commands may move, after they succeed, empty for none. Only you set it.</span><input class="field mono" placeholder="main" value=${l.moves} onInput=${put('moves', (x) => x.trim())} /></label>`}`
      : html`<label class="lab"><span>Its role. The document roles/<b>${l.role || '…'}</b> says how it works</span><input class="field mono" list="schedule-roles" placeholder="docs-check" value=${l.role} onInput=${put('role', (x) => x.trim())} /><datalist id="schedule-roles">${[...new Set([...roles, ...agents.filter((a) => !a.lead && a.id !== 'orchestrator').map((a) => a.id)])].map((id) => html`<option value=${id} />`)}</datalist></label>
    <label class="lab"><span>What this one looks for, in plain words</span><textarea class="field" rows="3" maxlength="4000" placeholder="Documents that say what no longer holds" value=${l.look} onInput=${put('look')}></textarea></label>`}
    ${(!commanded || l.starts === 'time') && html`<div class="pair"><label class="lab"><span>How often</span><select class="field" value=${l.every} onChange=${often}><option value="day">Every day</option><option value="week">Every week</option><option value="month">Every month</option></select></label>
      ${l.every === 'week' && html`<label class="lab"><span>On</span><select class="field" value=${l.day} onChange=${put('day', Number)}>${DAYS.map((name, i) => html`<option value=${i}>${name}</option>`)}</select></label>`}
      ${l.every === 'month' && html`<label class="lab"><span>On day, 1 to 28</span><input class="field" type="number" min="1" max="28" value=${l.day} onInput=${put('day', Number)} /></label>`}</div>
    <div class="pair"><label class="lab"><span>At, by the clock in ${l.zone}</span><input class="field" type="time" value=${l.at} onInput=${put('at')} /></label></div>`}
    <div class="pair"><label class="lab"><span>How often</span><select class="field" value=${l.every} onChange=${often}><option value="day">Every day</option><option value="week">Every week</option><option value="month">Every month</option></select></label>
      ${l.every === 'week' && html`<label class="lab"><span>On</span><select class="field" value=${l.day} onChange=${put('day', Number)}>${DAYS.map((name, i) => html`<option value=${i}>${name}</option>`)}</select></label>`}
      ${l.every === 'month' && html`<label class="lab"><span>On day, 1 to 28</span><input class="field" type="number" min="1" max="28" value=${l.day} onInput=${put('day', Number)} /></label>`}</div>
    <div class="pair"><label class="lab"><span>At, by the clock in ${l.zone}</span><input class="field" type="time" value=${l.at} onInput=${put('at')} /></label></div>
    ${commanded ? html`<div class="pair"><label class="lab"><span>At most this many minutes, for all its commands</span><input class="field" type="number" min="1" max="1440" value=${l.minutes} onInput=${put('minutes', Number)} /></label></div>
      <p class="dim">Its minutes are kept on its machine from its start: no Claude session starts there in that time that would take the place. A run that reaches them fails, and its last lines become a finding.</p>`
      : html`<div class="pair"><label class="lab"><span>At most this many minutes</span><input class="field" type="number" min="1" max="1440" value=${l.minutes} onInput=${put('minutes', Number)} /></label>
      <label class="lab"><span>At most this many dollars, 0 for no limit</span><input class="field" type="number" min="0" step="0.01" value=${l.cost} onInput=${put('cost', Number)} /></label></div>
    <div class="pair"><label class="lab"><span>At most this many findings each time, 1 to 5</span><input class="field" type="number" min="1" max="5" value=${l.findings} onInput=${put('findings', Number)} /></label>
      <label class="lab"><span>Days a finding may wait to be taken up, 0 for ever</span><input class="field" type="number" min="0" max="90" value=${l.days} onInput=${put('days', Number)} /></label></div>
    <p class="dim">Rely on the minutes: Kairos counts them itself. The dollars are what Claude Code reckons the same work would cost at API prices. On a Claude plan nobody pays them, and they do not say how much of the plan is used. Claude Code looks at them only between its steps, so a session can end somewhat above.</p>`}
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
  const retry = async (l) => { if (await act('POST', `${path}/${l.id}/again`)) again(); };
  const remove = async (l) => { if (confirm(`Take ${l.name} off the schedule?`) && (await act('DELETE', `${path}/${l.id}`))) again(); };
  const acts = (l) => html`<button type="button" class="btn quiet" onClick=${() => setBrief({ id: l.role, name: l.name })}>Brief</button><button type="button" class="btn quiet" onClick=${() => setOpen(l)}>Change</button><button type="button" class="tool" aria-label=${`Take ${l.name} off the schedule`} title="Remove" onClick=${() => remove(l)}><${Icon} name="x" size=${14} /></button>`;  // on a phone below the name: the last column is out of sight there
  const owner = mayRule(project);
  const keptWords = (kept) => [...new Set(kept.map((k) => k.machine))].map((m) => `${m}: ${kept.filter((k) => k.machine === m).map((k) => `${moment(k.started)} for ${k.minutes} min, ${k.line}${k.open ? ' (at work)' : ''}`).join('; ')}`).join('. ');
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">The Horae</h2>
    <p class="dim" style="margin-bottom:6px">The sessions that come at a set time, for the regular upkeep of the project. One of them starts at its time without a ticket, adds what it finds as findings, and changes nothing else. It counts for the sessions of the day and takes a place as a ticket does, on the machine Kairos picks for it. A due one waits while a ticket that could start wants that place. One that is late by half its rhythm (half a day, or half a week) goes before new builds, but not before a review or a landing. One that was missed is done once. It runs on a machine, never in a place outside one. This list is saved as you change it.${data.agents.lines ? ` The orchestrator and your own sessions may keep ${data.agents.lines} line${data.agents.lines === 1 ? '' : 's'} on it, up to $${data.agents.dollars} a day together.` : ''}</p>
    ${data.lines.length > 0 && html`<div class="wide"><table class="table mid"><thead><tr><th>Name</th><th>When</th><th>At most</th><th>Next</th><th>Last</th><th class="wide-only"></th></tr></thead><tbody>${data.lines.map((l) => html`<tr key=${l.id}>
      <td><b>${l.name}</b><br />${l.commands ? html`<span class="mono faint">${runs(l)}</span>` : html`<span class="mono faint">roles/${l.role}</span>`}${l.by && l.by !== 'the owner' ? html`<span class="faint">, put here by ${l.by}</span>` : ''}<br /><span class="phone-only" style="white-space:nowrap">${acts(l)}</span></td><td>${(l.commands && whenCommands(l)) || when(l)}</td><td>${l.minutes} min${l.commands ? '' : html`${l.cost ? html`<br />$${l.cost} at API prices` : ''}<br />${l.findings} finding${l.findings === 1 ? '' : 's'}`}</td>
      <td>${l.why ? html`<span class="c-bronze">It is time. ${l.why}</span>${l.stuck ? html` <button type="button" class="btn quiet" onClick=${() => retry(l)}>Try again</button>` : ''}` : l.starts === 'new' ? 'Nothing new yet' : moment(l.due)}</td><td>${l.last?.command ? html`${outcomeWords(l.last)}, ${moment(l.last.started)}, ${lateWords(l.last.seconds)} on ${l.last.machine}${l.last.finding ? html`<br /><span class="faint">Finding ${l.last.finding}</span>` : ''}` : l.last ? html`<a href=${`/p/${project.id}/sessions/${l.last.id}`}>${cameOf(l.last)}, ${moment(l.last.started)}</a>${l.last.late ? html`<br /><span class="faint">Due ${moment(l.last.late.due)}, so it ran ${lateWords(l.last.late.by)} late. ${l.last.late.why ? html`Why: ${l.last.late.why}` : 'Nothing held it that Kairos saw.'}</span>` : ''}` : html`<span class="faint">Not yet</span>`}</td>
      <td class="wide-only" style="white-space:nowrap">${acts(l)}</td></tr>`)}</tbody></table></div>
      <p class="dim" style="margin-top:6px">Together this comes to ${aWeek(data.a_week)}. They use your Claude plan, like every other session.</p>`}
    <div class="row" style="margin-top:8px;flex-wrap:wrap"><button type="button" class="btn" style="flex:none" onClick=${() => setOpen(FRESH)}><${Icon} name="plus" size=${14} />Put a session on the schedule</button><span class="dim">Write its brief first, as the document roles/… with a name such as docs-check.</span></div>
    ${data.kept?.length > 0 && html`<p class="dim" style="margin-top:6px">Hours kept on the machines by these lines, which no Claude session takes: ${keptWords(data.kept)}.</p>`}
    ${open && html`<${Line} line=${open} agents=${agents} roles=${roles} owner=${owner} close=${() => setOpen(null)} save=${save} />`}
    ${brief && html`<${Brief} project=${project} one=${brief} close=${() => setBrief(null)} />`}</section>`;
}
