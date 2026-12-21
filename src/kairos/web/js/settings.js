// Settings: of the factory (look, machines, keys) and of one project (states, limits, who works).
import { html, Strip, useState, useEffect, Icon, MACHINE, useData, act, call, ago, Copy, Dialog, Switch, toast } from './lib.js';
import { Machines } from './home.js';
import { Schedule } from './schedule.js';
import { Pages } from './screens.js';
import { runsOn, chosen, valueOf, labelOf, worksWith, farNote, placeOf, horaeDefault } from './places.js';

export const idOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');
const hasTickets = (one) => one.id !== 'orchestrator';

const KAIROS = 'git+https://github.com/shbunder/kairos-ai-factory';

// Who the owner let in, and to which projects.
const ROLES = [['', 'Not in it'], ['member', 'Member'], ['guest', 'Guest']];

function People({ projects }) {
  const { data, again } = useData('people', '', ['people']);
  const [inviting, setInviting] = useState(false);
  if (!data) return null;
  const put = async (one, project, role) => { await act('PUT', `people/${one.id}/projects/${project.id}`, { role }); again(); };
  return html`<section class="sec"><h2>People<span class="grow"></span><button class="btn" onClick=${() => setInviting(true)}><${Icon} name="plus" size=${14} />Invite somebody</button></h2>
    <p class="dim" style="max-width:70ch">A member writes tickets and documents, answers the questions a session marks for members and speaks to sessions, in the projects you add them to, and can make keys for their own Claude Code. A guest reads and comments. Limits, settings and machines stay yours, and only you start work.</p>
    ${!data.can_come && html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>Nobody you invite can sign in yet. That goes through Cloudflare Access, which is not set up for this factory.</span></p>`}
    ${data.people.length > 0 && html`<div class="wide"><table class="table mid"><thead><tr><th>Name</th><th>Address</th><th>Last here</th>${projects.map((p) => html`<th key=${p.id}>${p.name}</th>`)}<th></th></tr></thead><tbody>${data.people.map((one) => html`<tr key=${one.id}><td>${one.name}</td><td class="dim">${one.address}</td><td class="dim">${one.seen ? ago(one.seen) : 'Never'}</td>
      ${projects.map((p) => html`<td key=${p.id}><select class="field" style="width:110px" aria-label=${`${one.name} in ${p.name}`} value=${one.projects[p.id] || ''} onChange=${(e) => put(one, p, e.target.value)}>${ROLES.map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select></td>`)}
      <td style="text-align:right"><button class="btn quiet stop" onClick=${async () => { if (confirm(`End the invitation of ${one.name}? They cannot sign in any more, from now on.`)) { await act('DELETE', `people/${one.id}`); again(); } }}>End</button></td></tr>`)}</tbody></table></div>`}
    ${inviting && html`<${Invite} close=${() => { setInviting(false); again(); }} />`}</section>`;
}

function Invite({ close }) {
  const [p, set] = useState({ address: '', name: '' });
  const put = (name) => (e) => set({ ...p, [name]: e.target.value });
  return html`<${Dialog} title="Invite somebody" close=${close} onSubmit=${async () => { if (await act('POST', 'people', p)) close(); }}>
    <label class="lab"><span>The address they sign in with</span><input class="field" type="email" value=${p.address} onInput=${put('address')} /></label>
    <label class="lab"><span>Their name. It stands under everything they do.</span><input class="field" value=${p.name} onInput=${put('name')} /></label>
    <p class="dim">Kairos sends no message. Let the address in at Cloudflare Access too, add them to a project here, and tell them where this page is.</p>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!p.address.trim() || !p.name.trim()}>Invite</button></div><//>`;
}

