// Settings: of the factory (look, machines, keys) and of one project (states, limits, who works).
import { html, useState, useEffect, Icon, MACHINE, useData, act, call, ago, Copy, Dialog, Switch, toast, atWork, mayRule } from './lib.js';
import { newest, changed } from './mine.js';
import { Machines } from './machines.js';
import { Schedule } from './schedule.js';
import { Pages } from './screens.js';
import { NewKey } from './connect.js';
import { programs, outsidePlaces, offersOf, noEffortIn, outsideWords } from './places.js';
import { SUPPORTED, turnOn, turnOff } from './push.js';
import { FlowSetup } from './flow.js';
import { BranchesWithout } from './branches.js';
import { Subpages } from './menu.js';

// What the notices switch says, by what this browser allows.
const NOTICE = {
  none: 'This browser cannot send them. On an iPhone, add Kairos to the Home Screen and open it from there.',
  denied: 'This browser blocks them. Allow notifications for this site first.',
  default: 'Works also when Kairos is closed. On an iPhone, open Kairos from the Home Screen and turn it on there.',
  granted: 'Works also when Kairos is closed. On an iPhone, open Kairos from the Home Screen and turn it on there.',
};

export const idOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');
const hasTickets = (one) => one.id !== 'orchestrator';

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

// How many sessions work at once in a place outside the machines, through all machines
// together. Shown once a machine that is on offers such a place. Saved when the number is changed.
function OutsidePlaces({ machines, places }) {
  const where = outsidePlaces(machines);
  const [n, setN] = useState(places);
  useEffect(() => setN(places), [places]);
  if (!where.length) return null;
  // An emptied field is no number: the one that is kept stands again. Read as 0, nothing would go there.
  const save = async (typed) => { const value = Number(typed); if (typed === '') setN(places); else if (Number.isInteger(value) && value !== places && await act('PUT', 'outside-places', { places: value })) toast.say('Saved'); };
  return html`<div class="row outside-places" style="margin-top:12px;max-width:70ch"><label class="grow" for="outside-places">Sessions at once in ${where.join(', ')}<br /><small class="dim">A worker you let work there goes there first. A machine takes what needs it, and what does not fit there. A ticket with the need <code>machine</code> stays on a machine: its workers must ask you something.</small></label><input id="outside-places" class="field" type="number" min="0" max="100" step="1" style="width:80px" value=${n} onInput=${(e) => setN(e.target.value)} onChange=${(e) => save(e.target.value)} /></div>`;
}

// What ending a key does, asked before it ends.
const ending = (k) => k.kind !== 'owner' ? `End the key for ${k.name}? Whatever uses it stops working at once.`
  : k.here ? `End the key ${k.name}? This browser is signed in with it. To sign in again you need another key of yours.`
  : `End your key ${k.name}? It no longer signs in, and every browser signed in with it is out at once.`;

