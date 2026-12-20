// One conversation for each lead of a project. The lead runs as a session on one of the machines.
import { html, useRef, useState, useEffect, Icon, useData, act, Markdown, Say, ago, mayRule } from './lib.js';
import { Tabs, youCan } from './crew.js';
import { leadNow } from './leads.js';

const Shut = ({ close }) => html`<button class="tool" title="Close the chat" aria-label="Close the chat" onClick=${close}><${Icon} name="x" size=${15} /></button>`;

// The panel where you talk to the leads. `id`: which one the address names.
export function Chat({ leads, id, width, ...more }) {
  const lead = leads.find((one) => one.id === id);
  const rules = mayRule(more.project);
  return html`<aside class="side panel" style=${`--chat:${width}px`} aria-label=${lead ? `The conversation with ${lead.name}` : 'Chat'}><div class="head">${rules ? html`<${Tabs} ...${more} me=${more.overview.me.id} machines=${more.overview.machines} open=${id} />` : html`<h1 class="tab on">${lead?.name || 'Chat'}</h1><span class="grow"></span>`}<${Shut} close=${more.close} /></div>
    ${!lead ? html`<div class="thread"><div class="empty broken" style="padding:6px 0"><h2>No such lead</h2><p>This project has no lead ${id}. The address may be from another project, or that lead was taken out.</p></div></div>` : rules ? html`<${Talk} key=${id} lead=${lead} ...${more} />` : html`<${Private} lead=${lead} ...${more} />`}</aside>`;
}

// For whoever cannot talk to a lead yet. The conversation there is, is the owner's.
const Private = ({ project, lead }) => html`<div class="thread"><div class="empty" style="padding:6px 0"><h2>This conversation is private</h2><p>Only the owner can talk to ${lead.name} for now, and what they say to each other does not show here.</p><p>${youCan(project)}</p></div></div>`;

function Talk({ project, overview, sessions, asks, lead, setUp }) {
  const path = `projects/${project.id}/thread?lead=${lead.id}`;
  const { data, again } = useData(path, project.id, ['thread', 'sessions']);
  const end = useRef(null);
  const count = data?.messages.length;
  // The newest stays in view while you are at it. Reading back, nothing moves: a button brings you down again.
  const near = useRef(true);
  const [below, setBelow] = useState(false);
  const down = () => { near.current = true; setBelow(false); end.current.scrollTop = end.current.scrollHeight; };
  const moved = (e) => { const el = e.currentTarget; near.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; setBelow(!near.current); };
  useEffect(() => { if (end.current && near.current) down(); }, [count, data?.session?.state]);
  const one = data?.session;
  const able = overview.machines.some((m) => m.on);
  const first = lead.id === 'orchestrator';
  const now = leadNow(lead, { sessions, asks, me: overview.me.id, on: able, machines: overview.machines });
  const tools = html`${one && html`<a class="tool" title="See what it does" aria-label="See what it does" href=${`/p/${project.id}/sessions/${one.id}`}><${Icon} name="terminal" size=${15} /></a>`}
    <button class="tool" title=${`Set up ${lead.name}`} aria-label=${`Set up ${lead.name}`} onClick=${() => setUp(lead.id)}><${Icon} name="sliders-horizontal" size=${15} /></button>`;
  return html`<div class="under"><span class=${`cut ${now.state === 'waiting' ? 'c-bronze' : now.state === 'working' ? 'c-alive' : ''}`} title=${overview.machines.find((m) => m.id === one?.machine)?.name}>${now.words}</span><span class="grow"></span>${tools}</div>
    <div class="thread" ref=${end} onScroll=${moved}>
      ${data && !count && html`<div class="empty" style="padding:6px 0"><h2>${first ? `Say what you want for ${project.name}` : lead.about || `Talk with ${lead.name}`}</h2>${!first && html`<p>It reads the code, the tickets and the documents, and answers here. It changes no code and hands out no work: the orchestrator does that. This conversation is apart from the others.</p>`}${first && html`<p>The orchestrator writes the tickets, hands them to sessions on your machines, and tells you how things stand. It builds nothing itself.</p><p>You can ask things like:</p>${['What waits for me, and what do you advise?', 'What could be built next, at the same time?'].map((q) => html`<button class="btn" style="white-space:normal;height:auto;padding:6px 11px;text-align:left" disabled=${!able} onClick=${async () => { await act('POST', path, { text: q }); again(); }}>${q}</button>`)}`}</div>`}
      ${(data?.messages || []).map((m) => m.who === 'Kairos' ? html`<details class="msg told" key=${m.id}><summary>Kairos told the orchestrator what happened, ${ago(m.at)}</summary><div>${m.text}</div></details>` : m.who === 'you' ? html`<div class="msg you" key=${m.id} title=${ago(m.at)}>${m.text}</div>` : html`<div class="msg them" key=${m.id} title=${ago(m.at)}><${Markdown} text=${m.text} /></div>`)}
      ${['queued', 'starting', 'working'].includes(one?.state) && html`<div class="meander" style="width:72px"></div>`}
    </div>
    ${below && html`<button class="latest" title="To the newest" aria-label="To the newest" onClick=${down}><${Icon} name="arrow-up" size=${16} /></button>`}
    ${now.away ? html`<p class="dim" style="padding:0 18px 10px">${lead.name} is away: ${now.away.name} is off. What you write here is kept, and ${lead.name} hears it when that machine is back.</p>` : !able ? html`<p class="dim" style="padding:0 18px 10px">No machine is on, so nobody can answer now.</p>` : null}
    <${Say} first where=${`${overview.me.id} ${path}`} hint=${`Message ${lead.name}`} busy=${!able && !now.away} onSay=${async (text) => { near.current = true; const ok = await act('POST', path, { text }); again(); return ok; }} />`;
}
