// The jobs of a project: sessions and commands that come at a set time, for its upkeep. By day, week and month, each a
// row with what the last one found, that opens to change it. The hub calls such a row a line of the schedule.
import { html, useState, Problem, Switch, toast, useData, act, call, moment, mayRule, STATE_WORDS, split, spent } from './lib.js';
import { RoleText } from './agents.js';
import { Row, Part } from './rows.js';
import { TITLES } from './unsaved.js';

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const HERE = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const FRESH = { name: '', role: 'sweeper', look: '', every: 'week', day: 0, at: '06:00', zone: HERE, minutes: 60, cost: 0, findings: 1, days: 7, commands: '', branch: '', starts: 'time', moves: '', own_words: '' };
const NUMBERS = ['day', 'minutes', 'cost', 'findings', 'days'];
const IN_SIGHT = 5; // of one rhythm; the others stand one press away

const zoned = (l) => (l.zone === HERE ? '' : ` (${l.zone})`);
const when = (l) => (l.every === 'day' ? l.at : l.every === 'week' ? `${DAYS[l.day]} ${l.at}` : `Day ${l.day}, ${l.at}`) + zoned(l);
const several = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const aWeek = (n) => (n < 1 ? 'less than one session a week' : `about ${several(Math.round(n), 'session')} a week`);
// What became of the last one. One that is still being stopped is at work.
export const cameOf = (last) => (last.reached && ['ended', 'failed'].includes(last.state) ? `Stopped at its limit of ${last.reached}` : STATE_WORDS[last.state]);
// What a command run came to, in one word.
const outcomeWords = (run) => (run.pending ? 'Judging its push' : run.outcome === 'success' ? 'Passed' : run.outcome === 'could not run' ? 'Could not run' : 'Failed');
// How late, in words, from seconds: 45 min, 2 h 5 min, 3 d 4 h. At least a minute.
export function lateWords(seconds) {
  const { minutes } = split(seconds);
  if (minutes < 1440) return spent(Math.max(1, minutes) * 60);
  const hours = Math.round(minutes / 60);
  return `${Math.floor(hours / 24)} d${hours % 24 ? ` ${hours % 24} h` : ''}`;
}
// What the last one brought, in a few words. Of one that ended well that is what it found.
const lastWords = ({ last, found }) => (!last ? 'not run yet' : last.command ? outcomeWords(last) : last.state !== 'ended' || last.reached ? cameOf(last) : found?.last ? several(found.last, 'finding') : 'nothing found');
const wentWrong = ({ last }) => !!last && (last.command ? !last.pending && last.outcome !== 'success' : last.state === 'failed');
// What its last sessions brought. A job of commands, and one that never ran, has none.
const foundWords = (f) => (f.added ? `${several(f.added, 'finding')}: ${f.taken} taken up, ${f.dropped} dropped${f.added > f.taken + f.dropped ? `, ${f.added - f.taken - f.dropped} waiting` : ''}` : 'no findings');
const lastRuns = (f) => `In its last ${f.runs === 1 ? 'run' : `${f.runs} runs`} ${foundWords(f)}.`;

// How often, on which day and at what time: the same for every job.
const When = ({ l, set, put }) => html`<div class="pair"><label class="lab"><span>How often</span><select class="field" value=${l.every} onChange=${(e) => set({ every: e.target.value, day: e.target.value === 'month' ? 1 : 0 })}><option value="day">Every day</option><option value="week">Every week</option><option value="month">Every month</option></select></label>
    ${l.every === 'week' && html`<label class="lab"><span>On</span><select class="field" value=${l.day} onChange=${put('day')}>${DAYS.map((name, i) => html`<option value=${i}>${name}</option>`)}</select></label>`}
    ${l.every === 'month' && html`<label class="lab"><span>On day, 1 to 28</span><input class="field" type="number" min="1" max="28" value=${l.day} onInput=${put('day')} /></label>`}
    <label class="lab"><span>At, by the clock in ${l.zone}</span><input class="field" type="time" value=${l.at} onInput=${put('at')} /></label></div>`;

