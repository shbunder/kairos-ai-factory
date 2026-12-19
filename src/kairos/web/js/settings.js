// Settings: of the factory (look, machines, keys) and of one project (states, limits, who works).
import { html, Strip, useState, useEffect, Icon, MACHINE, useData, act, call, ago, Copy, Dialog, Switch, toast, whatShows } from './lib.js';
import { Machine } from './home.js';
import { Schedule } from './schedule.js';
import { Face } from './crew.js';
import { Pages } from './screens.js';
import { isLead, idOf } from './leadsetup.js';

const KAIROS = 'git+https://github.com/shbunder/kairos-ai-factory';

// Who the owner let in, and to which projects.
const ROLES = [['', 'Not in it'], ['member', 'Member'], ['guest', 'Guest']];

function People({ projects }) {
  const { data, again } = useData('people', '', ['people']);
  const [inviting, setInviting] = useState(false);
  if (!data) return null;
  const put = async (one, project, role) => { await act('PUT', `people/${one.id}/projects/${project.id}`, { role }); again(); };
  return html`<section class="sec"><h2>People<span class="grow"></span><button class="btn" onClick=${() => setInviting(true)}><${Icon} name="plus" size=${14} />Invite somebody</button></h2>
    <p class="dim" style="max-width:70ch">A member writes and accepts tickets and documents, answers questions and speaks to sessions at work, in the projects you add them to. A member can also make keys of their own for Claude Code, which do no more than they may; you see and can end them below. A guest reads and comments. Limits, settings, machines and who is here stay yours. Where you let sessions start by themselves or the orchestrator coordinate, a member's ticket is worked on like yours. A member cannot press Start yet: Kairos does not know which machines are there for them too.</p>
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
  const [making, setMaking] = useState(null);
  const [note, setNote] = useState(typeof Notification === 'undefined' ? 'none' : Notification.permission);
  return html`<div class="head"><h1>Settings</h1></div><div class="scroll"><div class="page">
    <section class="sec" style="margin-top:0"><h2>Look</h2><div class="form">
      <div class="row"><span class="grow">Light instead of dark</span><${Switch} label="Light" on=${look.theme === 'light'} set=${(on) => setLook({ ...look, theme: on ? 'light' : 'dark' })} /></div>
      <div class="row"><span class="grow">Pages on the right, conversation on the left</span><${Switch} label="Pages on the right" on=${look.right} set=${(right) => setLook({ ...look, right })} /></div>
      ${note !== 'none' && html`<div class="row"><span class="grow">Tell me on this device when something waits for me<br /><small>${note === 'denied' ? 'This browser blocks it. Allow notifications for this site first.' : 'Works while Kairos is open, also in the background.'}</small></span><${Switch} label="Notifications" on=${look.notify && note === 'granted'} set=${async (on) => { if (on && note !== 'granted') setNote(await Notification.requestPermission()); setLook({ ...look, notify: on }); }} /></div>`}</div></section>
    ${!owner && html`<section class="sec"><h2>You</h2><p class="dim">You are here as ${name}. That name stands under what you do.</p><p style="margin-top:12px"><a class="btn" href="/cdn-cgi/access/logout" target="_self"><${Icon} name="log-out" size=${14} />Sign out</a></p></section>`}
    ${owner && html`<${People} projects=${overview.projects} />
    <section class="sec"><h2>Machines<span class="grow"></span><button class="btn" onClick=${() => setMaking('machine')}><${Icon} name="plus" size=${14} />Let a machine join</button></h2>
      ${overview.machines.length ? html`<div class="machines">${overview.machines.map((m) => html`<${Machine} key=${m.id} m=${m} kairos=${overview.version} />`)}</div>` : html`<p class="dim">Work happens on your own machines, under your own Claude sign-in. Each one calls the factory; the factory never calls a machine.</p>`}</section>
`}
    ${makes && html`<section class="sec"><h2>Claude Code<span class="grow"></span><button class="btn" onClick=${() => setMaking('agent')}><${Icon} name="plus" size=${14} />Connect Claude Code</button></h2><p class="dim" style="max-width:70ch">With the Kairos plugin, every Claude session you open yourself can read and change tickets and documents too${owner ? ', and can bring a new project in' : ', in the projects you are a member of. It shows here under your name'}.</p>
      <p class="dim" style="max-width:70ch;margin-top:8px">The plugin does not renew itself. To bring the newest to a machine that has it, run this there, and then open its Claude sessions again. It needs no key.</p><${Copy} text="claude plugin marketplace update kairos && claude plugin update kairos@kairos" />
      <p class="dim" style="max-width:70ch;margin-top:8px">A project in Claude and a project in Kairos are two different things, and nothing joins them. In Claude, a project is a place to keep chats and files together. In Kairos, it is a repository with its tickets, documents and agents. Sessions that Kairos starts do not go into a Claude project: the Claude app lists them by name, such as “Shop - Orchestrator” for a project called Shop, and a worker with its ticket behind it, but only those of agents that are set to show there in the project settings. From such a session here, <b>Open in Claude</b> opens the same conversation there. The others are followed here only.</p></section>`}
    ${(makes || keys?.length > 0) && html`<section class="sec"><h2>Keys</h2>${!keys?.length ? html`<p class="dim">You have no keys.</p>` : html`<div class="wide"><table class="table mid"><thead><tr><th>For</th>${owner && html`<th>Whose</th>`}<th>Kind</th><th>Made</th><th>Last used</th><th></th></tr></thead><tbody>${keys.map((k) => html`<tr key=${k.id}><td>${k.name}</td>${owner && html`<td>${k.whose || 'Yours'}</td>`}<td class="dim">${{ owner: 'You', machine: 'Machine', agent: 'Claude Code' }[k.kind]}${k.project ? `, ${k.project} only` : ''}</td><td class="dim">${ago(k.created)}</td><td class="dim">${k.used ? ago(k.used) : 'Never'}</td><td style="text-align:right">${k.kind !== 'owner' && html`<button class="btn quiet stop" onClick=${async () => { if (confirm(`End the key for ${k.name}? Whatever uses it stops working at once.`)) { await act('DELETE', `keys/${k.id}`); again(); } }}>End</button>`}</td></tr>`)}</tbody></table></div>`}
      ${owner && html`<p style="margin-top:18px"><button class="btn" onClick=${async () => { await act('POST', 'sign-out'); location.assign('/'); }}><${Icon} name="log-out" size=${14} />Sign out on this device</button></p>`}</section>`}
  </div></div>${making && html`<${NewKey} kind=${making} owner=${owner} close=${() => { setMaking(null); again(); }} />`}`;
}

function NewKey({ kind, owner, close }) {
  const [name, set] = useState('');
  const [made, setMade] = useState(null);
  const machine = kind === 'machine';
  const address = made?.address || location.origin;
  return html`<${Dialog} title=${machine ? 'Let a machine join' : 'Connect Claude Code'} close=${close} onSubmit=${async () => { if (!made) setMade(await act('POST', 'keys', { kind, name: machine ? name.toLowerCase().replace(/[^a-z0-9]+/g, '-') : name })); }}>
    ${!made ? html`<label class="lab"><span>${machine ? 'A short name for its key. Kairos shows the name the machine gives itself.' : 'Where this Claude Code runs'}</span><input class="field" placeholder=${machine ? 'home-server' : 'my laptop'} value=${name} onInput=${(e) => set(e.target.value)} /></label><div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!name.trim()}>Make a key</button></div>`
    : html`<p class="dim">The key is shown only now. Paste it when the command asks for it, and never type it in a command.</p><${Copy} text=${made.key} /><p class="dim">${machine ? 'On that machine, where Claude Code is signed in and git can reach your repositories:' : 'In a terminal where Claude Code runs:'}</p><ol class="steps">
        ${machine ? html`<li>Install Kairos.<${Copy} text=${`uv tool install ${KAIROS}`} /></li><li>Join, and say which repositories may be worked on there.<${Copy} text=${`kairos join ${address} --repo 'github.com/YOUR-NAME/*'`} />It asks for the key.</li><li>Start working.<${Copy} text="kairos runner" /></li><li>To let the sessions you open there yourself reach the factory too, close this and press <b>Connect Claude Code</b>.</li>`
        : html`<li>On a machine that joined:<${Copy} text="kairos connect" />On any other, with uv:<${Copy} text=${`uvx --from ${KAIROS} kairos connect ${address}`} />It asks for the key, and adds the Kairos plugin.</li><li>${owner ? 'In a project\'s folder, start Claude and ask: “Onboard this project to Kairos”.' : 'In the folder of one of your projects, start Claude and ask what is ready to work on.'}</li>`}</ol>
      <div class="row"><span class="grow"></span><button type="button" class="btn main-act" onClick=${close}>Done</button></div>`}<//>`;
}