export function Settings({ overview, look, setLook }) {
  const { owner, name } = overview.me;
  const { data: keys, again } = useData('keys', '', ['machines', 'keys', 'people']);
  const makes = owner || overview.projects.some((p) => p.role === 'member');
  const [making, setMaking] = useState(false);
  const [note, setNote] = useState(typeof Notification === 'undefined' ? 'none' : Notification.permission);
  return html`<div class="head"><h1>Settings</h1>${makes && html`<span class="grow"></span><button class="btn main-act" onClick=${() => setMaking(true)}><${Icon} name="plus" size=${14} />Connect a computer</button>`}</div><div class="scroll"><div class="page">
    <section class="sec" style="margin-top:0"><h2>Look</h2><div class="form">
      <div class="row"><span class="grow">Light instead of dark</span><${Switch} label="Light" on=${look.theme === 'light'} set=${(on) => setLook({ ...look, theme: on ? 'light' : 'dark' })} /></div>
      <div class="row"><span class="grow">Pages on the right, conversation on the left</span><${Switch} label="Pages on the right" on=${look.right} set=${(right) => setLook({ ...look, right })} /></div>
      ${note !== 'none' && html`<div class="row"><span class="grow">Tell me on this device when something waits for me<br /><small>${note === 'denied' ? 'This browser blocks it. Allow notifications for this site first.' : 'Works while Kairos is open, also in the background.'}</small></span><${Switch} label="Notifications" on=${look.notify && note === 'granted'} set=${async (on) => { if (on && note !== 'granted') setNote(await Notification.requestPermission()); setLook({ ...look, notify: on }); }} /></div>`}</div></section>
    ${!owner && html`<section class="sec"><h2>You</h2><p class="dim">You are here as ${name}. That name stands under what you do.</p><p style="margin-top:12px"><a class="btn" href="/cdn-cgi/access/logout" target="_self"><${Icon} name="log-out" size=${14} />Sign out</a></p></section>`}
    ${owner && html`<${People} projects=${overview.projects} />
    <section class="sec"><h2>Machines</h2>
      ${overview.machines.length ? html`<${Machines} machines=${overview.machines} plans=${overview.plans} kairos=${overview.version} />` : html`<p class="dim">Work happens on your own machines, under your own Claude sign-in. Each one calls the factory; the factory never calls a machine.</p>`}
      ${overview.version && html`<p class="faint" style="font-size:12px;margin-top:12px">The factory runs Kairos ${overview.version}. A machine gets work only with that same version.</p>`}</section>
`}
    ${makes && html`<section class="sec"><h2>Claude Code</h2><p class="dim" style="max-width:70ch">With the Kairos plugin, every Claude session you open yourself can read and change tickets and documents too${owner ? ', and can bring a new project in' : ', in the projects you are a member of. It shows here under your name'}.</p>
      <p class="dim" style="max-width:70ch;margin-top:8px">The plugin does not renew itself. To bring the newest to a machine that has it, run this there, and then open its Claude sessions again. It needs no key.</p><${Copy} text="claude plugin marketplace update kairos && claude plugin update kairos@kairos" /></section>`}
    ${(makes || keys?.length > 0) && html`<section class="sec"><h2>Keys</h2>${!keys?.length ? html`<p class="dim">You have no keys.</p>` : html`<div class="wide"><table class="table mid"><thead><tr><th>For</th>${owner && html`<th>Whose</th>`}<th>Kind</th><th>Made</th><th>Last used</th><th></th></tr></thead><tbody>${keys.map((k) => html`<tr key=${k.id}><td>${k.name}</td>${owner && html`<td>${k.whose || 'Yours'}</td>`}<td class="dim">${{ owner: 'You', machine: 'Machine', agent: 'Claude Code' }[k.kind]}${k.project ? `, ${k.project} only` : ''}</td><td class="dim">${ago(k.created)}</td><td class="dim">${k.used ? ago(k.used) : 'Never'}</td><td style="text-align:right">${k.kind !== 'owner' && html`<button class="btn quiet stop" onClick=${async () => { if (confirm(`End the key for ${k.name}? Whatever uses it stops working at once.`)) { await act('DELETE', `keys/${k.id}`); again(); } }}>End</button>`}</td></tr>`)}</tbody></table></div>`}
      ${owner && html`<p style="margin-top:18px"><button class="btn" onClick=${async () => { await act('POST', 'sign-out'); location.assign('/'); }}><${Icon} name="log-out" size=${14} />Sign out on this device</button></p>`}</section>`}
  </div></div>${making && html`<${NewKey} owner=${owner} close=${() => { setMaking(false); again(); }} />`}`;
}

