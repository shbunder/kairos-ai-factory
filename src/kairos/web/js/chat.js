// One conversation for each lead of a project. The lead runs as a session on one of the machines.
import { html, useRef, useEffect, Icon, useData, act, Markdown, Say, ago, mayRule, putAway, whyNoLink } from './lib.js';
import { Tabs, youCan } from './crew.js';
import { leadNow } from './leads.js';

const Shut = ({ close }) => html`<button class="tool" title="Close the chat" aria-label="Close the chat" onClick=${close}><${Icon} name="x" size=${15} /></button>`;

// The panel where you talk to the leads. `id`: which one the address names.
export function Chat({ leads, id, width, ...more }) {
  const lead = leads.find((one) => one.id === id);
  const rules = mayRule(more.project);
  return html`<aside class="side panel" style=${`--chat:${width}px`} aria-label=${lead ? `The conversation with ${lead.name}` : 'Chat'}><div class="head">${rules ? html`<${Tabs} ...${more} me=${more.overview.me.id} machines=${more.overview.machines} open=${id} />` : html`<h1 class="tab on">${lead?.name || 'Chat'}</h1><span class="grow"></span>`}<${Shut} close=${more.close} /></div>
    ${!lead ? html`<div class="thread"><div class="empty" style="padding:6px 0"><h2>No such lead</h2><p>This project has no lead ${id}. The address may be from another project, or that lead was taken out.</p></div></div>` : rules ? html`<${Talk} key=${id} lead=${lead} ...${more} />` : html`<${Private} lead=${lead} ...${more} />`}</aside>`;
}

// For whoever cannot talk to a lead yet. The conversation there is, is the owner's.
const Private = ({ project, lead }) => html`<div class="thread"><div class="empty" style="padding:6px 0"><h2>This conversation is private</h2><p>Only the owner can talk to ${lead.name} for now, and what they say to each other does not show here.</p><p>${youCan(project)}</p></div></div>`;

// Where the same conversation is in the Claude app, and the name it has there. Without that, why not.
function InClaude({ one, lead, project, machines }) {
  const named = one?.seen_as || `${project.name} - ${lead.name}`;
  if (one?.address && !putAway(one, machines)) return html`<a class="row in-claude" href=${one.address} target="_blank" rel="noreferrer" title="Open the same conversation in the Claude app"><span class="cut">In Claude: ${named}</span><${Icon} name="external-link" size=${12} /></a>`;
  const why = !lead.shown ? 'Set to not show in Claude' : !one ? 'Opens in Claude when you write to it' : putAway(one, machines) ? 'Closed in Claude: write to it and it opens' : one.hidden ? 'Not in Claude' : 'Opening in Claude';
  return html`<span class="in-claude cut" title=${one && lead.shown ? putAway(one, machines) || whyNoLink(one, machines) : ''}>${why}</span>`;
}

function Talk({ project, overview, sessions, asks, lead, setUp }) {
  const path = `projects/${project.id}/thread?lead=${lead.id}`;
  const { data, again } = useData(path, project.id, ['thread', 'sessions']);
  const end = useRef(null);
  const count = data?.messages.length;
  useEffect(() => { if (end.current) end.current.scrollTop = end.current.scrollHeight; }, [count, data?.session?.state]);
  const one = data?.session;
  const able = overview.machines.some((m) => m.on);
  const first = lead.id === 'orchestrator';
  const now = leadNow(lead, { sessions, asks, me: overview.me.id, on: able, machines: overview.machines });
  const tools = html`${one && html`<a class="tool" title="See what it does" aria-label="See what it does" href=${`/p/${project.id}/sessions/${one.id}`}><${Icon} name="terminal" size=${15} /></a>`}
    <button class="tool" title=${`Set up ${lead.name}`} aria-label=${`Set up ${lead.name}`} onClick=${() => setUp(lead.id)}><${Icon} name="sliders-horizontal" size=${15} /></button>`;
  return html`<div class="under"><span class=${`cut ${now.state === 'waiting' ? 'c-bronze' : now.state === 'working' ? 'c-alive' : ''}`} title=${overview.machines.find((m) => m.id === one?.machine)?.name}>${now.words}</span><${InClaude} one=${one} lead=${lead} project=${project} machines=${overview.machines} /><span class="grow"></span>${tools}</div>
    <div class="thread" ref=${end}>
      ${data && !count && html`<div class="empty" style="padding:6px 0"><h2>${first ? `Say what you want for ${project.name}` : lead.about || `Talk with ${lead.name}`}</h2>${!first && html`<p>It reads the code, the tickets and the documents, and answers here. It changes no code and hands out no work: the orchestrator does that. This conversation is apart from the others.</p>`}${first && html`<p>The orchestrator writes the tickets, hands them to sessions on your machines, and tells you how things stand. It builds nothing itself.</p><p>You can ask things like:</p>${['What waits for me, and what do you advise?', 'What could be built next, at the same time?'].map((q) => html`<button class="btn" style="white-space:normal;height:auto;padding:6px 11px;text-align:left" disabled=${!able} onClick=${async () => { await act('POST', path, { text: q }); again(); }}>${q}</button>`)}`}</div>`}
      ${(data?.messages || []).map((m) => m.who === 'Kairos' ? html`<details class="msg told" key=${m.id}><summary>Kairos told the orchestrator what happened, ${ago(m.at)}</summary><div>${m.text}</div></details>` : m.who === 'you' ? html`<div class="msg you" key=${m.id} title=${ago(m.at)}>${m.text}</div>` : html`<div class="msg them" key=${m.id} title=${ago(m.at)}><${Markdown} text=${m.text} /></div>`)}
      ${['queued', 'starting', 'working'].includes(one?.state) && html`<div class="meander" style="width:72px"></div>`}
    </div>
    ${now.away ? html`<p class="dim" style="padding:0 18px 10px">${lead.name} is away: ${now.away.name} is off. What you write here is kept, and ${lead.name} hears it when that machine is back.</p>` : !able ? html`<p class="dim" style="padding:0 18px 10px">No machine is on, so nobody can answer now.</p>` : one && putAway(one, overview.machines) && html`<p class="faint" style="padding:0 18px 10px">${putAway(one, overview.machines)}</p>`}
    <${Say} where=${`${overview.me.id} ${path}`} hint=${`Message ${lead.name}`} busy=${!able && !now.away} onSay=${async (text) => { const ok = await act('POST', path, { text }); again(); return ok; }} />`;
}