// The most one session of a job may use and add.
const Most = ({ l, put }) => html`<div class="pair"><label class="lab"><span>At most this many minutes</span><input class="field" type="number" min="1" max="1440" value=${l.minutes} onInput=${put('minutes')} /></label>
      <label class="lab"><span>At most this many dollars, 0 for no limit</span><input class="field" type="number" min="0" step="0.01" value=${l.cost} onInput=${put('cost')} /></label>
      <label class="lab"><span>At most this many findings each time, 1 to 5</span><input class="field" type="number" min="1" max="5" value=${l.findings} onInput=${put('findings')} /></label>
      <label class="lab"><span>Days a finding may wait to be taken up, 0 for ever</span><input class="field" type="number" min="0" max="90" value=${l.days} onInput=${put('days')} /></label></div>
    <p class="dim">Rely on the minutes: Kairos counts them itself. The dollars are what Claude Code reckons the same work would cost at API prices. On a Claude plan nobody pays them, and they do not say how much of the plan is used. Claude Code looks at them only between its steps, so a session can end somewhat above.</p>`;

// The fields of a job of the catalogue. Its text comes with Kairos and stays the newest one, unless it is changed here.
function OfCatalogue({ l, job, set, put }) {
  const own = !!l.look.trim() && l.look.trim() !== job?.look;
  return html`${job && html`<p class="dim">${job.sentence}.</p>`}<${When} l=${l} set=${set} put=${put} /><${Most} l=${l} put=${put} />
    <label class="lab"><span>What only holds for this project. Its session reads this beside the text of the job</span><textarea class="field" rows="3" maxlength="4000" placeholder="Leave the folder examples alone" value=${l.own_words} onInput=${put('own_words')}></textarea></label>
    <details open=${l.by_hand}><summary>The text of the job</summary><textarea class="field" rows="9" maxlength="4000" aria-label="The text of the job" value=${l.look} onInput=${put('look')}></textarea>
      <p class="dim">${own ? 'Changed by hand, so it stays as it is here when a later Kairos brings a better one. ' : 'It comes with Kairos, and a later version may bring a better one. Changed here, it stays as you leave it.'}${own && job && html`<button type="button" class="btn quiet" onClick=${() => set({ look: job.look })}>Take the text of Kairos again</button>`}</p></details>`;
}

// The fields of a job of your own: a session that follows a role, or commands with no session.
function OfYourOwn({ l, set, put, roles, agents, owner }) {
  const commanded = l.mode === 'commands';
  return html`<div class="pair"><label class="lab"><span>Its name, such as Docs check</span><input class="field" value=${l.name} onInput=${put('name')} /></label>
      <label class="lab"><span>What it does</span><select class="field" value=${l.mode} onChange=${put('mode')}><option value="role">A Claude session that follows a role</option><option value="commands">Commands on a machine, with no Claude session</option></select></label></div>
    ${commanded ? html`<label class="lab"><span>Its commands, one a line, run in order on one commit, stopping at the first that fails. Its project's setup runs first.</span><textarea class="field mono" rows="3" placeholder="make prove" value=${l.commands} onInput=${put('commands')}></textarea></label>
      <div class="pair"><label class="lab"><span>In this branch, empty for the project's</span><input class="field mono" placeholder="next" value=${l.branch} onInput=${put('branch')} /></label>
      <label class="lab"><span>When it starts</span><select class="field" value=${l.starts} onChange=${put('starts')}><option value="time">At its time, below</option><option value="new">When its branch has something new that passed</option></select></label>
      ${owner && html`<label class="lab"><span>A branch its commands may move, after they succeed. Only you set it.</span><input class="field mono" placeholder="None" value=${l.moves} onInput=${put('moves')} /></label>`}</div>`
    : html`<label class="lab"><span>Its role. ${l.role === 'sweeper' ? 'Kairos brings sweeper: it looks for one thing and adds what it finds' : html`The document roles/<b>${l.role || '…'}</b> says how it works`}</span><input class="field mono" list="job-roles" placeholder="sweeper" value=${l.role} onInput=${put('role')} /><datalist id="job-roles">${[...new Set(['sweeper', ...roles, ...agents.filter((a) => a.id !== 'orchestrator').map((a) => a.id)])].map((id) => html`<option value=${id} />`)}</datalist></label>
    <label class="lab"><span>What this one looks for, in plain words</span><textarea class="field" rows="3" maxlength="4000" placeholder="Documents that say what no longer holds" value=${l.look} onInput=${put('look')}></textarea></label>`}
    ${(!commanded || l.starts === 'time') && html`<${When} l=${l} set=${set} put=${put} />`}
    ${commanded ? html`<div class="pair"><label class="lab"><span>At most this many minutes, for all its commands</span><input class="field" type="number" min="1" max="1440" value=${l.minutes} onInput=${put('minutes')} /></label></div>
      <p class="dim">Its minutes are kept on its machine from its start: no Claude session starts there in that time that would take the place. A run that reaches them fails, and its last lines become a finding.</p>`
    : html`<${Most} l=${l} put=${put} />`}`;
}