const SLUG = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

// One computer: for work, for its person's own Claude sessions, or both. Each key is made once and shown once,
// in the order the command asks for them: the machine's first, then the one for Claude Code.
function NewKey({ owner, close }) {
  const [name, set] = useState('');
  const [work, setWork] = useState(true);
  const [own, setOwn] = useState(true);
  const [made, setMade] = useState(null); // { address, work, own, machine, agent }; a key that is not wanted stays ''
  const [trouble, setTrouble] = useState('');
  const [busy, setBusy] = useState(false);
  const id = SLUG(name);
  const job = owner && work; // a member's only choice is their own sessions: a machine is the owner's to let in
  const plugin = !owner || own;
  const one = async (kind) => {
    try { return await call('POST', 'keys', { kind, name: id }); } catch (problem) { setTrouble(problem.message); return null; }
  };
  const start = async () => {
    if (busy) return;
    setBusy(true); setTrouble('');
    try {
      let mine = made || { address: location.origin, work: job, own: plugin, machine: '', agent: '' };
      if (mine.work && !mine.machine) {
        const got = await one('machine');
        if (!got) return;
        mine = { ...mine, address: got.address || location.origin, machine: got.key };
      }
      if (mine.own && !mine.agent) {
        const got = await one('agent');
        if (!got) { if (mine.machine) setMade(mine); return; } // the machine's key stays, and is not made again
        mine = { ...mine, address: got.address || mine.address, agent: got.key };
      }
      setMade(mine);
    } finally { setBusy(false); }
  };
  const complete = made && (!made.work || made.machine) && (!made.own || made.agent);
  const both = made?.work && made?.own;
  return html`<${Dialog} title="Connect a computer" close=${close} onSubmit=${start}>
    ${!made ? html`<label class="lab"><span>Its name. Short letters, such as home-server; it is the name of its keys.</span><input class="field" placeholder="home-server" value=${name} onInput=${(e) => set(e.target.value)} /></label>
      ${owner ? html`<p class="dim">What it is for. Both can be on.</p>
      <div class="row"><span class="grow">Kairos may start work here<br /><small>The runner: this computer takes tickets and works on them, under its own Claude sign-in. Its key only takes work.</small></span><${Switch} label="Kairos may start work here" on=${work} set=${setWork} /></div>
      <div class="row"><span class="grow">My own Claude sessions here can use Kairos<br /><small>The Kairos plugin in Claude Code: each session you open here can read and change tickets and documents, as you. It has a key of its own.</small></span><${Switch} label="My own Claude sessions here can use Kairos" on=${own} set=${setOwn} /></div>`
      : html`<p class="dim">My own Claude sessions here can use Kairos: the Kairos plugin in Claude Code, with a key of its own, in the projects you are a member of.</p>`}
      ${trouble && html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>${trouble}</span></p>`}
      <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!id || !(job || plugin) || busy}>${job && plugin ? 'Make the keys' : 'Make the key'}</button></div>`
    : html`<${Made} made=${made} owner=${owner} complete=${complete} both=${both} trouble=${trouble} busy=${busy} close=${close} />`}<//>`;
}

