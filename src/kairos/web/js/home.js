// The whole floor: what waits for you, every project, every machine.
import { Talos } from './talos.js';
import { Run } from './sessions.js';
import { html, useState, useRef, Icon, MACHINE, act, go, ago, day, moment, Ask, Copy, Dialog, atWork } from './lib.js';
import { stays } from './stays.js';

// As whom a machine's sessions run, in plain words. The hub says which words each viewer may see: `owner` and
// `session_user` for the owner, `person` and `other_user` for anybody else. Any other word is not known.
const RUN_AS = {
  owner: 'The sessions on this machine run as you. They can read your files, your keys and your sign-in, and the files of other sessions.',
  session_user: "The sessions on this machine run as a session user of their own. They cannot read your files or the machine's key, but they can reach each other's work and keys.",
  person: "The sessions on this machine run as the person whose machine it is, so what a session can read is that person's.",
  other_user: "The sessions on this machine run as a session user of their own. They cannot read the owner's files, but they can reach each other's work and keys.",
};
const RUN_AS_NOT_KNOWN = 'This runner does not say as whom its sessions run, so Kairos does not know.';

// A machine's card says what is about the machine: on or off, its version, as whom its sessions run, and when its
// sign-in ends. The Claude plan is not on it: see Plan.
// `kairos`: the factory's own version. With it, the card also says which version the runner has.
export function Machine({ m, kairos }) {
  const ends = m.report.signed_in_until;
  const days = ends && (ends - Date.now() / 1000) / 86400;
  const word = m.report.run_as;
  const runs = Object.hasOwn(RUN_AS, word) ? RUN_AS[word] : RUN_AS_NOT_KNOWN;
  return html`<article class="machine ${m.on ? '' : 'off'}">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">${m.name}</h3><div class="row dim" style="gap:6px;font-size:12px"><span class="dot ${m.on ? 'on' : 'off'}"></span><span class="cut">${m.on ? m.report.system || 'On' : m.seen ? `Off, last seen ${ago(m.seen)}` : 'Never seen'}</span></div></div></div>
    ${m.report.trouble && html`<p class="c-trouble">${m.report.trouble}</p>`}
    ${days < 7 && html`<p class="row ${days < 3 ? 'c-trouble' : 'c-bronze'}" style="align-items:flex-start"><${Icon} name="key-round" size=${14} /><span>The Claude sign-in here ends ${day(ends)}. On this machine, run: <span class="mono">claude auth login</span></span></p>`}
    ${kairos && m.report.runner && (m.old
      ? html`<div class="c-bronze"><p class="row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>It has Kairos ${m.report.runner}, and the factory has ${kairos}. It gets no work until it has the same. On this machine, run this, and then stop its runner and start it again:</span></p><${Copy} text="uv tool upgrade kairos" /></div>`
      : html`<p class="faint" style="font-size:12px">Kairos ${m.report.runner}</p>`)}
    ${m.seen && html`<p class="dim" style="font-size:12px">${runs}</p>`}
    ${m.seen && html`<${Places} report=${m.report} />`}
  </article>`;
}

// What the runner says of its places: the sessions it takes at once, the Horae at once, and what it offers outside
// itself. A runner that says none of them is shown without them, as it was.
function Places({ report }) {
  const room = Number.isInteger(report.room) ? report.room : null;
  const horae = Number.isInteger(report.horae) ? report.horae : null;
  const outside = Object.values(report.where || {}).filter((w) => w.far).map((w) => w.place);
  const parts = [
    room !== null && `${room} ${room === 1 ? 'place' : 'places'} for sessions`,
    horae !== null && `${horae} of the Horae at once`,
    report.where && (outside.length ? `Also offers ${outside.join(', ')}, outside itself` : 'Works on this machine only'),
  ].filter(Boolean);
  return parts.length ? html`<p class="dim" style="font-size:12px">${parts.join('. ')}.</p>` : null;
}

// A Claude plan, once for each account: the machines that use it are named beside its numbers. The numbers are the
// newest reading of the machines that are on. With none on, they are the newest there is, and it says from when.
export function Plan({ p }) {
  const names = p.machines.map((m) => `${m.name}${m.on ? '' : ' (off)'}`).join(', ');
  return html`<article class="machine plan">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name="gauge" size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">Claude plan</h3><div class="dim cut" style="font-size:12px">Used by ${names}</div></div></div>
    ${p.plan.map((line) => html`<div class="meter ${line.percent >= 90 ? 'full' : line.percent >= 75 ? 'high' : ''}"><div class="row"><span class="cut grow">${line.title.replace('Current ', '').replace(/^./, (c) => c.toUpperCase())}</span><span>${line.percent}%</span></div><i><b style=${`width:${Math.min(100, line.percent)}%`}></b></i>${line.resets && html`<small>Starts again ${line.resets}</small>`}</div>`)}
    ${p.from && html`<p class="dim" style="font-size:12px">The numbers are from ${moment(p.from)}. No machine that uses this plan is on.</p>`}
  </article>`;
}

// The Claude plans, each once, and then the machines.
export function Machines({ machines, plans, kairos }) {
  return html`<div class="machines">${plans.map((p) => html`<${Plan} key=${p.machines.map((m) => m.id).join()} p=${p} />`)}${machines.map((m) => html`<${Machine} key=${m.id} m=${m} kairos=${kairos} />`)}</div>`;
}

export function Home({ overview }) {
  const { projects, machines, sessions, me } = overview;
  const asks = overview.asks.filter((a) => a.yours);
  const shown = useRef([]); // what this page showed last: a card keeps its place (see stays.js)
  const cards = stays(shown.current, asks, overview.on_its_way || []);
  shown.current = cards;
  const [adding, setAdding] = useState(false);
  const names = Object.fromEntries(projects.map((p) => [p.id, p.name]));
  const busy = sessions.filter(atWork);
  const resting = sessions.filter((s) => ['waiting', 'held'].includes(s.state));
  const runs = (title, list) => list.length > 0 && html`<section class="sec"><h2>${title}</h2>${[...new Set(list.map((s) => s.project))].map((id) => html`<div key=${id}><small style="padding-left:10px">${names[id] || 'Not in a project'}</small>${list.filter((s) => s.project === id).map((s) => html`<${Run} key=${s.id} s=${s} machines=${machines} named />`)}</div>`)}</section>`;
  const off = machines.filter((m) => !m.on);
  const decided = projects.filter((p) => p.week.sent || p.week.alone);
  const title = asks.length ? `${asks.length === 1 ? 'One thing waits' : `${asks.length} things wait`} for you` : busy.length ? `${busy.length === 1 ? 'One session is' : `${busy.length} sessions are`} at work` : 'Nothing waits for you';
  return html`<div class="scroll"><div class="page">
    <header class="hero"><${Talos} mood=${asks.length ? 'wants' : off.length ? 'trouble' : 'calm'} working=${busy.length > 0} /><div><h1>${title}</h1><p class="dim">${busy.length && asks.length ? `${busy.length} at work. ` : ''}${machines.length ? `${machines.length - off.length} of ${machines.length} ${machines.length === 1 ? 'machine' : 'machines'} on.` : 'No machine has joined yet.'}</p></div></header>
    ${cards.length > 0 && html`<div class="asks">${cards.map((a) => html`<${Ask} key=${a.id} ask=${a} where=${names[a.project]} />`)}</div>`}
    <section class="sec"><h2>Projects<span class="grow"></span>${me.owner && html`<button class="btn" onClick=${() => setAdding(true)}><${Icon} name="plus" size=${14} />Add a project</button>`}</h2>
      ${projects.length ? projects.map((p) => html`<${Project} key=${p.id} p=${p} />`) : html`<div class="empty"><p>${me.owner ? 'No projects yet. Add one by asking Claude, in its own folder.' : 'You are in no project yet. The owner can add you to one.'}</p></div>`}</section>
    ${me.owner && decided.length > 0 && html`<section class="sec"><h2>Decisions in the last seven days</h2>${decided.map((p) => html`<a key=${p.id} class="item row" style="display:flex;gap:16px" href=${`/p/${p.id}/decisions`}><span class="name grow cut">${p.name}</span><span class=${p.week.sent ? 'c-bronze' : 'dim'}>${p.week.sent} asked of you</span><span class="dim">${p.week.alone} decided without you</span><${Icon} name="chevron-right" size=${14} cls="faint" /></a>`)}</section>`}
    ${runs('At work now', busy)}${runs('Waiting for an answer or a place', resting)}
    <section class="sec"><h2>Machines</h2><${Machines} machines=${machines} plans=${overview.plans} />
      ${!machines.length && me.owner && html`<div class="empty"><p>Work happens on your own machines. Let the first one join in <a class="c-bronze" href="/settings">Settings</a>.</p></div>`}</section>
  </div></div>${adding && html`<${AddProject} close=${() => setAdding(false)} />`}`;
}

function Project({ p }) {
  const { backlog, active, closed } = p.counts;
  const none = backlog + active + closed === 0;
  // The bar reads the working states and their order; a project with no tickets shows neither, so it needs neither.
  const stands = none ? '' : p.active.map((s) => `${s.n} ${s.title}, `).join('');
  const first = none ? null : p.settings.states.find((s) => s.column === 'active')?.id; // where work starts: the others wait for a next step
  return html`<a class="proj" href=${`/p/${p.id}/board`}><div><h3>${p.name}</h3><div class="dim cut">${p.about}</div></div>
    <div>${none ? html`<div class="faint" style="font-size:12px">No tickets yet</div>` : html`<div class="split-bar" role="img" aria-label=${`${closed} closed, ${stands}${backlog} in the backlog`}>${closed > 0 && html`<i style=${`flex:${closed};background:var(--line-strong)`}></i>`}${p.active.map((s) => html`<i key=${s.id} style=${`flex:${s.n};background:var(--alive);opacity:${s.id === first ? 1 : 0.7}`}></i>`)}${backlog > 0 && html`<i style=${`flex:${backlog};background:var(--container)`}></i>`}</div>
      <div class="dim" style="font-size:12px;margin-top:6px">${closed} closed, ${stands}${backlog} in the backlog</div>`}</div>
    <div class="row">${p.asks > 0 && html`<span class="chip bronze">${p.asks} for you</span>`}${p.busy > 0 && html`<span class="chip alive">${p.busy} at work</span>`}<${Icon} name="chevron-right" cls="faint" /></div></a>`;
}

function AddProject({ close }) {
  const [by, setBy] = useState('claude');
  const [p, set] = useState({ id: '', name: '', about: '', repo: '' });
  const put = (name) => (e) => set({ ...p, [name]: e.target.value, ...(name === 'name' ? { id: e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+|-+$/g, '') } : {}) });
  return html`<${Dialog} title="Add a project" close=${close} onSubmit=${async () => { const made = by === 'hand' && (await act('POST', 'projects', p)); if (made) { close(); go(`/p/${made.id}/board`); } }}>
    ${by === 'claude' ? html`<p class="dim">Open Claude Code in the project's own folder and ask:</p><${Copy} text="Onboard this project to Kairos" /><p class="dim">Claude looks at the repository, proposes how the project works, brings over its tickets and documents, and leaves the code as it is. It needs the Kairos plugin once per machine: see <a class="c-bronze" href="/settings" onClick=${close}>Settings</a>.</p>
      <div class="row"><button type="button" class="btn quiet" onClick=${() => setBy('hand')}>Add an empty one by hand</button><span class="grow"></span><button type="button" class="btn" onClick=${close}>Close</button></div>`
    : html`<div class="pair"><label class="lab"><span>Name</span><input class="field" value=${p.name} onInput=${put('name')} /></label><label class="lab"><span>Short id</span><input class="field mono" value=${p.id} onInput=${put('id')} /></label></div>
      <label class="lab"><span>What it is, in one sentence</span><input class="field" value=${p.about} onInput=${put('about')} /></label><label class="lab"><span>Address of its repository</span><input class="field mono" placeholder="https://github.com/me/thing.git" value=${p.repo} onInput=${put('repo')} /></label>
      <div class="row"><button type="button" class="btn quiet" onClick=${() => setBy('claude')}>Let Claude do it</button><span class="grow"></span><button class="btn main-act" disabled=${!p.name || !p.id}>Add project</button></div>`}<//>`;
}