// What is set up for this project on each machine, and what is missing, with what to do about it.
function Setup({ project, machines }) {
  const places = [{ id: project.id, name: project.repos.length ? 'The first repository' : 'The repository', address: project.repo }, ...project.repos.map((r) => ({ id: `${project.id}.${r.name}`, name: r.name, address: r.address }))].filter((p) => p.address);
  const line = (m, p) => {
    const found = (m.report.setup || {})[p.id];
    if (!m.on) return ['off', 'This machine is off.'];
    if (!m.report.setup) return ['warn', html`This machine runs an older Kairos, which does not say. On it, run: <span class="mono">uv tool upgrade kairos</span> and start the runner again.`];
    if (!found) return ['off', html`Not worked on here. To allow it, add <span class="mono">${p.address}</span> to <span class="mono">repos</span> in <span class="mono">~/.config/kairos/runner.toml</span> on this machine and start the runner again.`];
    if (found.fetch) return ['bad', html`Cannot get the repository: <span class="mono">${found.fetch}</span>`];
    if (found.push) return ['bad', html`Can read but not push, so work done here would stay here. Give this machine a key for the repository's server, or a <span class="mono">[rewrite]</span> in its runner.toml. Git said: <span class="mono">${found.push}</span>`];
    return ['good', 'Ready: fetched, and it can push.'];
  };
  if (!places.length) return html`<p class="faint">Give the address of the repository; then this page shows which machines can work on it.</p>`;
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">On each machine</h2>${machines.length ? machines.map((m) => html`<div key=${m.id} style="padding:6px 0"><div class="row"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${14} /><b>${m.name}</b><span class="faint">${m.report.runner ? `Kairos ${m.report.runner}` : ''}</span></div>
    ${m.on && m.report.shows !== undefined && html`<p class="faint" style="padding:3px 0 3px 22px;font-size:12.5px">${whatShows(m.report)}</p>`}
    ${places.map((p) => { const [how, text] = line(m, p); return html`<div key=${p.id} class="row" style="align-items:flex-start;padding:3px 0 3px 22px;font-size:12.5px"><${Icon} name=${{ good: 'check', bad: 'triangle-alert', warn: 'triangle-alert', off: 'x' }[how]} size=${14} cls=${{ good: 'c-alive', bad: 'c-trouble', warn: 'c-bronze', off: 'faint' }[how]} /><span style="min-width:0;overflow-wrap:anywhere">${places.length > 1 ? html`<b>${p.name}: </b>` : ''}${text}</span></div>`; })}</div>`) : html`<p class="faint">No machine has joined yet.</p>`}</section>`;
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

// Who you talk to. Each is set up in the same dialog as beside the page, and that is saved at once.
const Leads = ({ project, setUp }) => html`<section><h2 style="font-size:13px;margin-bottom:6px">Leads</h2><p class="dim" style="margin-bottom:6px">You talk to these. Each has a tab in the chat, and is in the Claude app under the same name and in the same colour. The orchestrator is always there: it alone hears what happens on the board and hands tickets to the workers. Product changes and moves tickets that nobody is at work on; the others add tickets and comment.</p>
  ${project.team.filter((one) => one.lead).map((one) => html`<div class="row" key=${one.id} style="padding:5px 0"><${Face} who=${one} team=${project.team} size=${18} /><b>${one.name}</b><span class="dim cut grow">${one.about}</span><button type="button" class="btn quiet" aria-label=${`Set up ${one.name}`} onClick=${() => setUp(one.id)}>Set up</button></div>`)}
  <button type="button" class="btn" style="margin-top:8px" onClick=${() => setUp('')}><${Icon} name="plus" size=${14} />Add a lead</button></section>`;

function Workers({ project, s, set, machines }) {
  const [reading, setReading] = useState(null);
  const [name, setName] = useState('');
  const id = idOf(name);
  const free = id && ![...s.agents, ...project.team].some((x) => x.id === id);
  const change = (one, fields) => set({ ...s, agents: s.agents.map((x) => (x === one ? { ...x, ...fields } : x)) });
  const add = () => { if (free) { set({ ...s, agents: [...s.agents, { id, name: name.trim(), machine: '', at_once: 0 }] }); setName(''); } };
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">Workers</h2><p class="dim" style="margin-bottom:6px">These work on tickets, by themselves: each session is one run of one of them on one ticket. An area with a machine of its own goes before the worker's machine. Model: a name Claude Code knows, such as sonnet or opus; empty is what that machine uses. In the Claude app you can follow and speak to a session there too, from the next time one starts.</p>
    <div class="wide"><table class="table mid"><thead><tr><th>Name</th><th>Runs on</th><th>Works with</th><th>At once</th><th>Model</th><th>In the Claude app</th><th></th><th></th></tr></thead><tbody>${s.agents.filter((one) => !isLead(one)).map((one) => html`<tr key=${one.id}>
      <td><input class="field" style="width:150px" aria-label=${`Name of ${one.id}`} value=${one.name} onInput=${(e) => change(one, { name: e.target.value })} /></td>
      <td><select class="field" style="width:170px" aria-label=${`Where ${one.name} runs`} value=${one.machine || ''} onChange=${(e) => change(one, { machine: e.target.value })}><option value="">As the project</option>${machines.map((m) => html`<option value=${m.id}>${m.name}</option>`)}</select></td>
      <td><select class="field" style="width:130px" aria-label=${`Coding agent of ${one.name}`} value=${one.runs || ''} onChange=${(e) => change(one, { runs: e.target.value })}><option value="">As the project</option>${[...new Set([...machines.flatMap((m) => m.report.agents || []), one.runs].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select></td>
      <td><input class="field" type="number" min="0" style="width:76px" placeholder="Any" aria-label=${`How many ${one.name} does at once`} value=${one.at_once || ''} onInput=${(e) => change(one, { at_once: Number(e.target.value) })} /></td>
      <td><input class="field mono" style="width:120px" placeholder="The machine's" aria-label=${`Model of ${one.name}`} value=${one.model || ''} onInput=${(e) => change(one, { model: e.target.value.trim() })} /></td>
      <td><${Switch} label=${`Sessions of ${one.name} show in the Claude app`} on=${!!one.shown} set=${(shown) => change(one, { shown })} /></td>
      <td><button type="button" class="btn quiet" onClick=${() => setReading(one)}>Role text</button></td>
      <td><button type="button" class="tool" aria-label=${`Remove ${one.name}`} title="Remove" onClick=${() => set({ ...s, agents: s.agents.filter((x) => x !== one) })}><${Icon} name="x" size=${14} /></button></td></tr>`)}</tbody></table></div>
    <div class="row" style="margin-top:8px"><input class="field" style="width:220px" aria-label="Name of a new worker" placeholder="Another worker, such as Translator" value=${name} onInput=${(e) => setName(e.target.value)} /><button type="button" class="btn" disabled=${!free} onClick=${add}><${Icon} name="plus" size=${14} />Add a worker</button></div>
    ${reading && html`<${RoleText} project=${project} one=${reading} close=${() => setReading(null)} />`}</section>`;
}

// Which kinds of decision there are, and which are the owner's. Those Kairos always sends stand first.
function Kinds({ project, s, set }) {
  const [name, setName] = useState('');
  const kinds = s.decision_kinds;
  const fixed = project.kinds.filter((one) => one.always);
  const id = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');
  const taken = [...fixed, ...kinds].some((one) => one.id === id);
  const put = (decision_kinds) => set({ ...s, decision_kinds });
  const change = (one, fields) => put(kinds.map((x) => (x === one ? { ...x, ...fields } : x)));
  const add = () => { if (id && !taken) { put([...kinds, { id, name: name.trim(), owner: true, signs: [] }]); setName(''); } };
  return html`<section><h2 style="font-size:13px;margin-bottom:6px">Decisions</h2><p class="dim" style="margin-bottom:6px">A session says which kind of decision it faces. Kairos sends yours to you as a question, and writes the others down. What fits no kind comes to you. Signs are words that give one of yours away, also when a session calls it something else.</p>
    <div class="wide"><table class="table mid"><thead><tr><th>Kind</th><th>Who decides</th><th>Signs, with commas between</th><th></th></tr></thead><tbody>
      ${fixed.map((one) => html`<tr key=${one.id}><td>${one.name}</td><td class="dim">You, in every project</td><td class="dim">${one.signs.join(', ')}</td><td></td></tr>`)}
      ${kinds.map((one) => html`<tr key=${one.id}><td><input class="field" style="width:230px" aria-label=${`Name of ${one.id}`} value=${one.name} onInput=${(e) => change(one, { name: e.target.value })} /></td>
        <td><select class="field" style="width:130px" aria-label=${`Who decides: ${one.name}`} value=${one.owner ? 'owner' : 'agent'} onChange=${(e) => change(one, { owner: e.target.value === 'owner' })}><option value="owner">You</option><option value="agent">The agent</option></select></td>
        <td>${one.owner && html`<input class="field" style="width:190px" aria-label=${`Signs of ${one.name}`} value=${(one.signs || []).join(', ')} onChange=${(e) => change(one, { signs: e.target.value.split(',').map((w) => w.trim()).filter(Boolean) })} />`}</td>
        <td><button type="button" class="tool" aria-label=${`Remove ${one.name}`} title="Remove" onClick=${() => put(kinds.filter((x) => x !== one))}><${Icon} name="x" size=${14} /></button></td></tr>`)}</tbody></table></div>
    <div class="row" style="margin-top:8px"><input class="field" style="width:260px" aria-label="Another kind of decision" placeholder="Another kind, such as Writing to customers" value=${name} onInput=${(e) => setName(e.target.value)} /><button type="button" class="btn" disabled=${!id || taken} onClick=${add}><${Icon} name="plus" size=${14} />Add</button></div></section>`;
}

const Worker = ({ label, value, agents, set }) => html`<select class="field" style="width:130px" aria-label=${label} value=${value || ''} onChange=${(e) => set(e.target.value)}><option value="">Nobody</option>${agents.filter((one) => !isLead(one)).map((one) => html`<option value=${one.id}>${one.name}</option>`)}${value && !agents.some((one) => one.id === value) && html`<option value=${value}>${value}</option>`}</select>`;

// The two ceilings stay as they were typed until Save, also empty or halfway a number. The hub says what they must be.
const number = (typed) => (typed === '' ? '' : Number(typed));

const PARTS = [['', 'Project'], ['leads', 'Leads'], ['workers', 'Workers'], ['flow', 'Flow'], ['pages', 'Pages']];

export function ProjectSettings({ project, overview, refresh, part, setUp }) {
  const [s, set] = useState(project.settings);
  const [about, setAbout] = useState(project.about);
  const [repo, setRepo] = useState(project.repo);
  const lines = (repos) => repos.map((r) => [r.name, r.address, r.branch].filter(Boolean).join(' ')).join('\n');
  const [more, setMore] = useState(lines(project.repos));
  const [busy, setBusy] = useState(false);
  useEffect(() => { set(project.settings); setAbout(project.about); setRepo(project.repo); setMore(lines(project.repos)); }, [project.id]);
  const put = (name) => (e) => set({ ...s, [name]: e.target.value });
  const limit = (state, n) => { const at_most = { ...s.at_most }; if (n) at_most[state] = Number(n); else delete at_most[state]; set({ ...s, at_most }); };
  const worker = (state, role) => { const workers = { ...s.workers }; if (role) workers[state] = role; else delete workers[state]; set({ ...s, workers }); };
  // The leads are as they were saved in their own dialog, also since this form opened.
  const agents = [...project.settings.agents.filter(isLead), ...s.agents.filter((one) => !isLead(one))];
  const save = async () => { setBusy(true); if (await act('PATCH', `projects/${project.id}`, { about, repo, repos: more.split('\n').map((l) => l.trim().split(/\s+/)).filter((p) => p[0]).map(([name, address = '', branch]) => (branch ? { name, address, branch } : { name, address })), settings: { ...s, agents, sessions_per_ticket: number(s.sessions_per_ticket), sessions_per_day: number(s.sessions_per_day), reserve: number(s.reserve) || 0 } })) toast.say('Saved'); refresh(); setBusy(false); };
  const areas = Object.entries(s.areas);
  const at = PARTS.some(([id]) => id === part) ? part : '';
  return html`<div class="head"><${Strip} label="Settings" open=${at}>${PARTS.map(([id, title]) => html`<a key=${id} class="tab ${at === id ? 'on' : ''}" aria-current=${at === id ? 'page' : undefined} href=${`/p/${project.id}/settings${id && `/${id}`}`}>${title}</a>`)}<//>${!['leads', 'pages'].includes(at) && html`<button class="btn main-act" disabled=${busy} onClick=${save}>Save</button>`}</div><div class="scroll"><div class="page"><div class="form ${['workers', 'flow'].includes(at) ? 'roomy' : ''}">
    ${at === 'leads' && html`<${Leads} project=${project} setUp=${setUp} />`}${at === 'pages' && html`<${Pages} project=${project} />`}
    ${at === '' && html`    <label class="lab"><span>What it is</span><input class="field" value=${about} onInput=${(e) => setAbout(e.target.value)} /></label>
    <div class="pair"><label class="lab"><span>Address of its repository</span><input class="field mono" value=${repo} onInput=${(e) => setRepo(e.target.value)} /></label><label class="lab"><span>Main branch</span><input class="field mono" value=${s.branch} onInput=${put('branch')} /></label></div>
    <label class="lab"><span>More repositories of this project, one on each line: a short name, its address, and its main branch if that differs</span><textarea class="field mono" rows=${Math.max(2, more.split('\n').length)} placeholder="kit https://github.com/me/thing-kit" value=${more} onInput=${(e) => setMore(e.target.value)}></textarea></label>
    <${Setup} project=${project} machines=${overview.machines} />
    <div class="row" style="padding:10px 0"><span class="grow"><b>Watch the checks on the main branch</b><br /><span class="dim">A machine looks at the checks at GitHub every few minutes. One that fails becomes a finding on the board, and the orchestrator hears of it. For a private repository, and to name the test that failed, a machine needs a key that may only read. On that machine, run: <span class="mono">kairos read-key github.com/me/thing</span></span></span><${Switch} label="Watch the checks on the main branch" on=${!!s.main_checks.where} set=${(on) => set({ ...s, main_checks: { ...s.main_checks, where: on ? 'github' : '' } })} /></div>
    ${s.main_checks.where && html`<label class="lab"><span>Only these checks, with commas between; empty is all of them</span><input class="field" value=${(s.main_checks.names || []).join(', ')} onChange=${(e) => set({ ...s, main_checks: { ...s.main_checks, names: e.target.value.split(',').map((w) => w.trim()).filter(Boolean) } })} /></label>`}
    <div class="pair"><label class="lab"><span>Machine, also for the orchestrator</span><select class="field" value=${s.machine} onChange=${put('machine')}><option value="">Any that is on</option>${overview.machines.map((m) => html`<option value=${m.id}>${m.name}</option>`)}</select></label>
      <label class="lab"><span>What a session may do without asking</span><select class="field" value=${s.permission_mode} onChange=${put('permission_mode')}><option value="auto">Claude judges each step, and asks when unsure</option><option value="acceptEdits">Change files; ask for the rest</option><option value="manual">Ask for everything</option><option value="dontAsk">Only what is allowed; never ask</option><option value="plan">Plan only</option></select></label></div>
    ${areas.length > 0 && html`<div><span class="dim">Some areas go to their own machine</span>${areas.map(([area, id]) => html`<div class="row" style="padding:4px 0"><span class="grow">${area}</span><${Icon} name=${MACHINE[overview.machines.find((m) => m.id === id)?.kind] || 'server'} size=${14} />${overview.machines.find((m) => m.id === id)?.name || id}</div>`)}</div>`}
    <label class="lab"><span>Getting a fresh copy ready to work in</span><input class="field mono" placeholder="make setup" value=${s.setup} onInput=${put('setup')} /></label>
    <label class="lab"><span>The project's check, run before a ticket is called built</span><input class="field mono" placeholder="make check" value=${s.check} onInput=${put('check')} /></label>
    <label class="lab"><span>How finished work reaches the main branch</span><textarea class="field" rows="3" value=${s.land} onInput=${put('land')}></textarea></label>`}
    ${at === 'workers' && html`    <${Workers} project=${project} s=${s} set=${set} machines=${overview.machines} />
    <${Schedule} project=${project} agents=${s.agents} machines=${overview.machines} Brief=${RoleText} />`}
    ${at === 'flow' && html`    <div class="row" style="padding:10px 0"><span class="grow"><b>Start sessions by itself</b><br /><span class="dim">Kairos gives every ready ticket to the agent whose turn it is, within the limits, as long as the Claude plan has room.</span></span><${Switch} label="Start sessions by itself" on=${s.auto} set=${(auto) => set({ ...s, auto })} /></div>
    <div class="row" style="padding:10px 0"><span class="grow"><b>The orchestrator coordinates</b><br /><span class="dim">Kairos tells the orchestrator what happens on the board. It hands out the work, groups it under gates and starts the tests. Kairos still keeps every limit.</span></span><${Switch} label="The orchestrator coordinates" on=${s.coordinator} set=${(coordinator) => set({ ...s, coordinator })} /></div>
    <label class="lab"><span>A ticket that waits for another is free when that one is</span><select class="field" value=${s.free_when} onChange=${put('free_when')}><option value="done">Done</option><option value="landed">On main. A ticket can still say that it needs the test</option></select></label>
    <section><h2 style="font-size:13px;margin-bottom:6px">States</h2><div class="wide"><table class="table mid"><thead><tr><th>State</th><th>Column</th><th>At most</th><th>Who works on it</th><th>Who works on a gate</th></tr></thead><tbody>${s.states.map((x) => html`<tr key=${x.id}><td style="font-weight:500">${x.title}</td><td class="dim">${{ backlog: 'Backlog', active: 'In progress', closed: 'Closed' }[x.column]}</td><td><input class="field" type="number" min="0" style="width:76px" aria-label=${`At most in ${x.title}`} placeholder="Any" value=${s.at_most[x.id] ?? ''} onInput=${(e) => limit(x.id, e.target.value)} /></td><td><${Worker} label=${`Who works on ${x.title}`} agents=${s.agents} value=${s.workers[x.id]} set=${(role) => worker(x.id, role)} /></td><td><${Worker} label=${`Who works on a gate in ${x.title}`} agents=${s.agents} value=${s.gate_workers[x.id]} set=${(role) => { const gate_workers = { ...s.gate_workers }; if (role) gate_workers[x.id] = role; else delete gate_workers[x.id]; set({ ...s, gate_workers }); }} /></td></tr>`)}</tbody></table></div></section>
    <p class="faint">A gate is a ticket over other tickets: work that is landed and tested as one. It is worked on once all of them came as far as it stands.</p>
    <div class="pair"><label class="lab"><span>Most sessions on one ticket, all roles together</span><input class="field" type="number" min="1" value=${s.sessions_per_ticket} onInput=${(e) => set({ ...s, sessions_per_ticket: e.target.value })} /></label>
      <label class="lab"><span>Most sessions in 24 hours, those of the leads too</span><input class="field" type="number" min="1" value=${s.sessions_per_day} onInput=${(e) => set({ ...s, sessions_per_day: e.target.value })} /></label></div>
    <div class="pair"><label class="lab"><span>Reserve kept on the Claude plan, in percent of each window; it shrinks to nothing at the reset. Nothing starts by itself or by the orchestrator while less is left. 0 is off</span><input class="field" type="number" min="0" max="100" value=${s.reserve} onInput=${(e) => set({ ...s, reserve: e.target.value })} /></label></div>
    <${Kinds} project=${project} s=${s} set=${set} />`}
  </div></div></div>`;
}