// The keys of a computer, each shown once in the order the command asks for them, then the steps for what was chosen.
function Made({ made, owner, complete, both, trouble, busy, close }) {
  return html`<p class="dim">The keys are shown only now. Paste each one when the command asks for it, and never type one in a command.</p>
    ${made.machine && html`<p class="dim">${made.agent ? 'The machine\'s key. The command asks for it first:' : 'The machine\'s key:'}</p><${Copy} text=${made.machine} />`}
    ${made.agent && html`<p class="dim">${made.machine ? 'The key for Claude Code. The command asks for it second:' : 'The key for Claude Code:'}</p><${Copy} text=${made.agent} />`}
    ${!complete && trouble && html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>The key for Claude Code could not be made: ${trouble}. The key above is kept, and is not made again: make only the one for Claude Code.</span></p>`}
    ${complete && html`<ol class="steps">${made.work && html`<li>Install Kairos.<${Copy} text=${`uv tool install ${KAIROS}`} /></li><li>Join, and say which repositories may be worked on there.<${Copy} text=${`kairos join ${made.address} --repo 'github.com/YOUR-NAME/*'${both ? ' --connect' : ''}`} />${both ? 'It asks for the machine\'s key, then for the key for Claude Code.' : 'It asks for the key.'}</li><li>Start working.<${Copy} text="kairos runner" /></li>`}
      ${made.own && !made.work && html`<li>On a computer that joined:<${Copy} text="kairos connect" />On any other, with uv:<${Copy} text=${`uvx --from ${KAIROS} kairos connect ${made.address}`} />It asks for the key, and adds the Kairos plugin.</li>`}
      ${made.own && html`<li>${owner ? 'In a project\'s folder, start Claude and ask: “Onboard this project to Kairos”.' : 'In the folder of one of your projects, start Claude and ask what is ready to work on.'}</li>`}</ol>`}
    <div class="row"><span class="grow"></span>${complete ? html`<button type="button" class="btn main-act" onClick=${close}>Done</button>` : html`<button type="button" class="btn quiet" onClick=${close}>Close</button><button class="btn main-act" disabled=${busy}>Make the key for Claude Code</button>`}</div>`;
}

// What is set up for this project on each machine, and what is missing, with what to do about it.
function Setup({ project, machines }) {
  const line = (m) => {
    const found = (m.report.setup || {})[project.id];
    if (!m.on) return ['off', 'This machine is off.'];
    if (!found && (m.report.allows || []).includes(project.id)) return ['wait', 'Allowed, not fetched yet. The runner fetches it on its next round.'];
    if (!found && !project.repo_line) return ['off', html`Not worked on here, and no line of <span class="mono">repos</span> can allow it: a runner cannot compare this address with one. Give the repository a plain address, such as <span class="mono">https://github.com/me/thing.git</span>.`];
    if (!found) return ['off', html`Not worked on here. To allow it, add <span class="mono">${project.repo_line}</span> to <span class="mono">repos</span> in <span class="mono">~/.config/kairos/runner.toml</span> on this machine and start the runner again.`];
    if (found.fetch) return ['bad', html`Cannot get the repository: <span class="mono">${found.fetch}</span>`];
    if (found.push) return ['bad', html`Can read but not push, so work done here would stay here. Give this machine a key for the repository's server, or a <span class="mono">[rewrite]</span> in its runner.toml. Git said: <span class="mono">${found.push}</span>`];
    return ['good', 'Ready: fetched, and it can push.'];
  };
  if (!project.repo) return html`<p class="faint">Give the address of the repository; then this page shows which machines can work on it.</p>`;
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">On each machine</h2>${machines.length ? machines.map((m) => html`<div key=${m.id} style="padding:6px 0"><div class="row"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${14} /><b>${m.name}</b><span class="faint">${m.report.runner ? `Kairos ${m.report.runner}` : ''}</span></div>
    ${[line(m)].map(([how, text]) => html`<div class="row" style="align-items:flex-start;padding:3px 0 3px 22px;font-size:12.5px"><${Icon} name=${{ good: 'check', bad: 'triangle-alert', wait: 'clock', off: 'x' }[how]} size=${14} cls=${{ good: 'c-alive', bad: 'c-trouble', wait: 'dim', off: 'faint' }[how]} /><span style="min-width:0;overflow-wrap:anywhere">${text}</span></div>`)}</div>`) : html`<p class="faint">No machine has joined yet.</p>`}</section>`;
}