// What goes to the hub of a job that changed. `mode` is a word of this page only: what the other one needs is emptied.
const sent = ({ mode, ...fields }, owner) => {
  const body = { ...fields, ...(mode === 'commands' ? { role: '', look: '', cost: 0, findings: 1, days: 0 } : mode === 'role' ? { commands: '', branch: '', starts: 'time', moves: '' } : {}) };
  if (!owner) delete body.moves;
  for (const name of NUMBERS) if (name in body) body[name] = Number(body[name]);
  for (const name of ['role', 'branch', 'moves']) if (name in body) body[name] = body[name].trim();
  return body;
};
const lacks = (l) => (!l.name.trim() ? 'The new job needs a name.' : l.job ? '' : l.mode === 'commands' ? (l.commands.trim() ? '' : `${l.name} needs a command.`) : l.role.trim() ? '' : `${l.name} needs a role.`);

export function Jobs({ project, s, set, one: [open, press, show], loose, keep }) {
  const path = `projects/${project.id}/schedule`;
  const { data, error, again } = useData(path, project.id, ['schedule', 'sessions', 'tickets']);
  const docs = useData(`projects/${project.id}/docs`, project.id, ['docs']).data || [];
  const [adding, setAdding] = useState(false);
  const [told, setTold] = useState('');
  if (!data) return html`<${Problem} error=${error} />`;
  const owner = mayRule(project);
  const roles = docs.filter((d) => d.path.startsWith('roles/')).map((d) => d.path.slice(6));
  const modeOf = (l) => (l.commands ? 'commands' : 'role');
  // Only what was changed of a job is kept, over the job as the hub has it now. `id` is '' for the new one.
  const draft = (l) => {
    const id = `job ${l.id || ''}`;
    const base = { ...l, mode: modeOf(l) };
    const now = { ...base, ...loose[id]?.value };
    const change = (fields) => {
      const value = Object.fromEntries(Object.entries({ ...loose[id]?.value, ...fields }).filter(([name, x]) => String(x) !== String(base[name])));
      const none = !Object.keys(value).length;
      keep(id, none ? null : { name: l.name || 'The new job', value, cannot: lacks({ ...base, ...value }),
        save: async (mine) => {
          await call(l.id ? 'PATCH' : 'POST', l.id ? `${path}/${l.id}` : path, l.id ? sent(mine, owner) : sent({ ...base, ...mine }, owner));
          await again();
          if (!l.id) show('');
          return (later) => later;
        } });
    };
    return { l: now, set: change, put: (name) => (e) => change({ [name]: e.target.value }) };
  };
  const turnOn = async (job) => { const on = await act('POST', path, { job: job.id, zone: HERE }); if (on) toast.say(`${on.name} is on: it stands in the list above`); again(); };
  const retry = async (l) => { if (await act('POST', `${path}/${l.id}/again`)) again(); };
  const remove = async (l) => { if (confirm(`Take ${l.name} off? It does not run any more.${l.own_words || l.by_hand ? ' What you wrote for this project goes with it.' : ''}`) && (await act('DELETE', `${path}/${l.id}`))) { keep(`job ${l.id}`, null); show(''); again(); } };
  const keptWords = (kept) => [...new Set(kept.map((k) => k.machine))].map((m) => `${m}: ${kept.filter((k) => k.machine === m).map((k) => `${moment(k.started)} for ${k.minutes} min, ${k.line}${k.open ? ' (at work)' : ''}`).join('; ')}`).join('. ');
  const isNew = (l) => !!l.commands && l.starts === 'new';
  const groups = [['Every day', (l) => l.every === 'day'], ['Every week', (l) => l.every === 'week'], ['Every month', (l) => l.every === 'month']].map(([title, fits]) => [title, data.lines.filter((l) => !isNew(l) && fits(l)).sort((a, b) => a.day - b.day || a.at.localeCompare(b.at))]);
  const row = (l) => html`<${Line} key=${l.id} line=${l} draft=${draft(l)} project=${project} job=${data.catalogue.find((j) => j.id === l.job)} open=${open === l.id} press=${press(l.id)} more=${{ roles, agents: s.agents, owner }} retry=${retry} remove=${remove} told=${told === l.id} tell=${() => setTold(l.id)} loose=${loose} keep=${keep} />`;
  const fresh = draft(FRESH);
  const { schedule_lines: most, schedule_dollars: dollars } = s;
  return html`<p class="dim set-text">Sessions that keep the project healthy at a set time. They only add findings to the board.${data.lines.length ? ` Together they come to ${aWeek(data.a_week)}, on your Claude plan, and count for the sessions of a day.` : ''}</p>
    ${groups.filter(([, lines]) => lines.length).map(([title, lines]) => html`<${Rhythm} key=${title} title=${title} lines=${lines} row=${row} open=${open} />`)}
    ${data.lines.some(isNew) && html`<${Rhythm} title="When a branch has something new that passed" lines=${data.lines.filter(isNew)} row=${row} open=${open} />`}
    ${data.kept?.length > 0 && html`<p class="dim set-text">Hours kept on the machines by these jobs, which no Claude session takes: ${keptWords(data.kept)}.</p>`}
    <div class="set-does add-set"><button type="button" class="btn" aria-expanded=${String(adding)} onClick=${() => setAdding(!adding)}>${adding ? 'Close the catalogue' : 'Add from the catalogue'}</button><button type="button" class="btn" aria-expanded=${String(open === '@new')} onClick=${() => show(open === '@new' ? '' : '@new')}>Make a job of your own</button></div>
    ${open === '@new' && html`<article class="set open"><div class="set-fields"><${OfYourOwn} ...${fresh} roles=${roles} agents=${s.agents} owner=${owner} /></div></article>`}
    ${adding && html`<${Catalogue} jobs=${data.catalogue} lines=${data.lines} turnOn=${turnOn} turnOff=${remove} />`}
    <${Part} title="What agents may add">
      <${Row} title=${TITLES.schedule_lines} now=${Number(most) ? `${most}, for at most $${dollars || 0} a day together` : 'None: only you change them'} open=${open === '@limits'} press=${press('@limits')}>
        <div class="pair"><label class="lab"><span>Jobs the orchestrator and your own sessions may keep. 0: only you change them</span><input class="field" type="number" min="0" max="1000" aria-label=${TITLES.schedule_lines} value=${most} onInput=${(e) => set({ ...s, schedule_lines: e.target.value })} /></label>
        <label class="lab"><span>The most they may cost together, in whole dollars a day</span><input class="field" type="number" min="0" max="1000" aria-label=${TITLES.schedule_dollars} value=${dollars} onInput=${(e) => set({ ...s, schedule_dollars: e.target.value })} /></label></div><//><//>
    <details class="set-text about"><summary>When a job runs, and where</summary><p class="dim">A job starts at its time without a ticket and takes a place as a ticket does, on the machine Kairos picks for it. A due one waits while a ticket that could start wants that place. One that is late by half its rhythm (half a day, or half a week) goes before new builds, but not before a review or a landing. One that was missed is done once. One that looks only at new code does not start when nothing new landed since its last look.</p>
      <p class="dim">A job of the catalogue may work in a place outside the machines when you let the agent with the id sweeper do so, under Agents: add one named Sweeper there if there is none. A job that needs a program only a machine has, that reads the board, or whose text you changed, stays on a machine, and so does every other job.</p></details>`;
}