export function Settings({ overview, look, setLook }) {
  const { owner, name } = overview.me;
  const outside = outsideWords(overview.sessions.filter((s) => atWork(s, overview.machines)), overview.outside_places).trim();
  const { data: keys, again } = useData('keys', '', ['machines', 'keys', 'people']);
  const makes = owner || overview.projects.some((p) => p.role === 'member');
  const [making, setMaking] = useState(false);
  const [note, setNote] = useState(SUPPORTED ? Notification.permission : 'none');
  // Turns this device's notices on or off. Turning on asks the browser's permission first.
  const switchOn = async (on) => {
    try {
      if (on) { const said = await turnOn(); setNote(said); setLook({ ...look, notify: said === 'granted' }); }
      else { await turnOff(); setLook({ ...look, notify: false }); }
    } catch (problem) { toast.say(problem.message, 'trouble'); }
  };
  const connect = makes && html`<button class="btn main-act" onClick=${() => setMaking(true)}><${Icon} name="plus" size=${14} />Connect a computer</button>`;
  return html`<${Subpages} label="Settings" groups=${settingsOf(overview.projects)} tools=${connect}><div class="scroll"><div class="page">
    <section class="sec"><h2>Look</h2><div class="form">
      <div class="row"><span class="grow">Light instead of dark</span><${Switch} label="Light" on=${look.theme === 'light'} set=${(on) => setLook({ ...look, theme: on ? 'light' : 'dark' })} /></div>
      <div class="row"><span class="grow">Talk on the left instead of the right</span><${Switch} label="Talk on the left" on=${look.right} set=${(right) => setLook({ ...look, right })} /></div>
      ${owner && html`<div class="row"><span class="grow">Tell me on this device when a question or a permission holds up work, of every question of an orchestrator, and once when a project has stood still for half an hour. Nothing else is sent.<br /><small>${NOTICE[note]}</small></span>${note !== 'none' && html`<${Switch} label="Notices" on=${look.notify && note === 'granted'} set=${switchOn} />`}</div>`}</div></section>
    ${!owner && html`<section class="sec"><h2>You</h2><p class="dim">You are here as ${name}. That name stands under what you do.</p><p style="margin-top:12px"><a class="btn" href="/cdn-cgi/access/logout" target="_self"><${Icon} name="log-out" size=${14} />Sign out</a></p></section>`}
    ${owner && html`<${People} projects=${overview.projects} />`}
    ${(owner || overview.machines.length > 0) && html`<section class="sec"><h2>Machines</h2>
      ${overview.machines.length ? html`<${Machines} machines=${overview.machines} plans=${overview.plans} kairos=${owner && overview.version} />` : html`<p class="dim">Work happens on your own machines, under your own Claude sign-in. Each one calls the factory; the factory never calls a machine.</p>`}
      ${outside && html`<p class="dim" style="margin-top:12px">${outside}</p>`}
      ${owner && html`<${OutsidePlaces} machines=${overview.machines} places=${overview.outside_places} />`}
      ${owner && overview.version && html`<p class="faint" style="margin-top:12px">The factory runs Kairos ${overview.version}. A machine with another version gets work too, as long as the two understand each other. When they do not, the machine says so here, with what to do.</p>`}</section>`}
    ${makes && html`<section class="sec"><h2>Claude Code</h2><p class="dim" style="max-width:70ch">With the Kairos plugin, every Claude session you open yourself can read and change tickets and documents too${owner ? ', and can bring a new project in' : ', in the projects you are a member of. It shows here under your name'}.</p>
      <p class="dim" style="max-width:70ch;margin-top:8px">The plugin does not renew itself. To bring the newest to a machine that has it, run this there, and then open its Claude sessions again. It needs no key.</p><${Copy} text="claude plugin marketplace update kairos && claude plugin update kairos@kairos" /></section>`}
    ${(makes || keys?.length > 0) && html`<section class="sec"><h2>Keys</h2>${!keys?.length ? html`<p class="dim">You have no keys.</p>` : html`<div class="wide"><table class="table mid"><thead><tr><th>For</th>${owner && html`<th>Whose</th>`}<th>Kind</th><th>Made</th><th>Last used</th><th></th></tr></thead><tbody>${keys.map((k) => html`<tr key=${k.id}><td>${k.name}${k.here && html` <span class="chip">This browser</span>`}</td>${owner && html`<td>${k.whose || 'Yours'}</td>`}<td class="dim">${{ owner: 'You', machine: 'Machine', agent: 'Claude Code' }[k.kind]}${k.project ? `, ${k.project} only` : ''}</td><td class="dim">${ago(k.created)}</td><td class="dim">${k.used ? ago(k.used) : 'Never'}</td><td style="text-align:right">${k.kind === 'owner' && keys.filter((one) => one.kind === 'owner').length < 2 ? html`<span class="dim">Your only key to sign in</span>` : html`<button class="btn quiet stop" onClick=${async () => { if (confirm(ending(k))) { await act('DELETE', `keys/${k.id}`); again(); } }}>End</button>`}</td></tr>`)}</tbody></table></div>`}
      ${owner && html`<p style="margin-top:18px"><button class="btn" onClick=${async () => { await act('POST', 'sign-out'); location.assign('/'); }}><${Icon} name="log-out" size=${14} />Sign out on this device</button></p>`}</section>`}
  </div></div><//>${making && html`<${NewKey} owner=${owner} close=${() => { setMaking(false); again(); }} />`}`;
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
  return html`<section><h2 style="margin-bottom:6px">On each machine</h2>${machines.length ? machines.map((m) => html`<div key=${m.id} style="padding:6px 0"><div class="row"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${14} /><b>${m.name}</b><span class="faint">${m.report.runner ? `Kairos ${m.report.runner}` : ''}</span></div>
    ${[line(m)].map(([how, text]) => html`<div class="row" style="align-items:flex-start;padding:3px 0 3px 22px;"><${Icon} name=${{ good: 'check', bad: 'triangle-alert', wait: 'clock', off: 'x' }[how]} size=${14} cls=${{ good: 'c-alive', bad: 'c-trouble', wait: 'dim', off: 'faint' }[how]} /><span style="min-width:0;overflow-wrap:anywhere">${text}</span></div>`)}</div>`) : html`<p class="faint">No machine has joined yet.</p>`}</section>`;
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

// Works with: the programs the machines offer, for the project or for one worker. Shown where there is a choice.
const worksOffered = (machines, runs) => {
  const all = programs(machines);
  return all.length > 1 || (!!runs && !all.includes(runs));
};

// The coding agent of the project: the default for every worker that names none. Where it runs is Kairos's choice.
function Program({ s, set, machines }) {
  if (!worksOffered(machines, s.agent)) return null;
  return html`<section><h2 style="margin-bottom:6px">Coding agent</h2>
    <p class="dim" style="max-width:70ch;margin-bottom:6px">The coding agent of the project, for each worker that names none. Kairos picks the machine it runs on, and says why on each ticket.</p>
    <select class="field" style="width:200px" aria-label="Coding agent, for the project" value=${s.agent} onChange=${(e) => set({ ...s, agent: e.target.value })}>${[...new Set([...programs(machines), s.agent].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select>
  </section>`;
}

// A menu of one agent: nothing chosen, what is offered, and a value set already that is not offered, as it is.
const Choice = ({ label, none, offered, kept, value, set }) => html`<select class="field" style="width:200px" aria-label=${label} value=${value || ''} onChange=${(e) => set(e.target.value)}><option value="">${none}</option>${offered.map(([id, name]) => html`<option key=${id} value=${id}>${name}</option>`)}${[...new Set([kept, value])].filter((x) => x && !offered.some(([id]) => id === x)).map((x) => html`<option key=${x} value=${x}>${x}</option>`)}</select>`;

function Workers({ project, s, set, machines }) {
  const [reading, setReading] = useState(null);
  const [name, setName] = useState('');
  const id = idOf(name);
  const free = id && ![...s.agents, ...project.team].some((x) => x.id === id);
  const change = (one, fields) => set({ ...s, agents: s.agents.map((x) => (x === one ? { ...x, ...fields } : x)) });
  const add = () => { if (free) { set({ ...s, agents: [...s.agents, { id, name: name.trim(), at_once: 0 }] }); setName(''); } };
  // The place outside a machine, as the runners say it is called: the factory names none.
  const outside = machines.flatMap((m) => Object.values(m.report?.where || {}).filter((w) => w.far).map((w) => w.place))[0] || 'a place outside the machine';
  // What an empty Model comes to, per machine that says so.
  const models = machines.filter((m) => m.report?.agents).map((m) => `${m.report.model === '' ? 'none chosen, so Claude Code decides' : m.report.model || 'not reported'} on ${m.name}`).join(', ');
  const flat = noEffortIn(machines);
  // As the hub has it: what was set stays in its menu until another choice is saved.
  const before = (one) => project.settings.agents.find((x) => x.id === one.id) || {};
  return html`<section><p class="dim" style="margin-bottom:6px;max-width:70ch">The orchestrator hands the tickets to the others and takes none itself. Every other session is one run of one agent on one ticket.</p>
    <p class="dim" style="margin-bottom:6px;max-width:70ch">The machine's own choice is the model chosen in Claude Code on the machine it runs on${models ? `: ${models}` : ''}. Effort is how hard an agent thinks.${flat.length > 0 && ` ${flat.join(' and ')} takes no effort from here: a session there works with its own default.`} A change counts for the next session that starts.</p>
    <div class="wide"><table class="table mid"><thead><tr><th>Name</th><th>Works with</th><th>At once</th><th>Model and effort</th><th>Outside the machine</th><th></th><th></th></tr></thead><tbody>${s.agents.map((one) => html`<tr key=${one.id}>
      <td><input class="field" style="width:150px" aria-label=${`Name of ${one.id}`} value=${one.name} onInput=${(e) => change(one, { name: e.target.value })} /></td>
      <td>${worksOffered(machines, one.runs) && html`<select class="field" style="width:130px" aria-label=${`Coding agent of ${one.name}`} value=${one.runs || ''} onChange=${(e) => change(one, { runs: e.target.value })}><option value="">As the project</option>${[...new Set([...programs(machines), one.runs].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select>`}</td>
      <td>${hasTickets(one) && html`<input class="field" type="number" min="0" style="width:76px" placeholder="Any" aria-label=${`How many ${one.name} does at once`} value=${one.at_once || ''} onInput=${(e) => change(one, { at_once: Number(e.target.value) })} />`}</td>
      <td><div style="display:grid;gap:6px"><${Choice} label=${`Model of ${one.name}`} none="The machine's own choice" offered=${offersOf(machines, one.runs || s.agent).models} kept=${before(one).model} value=${one.model} set=${(model) => change(one, { model })} />
        <${Choice} label=${`Effort of ${one.name}`} none="The agent's own default" offered=${offersOf(machines, one.runs || s.agent).efforts.map((x) => [x, x])} kept=${before(one).effort} value=${one.effort} set=${(effort) => change(one, { effort })} /></div></td>
      <td>${hasTickets(one) && html`<label class="row" style="gap:6px"><input type="checkbox" style="flex:none" aria-label=${`${one.name} may also work outside its machine`} checked=${!!one.cloud} onChange=${(e) => change(one, { cloud: e.target.checked })} /><span>May also work in ${outside}: it goes there first, while there is a place</span></label>`}</td>
      <td><button type="button" class="btn quiet" onClick=${() => setReading(one)}>Role text</button></td>
      <td>${hasTickets(one) && html`<button type="button" class="tool" aria-label=${`Remove ${one.name}`} title="Remove" onClick=${() => set({ ...s, agents: s.agents.filter((x) => x !== one) })}><${Icon} name="x" size=${14} /></button>`}</td></tr>`)}</tbody></table></div>
    <div class="row" style="margin-top:8px"><input class="field" style="width:220px" aria-label="Name of a new worker" placeholder="Another worker, such as Translator" value=${name} onInput=${(e) => setName(e.target.value)} /><button type="button" class="btn" disabled=${!free} onClick=${add}><${Icon} name="plus" size=${14} />Add a worker</button></div>
    ${reading && html`<${RoleText} project=${project} one=${reading} close=${() => setReading(null)} />`}</section>`;
}

const Worker = ({ label, value, agents, set }) => html`<select class="field" style="width:130px" aria-label=${label} value=${value || ''} onChange=${(e) => set(e.target.value)}><option value="">Nobody</option>${agents.filter(hasTickets).map((one) => html`<option value=${one.id}>${one.name}</option>`)}${value && !agents.some((one) => one.id === value) && html`<option value=${value}>${value}</option>`}</select>`;

// The two ceilings stay as they were typed until Save, also empty or halfway a number. The hub says what they must be.
const number = (typed) => (typed === '' ? '' : Number(typed));

// The list of all settings: those of every project, then the parts of the one that is open, then the other projects.
function settingsOf(projects, project, part) {
  const others = projects.filter((p) => mayRule(p) && p.id !== project?.id).map((p) => ({ id: p.id, title: p.name, to: `/p/${p.id}/settings` }));
  return [
    { items: [{ id: '', title: 'All projects', to: '/settings', on: !project }] },
    ...(project ? [{ title: project.name, items: PARTS.map(([id, title]) => ({ id: `part ${id}`, title, on: id === part, to: `/p/${project.id}/settings${id && `/${id}`}` })) }] : []),
    ...(others.length ? [{ title: project ? 'Other projects' : 'One project', items: others }] : []),
  ];
}

const PARTS = [['', 'Project'], ['agents', 'Agents'], ['flow', 'Flow'], ['schedule', 'Schedule'], ['pages', 'Pages']];

export function ProjectSettings({ project, overview, refresh, part }) {
  // `from`: as the hub has it. `mine`: the same with what was changed on this page and not saved yet.
  const theirs = { about: project.about, repo: project.repo, settings: project.settings };
  const [{ from, mine }, keep] = useState({ from: theirs, mine: theirs });
  const { about, repo, settings: s } = mine;
  const change = (fields) => keep((old) => ({ ...old, mine: { ...old.mine, ...fields } }));
  const set = (settings) => change({ settings });
  const [busy, setBusy] = useState(false);
  // What was changed elsewhere shows here too, and is never sent back as it was before.
  useEffect(() => keep((old) => ({ from: theirs, mine: newest(old.from, old.mine, theirs) })), [JSON.stringify(theirs)]);
  const put = (name) => (e) => set({ ...s, [name]: e.target.value });
  const limit = (state, n) => { const at_most = { ...s.at_most }; if (n) at_most[state] = Number(n); else delete at_most[state]; set({ ...s, at_most }); };
  const worker = (state, role) => set({ ...s, workers: { ...s.workers, [state]: role } });
  const save = async () => {
    const settings = changed(from.settings, { ...s, builder_starts_per_ticket: number(s.builder_starts_per_ticket), sessions_per_day: number(s.sessions_per_day), reserve: number(s.reserve) || 0, schedule_lines: number(s.schedule_lines) || 0, schedule_dollars: number(s.schedule_dollars) || 0 });
    const body = { ...changed({ about: from.about, repo: from.repo }, { about, repo }), ...(Object.keys(settings).length ? { settings } : {}) };
    if (!Object.keys(body).length) { toast.say('Nothing was changed here'); return; }
    setBusy(true);
    const kept = await act('PATCH', `projects/${project.id}`, body);
    if (kept) {
      const took = kept.repo !== repo;
      const now = { about: kept.about, repo: kept.repo, settings: kept.settings };
      keep((old) => ({ from: now, mine: newest(mine, old.mine, now) })); // what was typed while it was saved stays
      toast.say(took ? 'Saved, without the sign-in that stood in an address. End it at the repository\'s server.' : 'Saved', took ? 'trouble' : '');
    }
    refresh(); setBusy(false);
  };
  const at = PARTS.some(([id]) => id === part) ? part : '';
  const saves = !['schedule', 'pages'].includes(at) && html`<button class="btn main-act" disabled=${busy} onClick=${save}>Save</button>`;
  return html`<${Subpages} label="Settings" groups=${settingsOf(overview.projects, project, at)} tools=${saves}><div class="scroll"><div class="page"><div class="form ${['agents', 'flow', 'schedule'].includes(at) ? 'roomy' : ''}">
    ${at === 'pages' && html`<${Pages} project=${project} />`}
    ${at === '' && html`    <label class="lab"><span>What it is</span><input class="field" value=${about} onInput=${(e) => change({ about: e.target.value })} /></label>
    <div class="pair"><label class="lab"><span>Address of its repository</span><input class="field mono" value=${repo} onInput=${(e) => change({ repo: e.target.value })} /></label><label class="lab"><span>Main branch</span><input class="field mono" value=${s.branch} onInput=${put('branch')} /></label></div>
    <${Setup} project=${project} machines=${overview.machines} />
    <label class="lab"><span>What a session may do without asking</span><select class="field" value=${s.permission_mode} onChange=${put('permission_mode')}><option value="auto">Claude judges each step, and asks when unsure</option><option value="acceptEdits">Change files; ask for the rest</option><option value="manual">Ask for everything</option><option value="dontAsk">Only what is allowed; never ask</option><option value="plan">Plan only</option></select></label>
    <label class="lab"><span>Getting a fresh copy ready to work in</span><input class="field mono" placeholder="make setup" value=${s.setup} onInput=${put('setup')} /></label>
    <label class="lab"><span>The project's check, run before a ticket is called built</span><input class="field mono" placeholder="make check" value=${s.check} onInput=${put('check')} /></label>
    <label class="lab"><span>How finished work reaches the main branch</span><textarea class="field" rows="3" value=${s.land} onInput=${put('land')}></textarea></label>
    <${BranchesWithout} project=${project} machines=${overview.machines} shown=${part === 'branches'} />`}
    ${at === 'agents' && html`    <${Program} s=${s} set=${set} machines=${overview.machines} />
    <${Workers} project=${project} s=${s} set=${set} machines=${overview.machines} />`}
    ${at === 'schedule' && html`<${Schedule} project=${project} agents=${s.agents} Brief=${RoleText} />`}
    ${at === 'flow' && html`    <div class="row" style="padding:10px 0"><span class="grow"><b>Kairos hands out the work</b><br /><span class="dim">A free place goes to the ticket nearest to done, a review before a new build, then by priority. The orchestrator hears of new tickets, failures and what people did. Every limit holds.</span></span><${Switch} label="Kairos hands out the work" on=${s.coordinator} set=${(coordinator) => set({ ...s, coordinator })} /></div>
    <${FlowSetup} project=${project} s=${s} set=${set} agents=${s.agents.filter(hasTickets)} />
    <section><h2 style="margin-bottom:6px">States</h2><div class="wide"><table class="table mid"><thead><tr><th>State</th><th>Column</th><th>At most</th><th>Who works on it</th></tr></thead><tbody>${s.states.map((x) => html`<tr key=${x.id}><td style="font-weight:500">${x.title}</td><td class="dim">${{ backlog: 'Backlog', active: 'In progress', closed: 'Closed' }[x.column]}</td><td><input class="field" type="number" min="0" style="width:76px" aria-label=${`At most in ${x.title}`} placeholder="Any" value=${s.at_most[x.id] ?? ''} onInput=${(e) => limit(x.id, e.target.value)} /></td><td><${Worker} label=${`Who works on ${x.title}`} agents=${s.agents} value=${s.workers[x.id]} set=${(role) => worker(x.id, role)} /></td></tr>`)}</tbody></table></div></section>
    <div class="pair"><label class="lab"><span>Most builder starts on one ticket. A builder woken up by a message counts too; a review or a landing does not</span><input class="field" type="number" min="1" value=${s.builder_starts_per_ticket} onInput=${(e) => set({ ...s, builder_starts_per_ticket: e.target.value })} /></label>
      <label class="lab"><span>Most sessions in 24 hours, the orchestrator's too</span><input class="field" type="number" min="1" value=${s.sessions_per_day} onInput=${(e) => set({ ...s, sessions_per_day: e.target.value })} /></label></div>
    <p class="dim" style="max-width:70ch">A ticket at its most asks you on the board: Go on gives it as many builder starts again, on that ticket alone; Stop leaves it where it stands, with its work, until you or the orchestrator take it up.</p>
    <div class="pair"><label class="lab"><span>Reserve kept on the Claude plan, in percent of the weekly window (all models), the one Claude Code is seen to report. The five-hour window holds only once Claude Code reports it; a window it does not report holds nothing. The reserve shrinks to nothing at the reset. Nothing starts by itself or by the orchestrator while less is left. 0 is off</span><input class="field" type="number" min="0" max="100" value=${s.reserve} onInput=${(e) => set({ ...s, reserve: e.target.value })} /></label></div>${project.reserve_gap && html`<p class="c-bronze">${project.reserve_gap}</p>`}
    <div class="pair"><label class="lab"><span>Lines the orchestrator and your own sessions may keep on the schedule. 0: only you change it</span><input class="field" type="number" min="0" max="1000" value=${s.schedule_lines} onInput=${(e) => set({ ...s, schedule_lines: e.target.value })} /></label>
      <label class="lab"><span>The most those lines may cost together, in whole dollars a day</span><input class="field" type="number" min="0" max="1000" value=${s.schedule_dollars} onInput=${(e) => set({ ...s, schedule_dollars: e.target.value })} /></label></div>`}
  </div></div></div><//>`;
}