// What an agent is told: the project's own text, or the one Kairos brings.
function RoleText({ project, one, close }) {
  const [role, set] = useState(null);
  useEffect(() => { call('GET', `projects/${project.id}/roles/${one.id}`).then(set, (problem) => { toast.say(problem.message, 'trouble'); close(); }); }, []);
  const save = async () => { if (await act('PUT', `projects/${project.id}/docs/roles/${one.id}`, { body: role.text, title: `What the ${one.name} is told`, version: role.version })) { toast.say('Saved'); close(); } };
  return html`<${Dialog} title=${`What ${one.name} is told`} close=${close} onSubmit=${save}>${role && html`<p class="dim">${role.version ? `This project's own text, in the document roles/${one.id}.` : role.text ? 'The text Kairos brings. Saved here, it becomes this project\'s own.' : 'It has no text yet, and cannot start without one.'}</p>
    <textarea class="field code" rows="18" aria-label="Role text" value=${role.text} onInput=${(e) => set({ ...role, text: e.target.value })}></textarea>`}
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!role?.text.trim()}>Save the text</button></div><//>`;
}

// A choice of "Runs on" sets the machine, and the agent when it is a place outside the machine.
const placeChoice = (machines, one, value, project) => {
  const [saved, program] = value.split('|');
  const option = runsOn(machines, { project, lead: !hasTickets(one) }).find((o) => o.value === value) || { value, machine: saved, agent: program ?? null };
  const { machine, agent } = chosen(machines, option, { machine: one.machine, agent: one.runs }, project);
  return { machine, runs: agent };
};

// Works with is shown only where there is a real choice between the programs that work on the machine itself, or
// where a saved program is not among them (it stays visible). Nothing is shown for a place outside the machine.
const worksOffered = (machines, one) => {
  const local = worksWith(machines, one.machine);
  return !placeOf(machines, one.machine, one.runs) && (local.length > 1 || (!!one.runs && !local.includes(one.runs)));
};