// The jobs of one rhythm. The first few are in sight, and always one that waits for something and the one that is open.
function Rhythm({ title, lines, row, open }) {
  const [all, set] = useState(false);
  const seen = lines.length > IN_SIGHT + 1 && !all ? lines.filter((l, i) => i < IN_SIGHT || l.why || l.id === open) : lines;
  return html`<${Part} title=${title} n=${lines.length} label=${title}>${seen.map(row)}
    ${lines.length > IN_SIGHT + 1 && (all || seen.length < lines.length) && html`<button type="button" class="further" onClick=${() => set(!all)}>${all ? 'Show less' : `${lines.length - seen.length} more`}</button>`}<//>`;
}

function Line({ line: l, draft, project, job, open, press, more, retry, remove, told, tell, loose, keep }) {
  const role = { id: l.role, name: l.role === 'sweeper' ? 'Sweeper' : l.role };
  const says = l.why ? html`<span class=${l.stuck ? 'c-bronze' : ''}>It is time. ${l.why}</span>` : [l.skipped, l.last?.left].filter(Boolean).join(' ');
  const last = lastWords(l);
  return html`<${Row} title=${l.name} says=${says} now=${html`<span class="set-when">${isTimed(l) ? when(l) : l.branch || 'The main branch'}</span><span class="set-last ${wentWrong(l) ? 'c-trouble' : ''}">${last}</span>`} open=${open} press=${press}>
    <p class="dim">${l.starts === 'new' && l.commands ? 'It starts when there is something new.' : `Next: ${moment(l.due)}.`} ${l.last?.command ? `Last: ${outcomeWords(l.last)}, ${moment(l.last.started)}, ${lateWords(l.last.seconds)} on ${l.last.machine}.${l.last.finding ? ` Finding ${l.last.finding}.` : ''}`
      : l.last ? html`Last: <a class="link" href=${`/p/${project.id}/sessions/${l.last.id}`}>${cameOf(l.last)}, ${moment(l.last.started)}</a>.${l.last.late ? ` It was due ${moment(l.last.late.due)}, so it ran ${lateWords(l.last.late.by)} late. ${l.last.late.why ? `Why: ${l.last.late.why}` : 'Nothing held it that Kairos saw.'}` : ''}` : 'It has not run yet.'} ${l.found ? lastRuns(l.found) : ''} ${l.by && l.by !== 'the owner' ? `Put here by ${l.by}.` : ''}${l.by_hand ? ' It has a text of your own.' : ''}</p>
    ${l.stuck && html`<div class="set-does"><button type="button" class="btn needs-you" onClick=${() => retry(l)}>Try again</button></div>`}
    ${l.job ? html`<${OfCatalogue} job=${job} ...${draft} />` : html`<${OfYourOwn} ...${draft} ...${more} />`}
    ${told && l.role && html`<${RoleText} project=${project} one=${role} loose=${loose} keep=${keep} />`}
    <div class="set-does">${!told && l.role && html`<button type="button" class="btn" onClick=${tell}>What its role is told</button>`}<button type="button" class="btn quiet stop" aria-label=${`Take off ${l.name}`} onClick=${() => remove(l)}>Take it off</button></div><//>`;
}
const isTimed = (l) => !(l.commands && l.starts === 'new');

// Every job that comes with Kairos, by group. A switch turns it on, with the time and the limits it proposes, or off;
// what a machine lacks is said beside it.
function Catalogue({ jobs, lines, turnOn, turnOff }) {
  const groups = [...new Set(jobs.map((j) => j.group))];
  return html`<section class="jobs" aria-label="The catalogue">
    <p class="dim">Each one looks for one thing on the newest main, at its own hour. It changes no code: what it finds becomes a ticket, and goes the way of all other work. Turned on, it stands in the list above, where you change its time and its limits.</p>
    ${groups.map((g) => html`<div key=${g}><h3>${g}</h3>${jobs.filter((j) => j.group === g).map((j) => { const on = lines.find((l) => l.job === j.id); return html`<div class="job" key=${j.id}><div><span>${j.name}</span><br /><span class="dim">${j.sentence}</span>${!on && j.why && html`<br /><span class="faint">Cannot be turned on. ${j.why}</span>`}</div><${Switch} label=${j.name} on=${!!on} disabled=${!on && !!j.why} set=${() => (on ? turnOff(on) : turnOn(j))} /></div>`; })}</div>`)}</section>`;
}
