// The whole floor: what waits for you, every project, every machine.
import { html, useState, Icon, MACHINE, ROLE, act, go, ago, lasted, day, Ask, Copy, Dialog, Status, STATE_WORDS } from './lib.js';

export function Machine({ m }) {
  const plan = m.report.plan || [];
  const ends = m.report.signed_in_until;
  const days = ends && (ends - Date.now() / 1000) / 86400;
  return html`<article class="machine ${m.on ? '' : 'off'}">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">${m.name}</h3><div class="row dim" style="gap:6px;font-size:12px"><span class="dot ${m.on ? 'on' : 'off'}"></span><span class="cut">${m.on ? m.report.system || 'On' : m.seen ? `Off, last seen ${ago(m.seen)}` : 'Never seen'}</span></div></div></div>
    ${plan.map((p) => html`<div class="meter ${p.percent >= 90 ? 'full' : p.percent >= 75 ? 'high' : ''}"><div class="row"><span class="cut grow">${p.title.replace('Current ', '').replace(/^./, (c) => c.toUpperCase())}</span><span>${p.percent}%</span></div><i><b style=${`width:${Math.min(100, p.percent)}%`}></b></i>${p.resets && html`<small>Starts again ${p.resets}</small>`}</div>`)}
    ${m.report.trouble && html`<p class="c-trouble">${m.report.trouble}</p>`}
    ${days < 7 && html`<p class="row ${days < 3 ? 'c-trouble' : 'c-bronze'}" style="align-items:flex-start"><${Icon} name="key-round" size=${14} /><span>The Claude sign-in here ends ${day(ends)}. On this machine, run: <span class="mono">claude auth login</span></span></p>`}
  </article>`;
}