// Where the project runs: the place of every agent that has none of its own, and of the work that stays on its machine.
function Where({ s, set, machines }) {
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">Where the project runs</h2>
    <p class="dim" style="max-width:70ch;margin-bottom:6px">An agent with no place of its own runs here, as the project does. The orchestrator, a challenge and a session on the Horae always run on a program of their machine, never in a place outside it.</p>
    <label class="lab"><span>Runs on, for the whole project</span>
      <${Places} label="Where the project runs" width="100%" machines=${machines} machine=${s.machine} agent=${s.agent} project=${true} set=${(v) => { const made = placeChoice(machines, { machine: s.machine, runs: s.agent, id: 'project' }, v, true); set({ ...s, machine: made.machine, agent: made.runs }); }} />
      ${farNote(machines, s.machine, s.agent) && html`<small class="dim" style="display:block;margin-top:3px">${farNote(machines, s.machine, s.agent)}</small>`}
      ${worksOffered(machines, { machine: s.machine, runs: s.agent }) && html`<select class="field" style="margin-top:8px" aria-label="Works with, for the project" value=${s.agent} onChange=${(e) => set({ ...s, agent: e.target.value })}>${[...new Set([...worksWith(machines, s.machine), s.agent].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select>`}
    </label></section>`;
}

function Workers({ project, s, set, machines }) {
  const [reading, setReading] = useState(null);
  const projectWords = labelOf(machines, s.machine, s.agent, true);
  const [name, setName] = useState('');
  const id = idOf(name);
  const free = id && ![...s.agents, ...project.team].some((x) => x.id === id);
  const change = (one, fields) => set({ ...s, agents: s.agents.map((x) => (x === one ? { ...x, ...fields } : x)) });
  const add = () => { if (free) { set({ ...s, agents: [...s.agents, { id, name: name.trim(), machine: '', at_once: 0 }] }); setName(''); } };
  return html`<section><p class="dim" style="margin-bottom:6px;max-width:70ch">The orchestrator hands the tickets to the others and takes none itself. Every other session is one run of one agent on one ticket. Model: a name Claude Code knows, such as sonnet or opus; empty is what that machine uses.</p>
    <div class="wide"><table class="table mid"><thead><tr><th>Name</th><th>Runs on</th><th>Works with</th><th>At once</th><th>Model</th><th></th><th></th></tr></thead><tbody>${s.agents.map((one) => html`<tr key=${one.id}>
      <td><input class="field" style="width:150px" aria-label=${`Name of ${one.id}`} value=${one.name} onInput=${(e) => change(one, { name: e.target.value })} /></td>
      <td><${Places} label=${`Where ${one.name} runs`} width="200px" machines=${machines} machine=${one.machine} agent=${one.runs} lead=${!hasTickets(one)} projectWords=${projectWords} set=${(value) => change(one, placeChoice(machines, one, value, false))} />
        ${farNote(machines, one.machine, one.runs) && html`<small class="dim" style="display:block;max-width:34ch;margin-top:3px">${farNote(machines, one.machine, one.runs)}</small>`}</td>
      <td>${worksOffered(machines, one) && html`<select class="field" style="width:130px" aria-label=${`Coding agent of ${one.name}`} value=${one.runs || ''} onChange=${(e) => change(one, { runs: e.target.value })}><option value="">As the project</option>${[...new Set([...worksWith(machines, one.machine), one.runs].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select>`}</td>
      <td>${hasTickets(one) && html`<input class="field" type="number" min="0" style="width:76px" placeholder="Any" aria-label=${`How many ${one.name} does at once`} value=${one.at_once || ''} onInput=${(e) => change(one, { at_once: Number(e.target.value) })} />`}</td>
      <td><input class="field mono" style="width:120px" placeholder="The machine's" aria-label=${`Model of ${one.name}`} value=${one.model || ''} onInput=${(e) => change(one, { model: e.target.value.trim() })} /></td>
      <td><button type="button" class="btn quiet" onClick=${() => setReading(one)}>Role text</button></td>
      <td>${hasTickets(one) && html`<button type="button" class="tool" aria-label=${`Remove ${one.name}`} title="Remove" onClick=${() => set({ ...s, agents: s.agents.filter((x) => x !== one) })}><${Icon} name="x" size=${14} /></button>`}</td></tr>`)}</tbody></table></div>
    <div class="row" style="margin-top:8px"><input class="field" style="width:220px" aria-label="Name of a new worker" placeholder="Another worker, such as Translator" value=${name} onInput=${(e) => setName(e.target.value)} /><button type="button" class="btn" disabled=${!free} onClick=${add}><${Icon} name="plus" size=${14} />Add a worker</button></div>
    ${reading && html`<${RoleText} project=${project} one=${reading} close=${() => setReading(null)} />`}</section>`;
}

const Worker = ({ label, value, agents, set }) => html`<select class="field" style="width:130px" aria-label=${label} value=${value || ''} onChange=${(e) => set(e.target.value)}><option value="">Nobody</option>${agents.filter(hasTickets).map((one) => html`<option value=${one.id}>${one.name}</option>`)}${value && !agents.some((one) => one.id === value) && html`<option value=${value}>${value}</option>`}</select>`;

// A select of places: the choices, with a choice that is saved but not offered now kept in the list.
const Places = ({ label, machines, machine, agent, project, lead, projectWords, set, width }) => {
  const options = runsOn(machines, { project, lead, projectWords });
  const value = valueOf(machines, machine, agent);
  if (!options.some((o) => o.value === value)) options.push({ value, label: labelOf(machines, machine, agent, project) });
  return html`<select class="field" style="width:${width}" aria-label=${label} value=${value} onChange=${(e) => set(e.target.value)}>${options.map((o) => html`<option value=${o.value}>${o.label}</option>`)}</select>`;
};

// The two ceilings stay as they were typed until Save, also empty or halfway a number. The hub says what they must be.
const number = (typed) => (typed === '' ? '' : Number(typed));

const PARTS = [['', 'Project'], ['agents', 'Agents'], ['flow', 'Flow'], ['pages', 'Pages']];

export function ProjectSettings({ project, overview, refresh, part }) {
  const [s, set] = useState(project.settings);
  const [about, setAbout] = useState(project.about);
  const [repo, setRepo] = useState(project.repo);
  const [busy, setBusy] = useState(false);
  useEffect(() => { set(project.settings); setAbout(project.about); setRepo(project.repo); }, [project.id]);
  const put = (name) => (e) => set({ ...s, [name]: e.target.value });
  const limit = (state, n) => { const at_most = { ...s.at_most }; if (n) at_most[state] = Number(n); else delete at_most[state]; set({ ...s, at_most }); };
  const worker = (state, role) => { const workers = { ...s.workers }; if (role) workers[state] = role; else delete workers[state]; set({ ...s, workers }); };
  const save = async () => {
    setBusy(true);
    const kept = await act('PATCH', `projects/${project.id}`, { about, repo, settings: { ...s, builder_starts_per_ticket: number(s.builder_starts_per_ticket), sessions_per_day: number(s.sessions_per_day), reserve: number(s.reserve) || 0, schedule_lines: number(s.schedule_lines) || 0, schedule_dollars: number(s.schedule_dollars) || 0 } });
    if (kept) {
      const took = kept.repo !== repo;
      setRepo(kept.repo);
      toast.say(took ? 'Saved, without the sign-in that stood in an address. End it at the repository\'s server.' : 'Saved', took ? 'trouble' : '');
    }
    refresh(); setBusy(false);
  };
  const at = PARTS.some(([id]) => id === part) ? part : '';
  return html`<div class="head"><${Strip} label="Settings" open=${at}>${PARTS.map(([id, title]) => html`<a key=${id} class="tab ${at === id ? 'on' : ''}" aria-current=${at === id ? 'page' : undefined} href=${`/p/${project.id}/settings${id && `/${id}`}`}>${title}</a>`)}<//>${at !== 'pages' && html`<button class="btn main-act" disabled=${busy} onClick=${save}>Save</button>`}</div><div class="scroll"><div class="page"><div class="form ${['agents', 'flow'].includes(at) ? 'roomy' : ''}">
    ${at === 'pages' && html`<${Pages} project=${project} />`}
    ${at === '' && html`    <label class="lab"><span>What it is</span><input class="field" value=${about} onInput=${(e) => setAbout(e.target.value)} /></label>
    <div class="pair"><label class="lab"><span>Address of its repository</span><input class="field mono" value=${repo} onInput=${(e) => setRepo(e.target.value)} /></label><label class="lab"><span>Main branch</span><input class="field mono" value=${s.branch} onInput=${put('branch')} /></label></div>
    <${Setup} project=${project} machines=${overview.machines} />
    <label class="lab"><span>What a session may do without asking</span><select class="field" value=${s.permission_mode} onChange=${put('permission_mode')}><option value="auto">Claude judges each step, and asks when unsure</option><option value="acceptEdits">Change files; ask for the rest</option><option value="manual">Ask for everything</option><option value="dontAsk">Only what is allowed; never ask</option><option value="plan">Plan only</option></select></label>
    <label class="lab"><span>Getting a fresh copy ready to work in</span><input class="field mono" placeholder="make setup" value=${s.setup} onInput=${put('setup')} /></label>
    <label class="lab"><span>The project's check, run before a ticket is called built</span><input class="field mono" placeholder="make check" value=${s.check} onInput=${put('check')} /></label>
    <label class="lab"><span>How finished work reaches the main branch</span><textarea class="field" rows="3" value=${s.land} onInput=${put('land')}></textarea></label>`}
    ${at === 'agents' && html`    <${Where} s=${s} set=${set} machines=${overview.machines} />
    <${Workers} project=${project} s=${s} set=${set} machines=${overview.machines} />
    <${Schedule} project=${project} agents=${s.agents} settings=${s} machines=${overview.machines} Brief=${RoleText} />`}
    ${at === 'flow' && html`    <div class="row" style="padding:10px 0"><span class="grow"><b>Kairos hands out the work</b><br /><span class="dim">A free place goes to the ticket nearest to done, a review before a new build, then by priority. The orchestrator hears of new tickets, failures and what people did. Every limit holds.</span></span><${Switch} label="Kairos hands out the work" on=${s.coordinator} set=${(coordinator) => set({ ...s, coordinator })} /></div>
    <section><h2 style="font-size:13px;margin-bottom:6px">States</h2><div class="wide"><table class="table mid"><thead><tr><th>State</th><th>Column</th><th>At most</th><th>Who works on it</th></tr></thead><tbody>${s.states.map((x) => html`<tr key=${x.id}><td style="font-weight:500">${x.title}</td><td class="dim">${{ backlog: 'Backlog', active: 'In progress', closed: 'Closed' }[x.column]}</td><td><input class="field" type="number" min="0" style="width:76px" aria-label=${`At most in ${x.title}`} placeholder="Any" value=${s.at_most[x.id] ?? ''} onInput=${(e) => limit(x.id, e.target.value)} /></td><td><${Worker} label=${`Who works on ${x.title}`} agents=${s.agents} value=${s.workers[x.id]} set=${(role) => worker(x.id, role)} /></td></tr>`)}</tbody></table></div></section>
    <div class="pair"><label class="lab"><span>Most builder starts on one ticket. A builder woken up by a message counts too; a review or a landing does not</span><input class="field" type="number" min="1" value=${s.builder_starts_per_ticket} onInput=${(e) => set({ ...s, builder_starts_per_ticket: e.target.value })} /></label>
      <label class="lab"><span>Most sessions in 24 hours, the orchestrator's too</span><input class="field" type="number" min="1" value=${s.sessions_per_day} onInput=${(e) => set({ ...s, sessions_per_day: e.target.value })} /></label></div>
    <p class="dim" style="max-width:70ch">A ticket at its most asks you on the board: Go on gives it as many builder starts again, on that ticket alone; Stop leaves it where it stands, with its work, until you or the orchestrator take it up.</p>
    <div class="pair"><label class="lab"><span>Reserve kept on the Claude plan, in percent of the weekly window (all models), the one Claude Code is seen to report. The five-hour window holds only once Claude Code reports it; a window it does not report holds nothing. The reserve shrinks to nothing at the reset. Nothing starts by itself or by the orchestrator while less is left. 0 is off</span><input class="field" type="number" min="0" max="100" value=${s.reserve} onInput=${(e) => set({ ...s, reserve: e.target.value })} /></label></div>${project.reserve_gap && html`<p class="c-bronze">${project.reserve_gap}</p>`}
    <div class="pair"><label class="lab"><span>Lines the orchestrator and your own sessions may keep on the schedule. 0: only you change it</span><input class="field" type="number" min="0" max="1000" value=${s.schedule_lines} onInput=${(e) => set({ ...s, schedule_lines: e.target.value })} /></label>
      <label class="lab"><span>The most those lines may cost together, in whole dollars a day</span><input class="field" type="number" min="0" max="1000" value=${s.schedule_dollars} onInput=${(e) => set({ ...s, schedule_dollars: e.target.value })} /></label></div>`}
  </div></div></div>`;
}