export function Home({ overview }) {
  const { projects, asks, machines, sessions } = overview;
  const [adding, setAdding] = useState(false);
  const names = Object.fromEntries(projects.map((p) => [p.id, p.name]));
  const busy = sessions.filter((s) => ['working', 'waiting', 'starting', 'queued'].includes(s.state));
  const off = machines.filter((m) => !m.on);
  const title = asks.length ? `${asks.length === 1 ? 'One thing waits' : `${asks.length} things wait`} for you` : busy.length ? `${busy.length === 1 ? 'One session is' : `${busy.length} sessions are`} at work` : 'Nothing waits for you';
  return html`<div class="scroll"><div class="page">
    <header class="hero"><${Talos} mood=${asks.length ? 'wants' : off.length ? 'trouble' : 'calm'} working=${busy.length > 0} /><div><h1>${title}</h1><p class="dim">${busy.length && asks.length ? `${busy.length} at work. ` : ''}${machines.length ? `${machines.length - off.length} of ${machines.length} ${machines.length === 1 ? 'machine' : 'machines'} on.` : 'No machine has joined yet.'}</p></div></header>
    ${asks.length > 0 && html`<div class="asks">${asks.map((a) => html`<${Ask} key=${a.id} ask=${a} where=${names[a.project]} />`)}</div>`}
    <section class="sec"><h2>Projects<span class="grow"></span><button class="btn" onClick=${() => setAdding(true)}><${Icon} name="plus" size=${14} />Add a project</button></h2>
      ${projects.length ? projects.map((p) => html`<${Project} key=${p.id} p=${p} />`) : html`<div class="empty"><p>No projects yet. Add one by asking Claude, in the project's own folder.</p></div>`}</section>
    ${busy.length > 0 && html`<section class="sec"><h2>At work now</h2>${busy.map((s) => html`<a key=${s.id} class="item" href=${s.project ? `/p/${s.project}/sessions/${s.id}` : undefined}><div class="row"><${Icon} name=${ROLE[s.role] || 'terminal'} size=${15} cls=${s.state === 'waiting' ? 'c-bronze' : 'c-alive'} /><span class="name">${s.name || 'Session without a name'}</span><span class="dim cut">${s.about ? `${s.about} · ` : ''}${names[s.project] || 'Not in a project'}</span><span class="grow"></span><small class="cut">${STATE_WORDS[s.state]} on ${machines.find((m) => m.id === s.machine)?.name || s.machine}, ${lasted(s.started)}</small></div></a>`)}</section>`}
    <section class="sec"><h2>Machines</h2><div class="machines">${machines.map((m) => html`<${Machine} key=${m.id} m=${m} />`)}</div>
      ${!machines.length && html`<div class="empty"><p>Work happens on your own machines. Let the first one join in <a class="c-bronze" href="/settings">Settings</a>.</p></div>`}</section>
  </div></div>${adding && html`<${AddProject} close=${() => setAdding(false)} />`}`;
}

function Project({ p }) {
  const { backlog, active, closed } = p.counts;
  return html`<a class="proj" href=${`/p/${p.id}/board`}><div><h3>${p.name}</h3><div class="dim cut">${p.about}</div></div>
    <div><div class="split-bar" role="img" aria-label=${`${closed} closed, ${active} in progress, ${backlog} in the backlog`}>${closed > 0 && html`<i style=${`flex:${closed};background:var(--line-strong)`}></i>`}${active > 0 && html`<i style=${`flex:${active};background:var(--alive)`}></i>`}${backlog > 0 && html`<i style=${`flex:${backlog};background:var(--container)`}></i>`}</div>
      <div class="dim wide-only" style="font-size:12px;margin-top:6px">${closed} closed, <span class=${active ? 'c-alive' : ''}>${active} in progress</span>, ${backlog} in the backlog</div></div>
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

// Talos, the bronze guard who walked around Crete, as a bust: his eyes say how things are.
const Talos = ({ mood, working }) => html`<svg class="talos ${mood} ${working ? 'working' : ''}" width="116" height="132" viewBox="0 0 116 132" role="img" aria-label="Talos, the bronze guard">
  <defs><linearGradient id="metal" x1="0" y1="0" x2="1" y2=".9"><stop offset="0" stop-color="oklch(84% .085 76)" /><stop offset=".45" stop-color="oklch(64% .095 62)" /><stop offset="1" stop-color="oklch(40% .065 50)" /></linearGradient>
    <linearGradient id="crest" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="oklch(64% .140 33)" /><stop offset="1" stop-color="oklch(44% .110 30)" /></linearGradient></defs>
  <path fill="url(#crest)" d="M20 34C22 13 38 3 58 3s36 10 38 31l-9-3C83 19 72 13.500 58 13.500S33 19 29 31z" /><g stroke="oklch(34% .080 30)" stroke-width="1.600" fill="none"><path d="M27 18l7 6M37 10l5 8M49 5.500l2 8.500M67 5.500L65 14M79 10l-5 8M89 18l-7 6" /></g>
  <path fill="url(#metal)" d="M58 16c22 0 35 14 35 37v31c0 10-8 19-22 26l-6 2.500V70H51v42.500L45 110c-14-7-22-16-22-26V53c0-23 13-37 35-37z" />
  <path fill="oklch(13% .012 215)" d="M30 55c5-5.500 17-4.500 22.500 4.500V68C39 69 32 64 30 55zm56 0c-5-5.500-17-4.500-22.500 4.500V68C77 69 84 64 86 55zM52.500 71.500h11V113l-5.500 2-5.500-2z" />
  <path fill="oklch(92% .050 85 / .55)" d="M56.800 17h2.400l1.300 41-2.500 10-2.500-10z" /><path fill="none" stroke="oklch(32% .050 50 / .8)" stroke-width="1.400" d="M27 47.500c9-6 20-5.500 27 2M89 47.500c-9-6-20-5.500-27 2" />
  <path fill="none" stroke="oklch(30% .050 50 / .75)" stroke-width="1.500" d="M28 84h16v12h-9v-6h4.500M88 84H72v12h9v-6h-4.500" /><g fill="oklch(30% .050 50 / .8)"><circle cx="29" cy="74" r="1.300" /><circle cx="87" cy="74" r="1.300" /><circle cx="58" cy="22" r="1.300" /></g>
  <g class="eyes"><path d="M35.500 57.500c5-1.800 10.500.2 13.500 5-6.500.6-11.500-.8-13.500-5zm45 0c-5-1.800-10.500.2-13.500 5 6.500.6 11.500-.8 13.500-5z" /></g>
  <path fill="oklch(25% .010 215)" d="M33 118c8 5 16 7 25 7s17-2 25-7l7 14H26z" /></svg>`;
