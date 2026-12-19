// One conversation for each lead of a project. The lead runs as a session on one of the machines.
import { html, useRef, useEffect, Icon, useData, act, Markdown, Say, ago, mayRule, putAway } from './lib.js';
import { Face, youCan } from './crew.js';
import { leadNow } from './leads.js';
import { Where } from './sessions.js';

const Head = ({ face, children, close, more }) => html`<header>${face}<div class="grow">${children}</div>${more}<button class="tool" aria-label="Close the conversation" onClick=${close}><${Icon} name="x" /></button></header>`;

// `id`: which lead the address names.
export function Chat({ leads, id, ...more }) {
  const lead = leads.find((one) => one.id === id);
  if (!lead) return html`<aside class="side" aria-label="No conversation"><${Head} close=${more.close}><b>No such lead</b><//><div class="thread"><div class="empty" style="padding:6px 0"><p>This project has no lead ${id}. The address may be from another project, or that lead was taken out.</p></div></div></aside>`;
  return mayRule(more.project) ? html`<${Talk} leads=${leads} lead=${lead} ...${more} />` : html`<${Private} lead=${lead} ...${more} />`;
}

// For whoever cannot talk to a lead yet. The conversation there is, is the owner's.
const Private = ({ project, lead, close }) => html`<aside class="side" aria-label=${`The conversation with ${lead.name}`}><${Head} face=${html`<${Face} who=${lead} team=${project.team} size=${18} />`} close=${close}><b>${lead.name}</b><//>
  <div class="thread"><div class="empty" style="padding:6px 0"><h2>This conversation is private</h2><p>Only the owner can talk to ${lead.name} for now, and what they say to each other does not show here.</p><p>${youCan(project)}</p></div></div></aside>`;

function Talk({ project, overview, sessions, asks, lead, setUp, close }) {
  const path = `projects/${project.id}/thread?lead=${lead.id}`;
  const { data, again } = useData(path, project.id, ['thread', 'sessions']);
  const end = useRef(null);
  const count = data?.messages.length;
  useEffect(() => { if (end.current) end.current.scrollTop = end.current.scrollHeight; }, [count, data?.session?.state]);
  const one = data?.session;
  const able = overview.machines.some((m) => m.on);
  const first = lead.id === 'orchestrator';
  const now = leadNow(lead, { sessions, asks, me: overview.me.id, on: able, machines: overview.machines });
  const tools = html`${one?.address && html`<a class="tool" target="_blank" rel="noreferrer" href=${one.address} title=${`Open in the Claude app${one.seen_as ? `, where it is called ${one.seen_as}` : ''}`} aria-label="Open in the Claude app"><${Icon} name="external-link" size=${15} /></a>`}
    ${one && html`<a class="tool" title="See what it does" aria-label="See what it does" href=${`/p/${project.id}/sessions/${one.id}`}><${Icon} name="terminal" size=${15} /></a>`}
    <button class="tool" title=${`Set up ${lead.name}`} aria-label=${`Set up ${lead.name}`} onClick=${() => setUp(lead.id)}><${Icon} name="sliders-horizontal" size=${15} /></button>`;
  return html`<aside class="side" aria-label=${`The conversation with ${lead.name}`}><${Head} face=${html`<${Face} who=${lead} team=${project.team} size=${20} state=${now.state} />`} close=${close} more=${tools}><h2 class="cut">${lead.name}</h2><div class="row faint" style="font-size:12px;gap:6px"><span class=${`cut ${now.state === 'waiting' ? 'c-bronze' : now.state === 'working' ? 'c-alive' : ''}`}>${now.words}</span>${one && html`<span>·</span><${Where} machines=${overview.machines} id=${one.machine} size=${12} />`}</div><//>
    <div class="thread" ref=${end}>
      ${data && !count && html`<div class="empty" style="padding:6px 0"><h2>${first ? `Say what you want for ${project.name}` : lead.about || `Talk with ${lead.name}`}</h2>${!first && html`<p>It reads the code, the tickets and the documents, and answers here. It changes no code and hands out no work: the orchestrator does that. This conversation is apart from the others.</p>`}${first && html`<p>The orchestrator writes the tickets, hands them to sessions on your machines, and tells you how things stand. It builds nothing itself.</p><p>You can ask things like:</p>${['What waits for me, and what do you advise?', 'What could be built next, at the same time?'].map((q) => html`<button class="btn" style="white-space:normal;height:auto;padding:6px 11px;text-align:left" disabled=${!able} onClick=${async () => { await act('POST', path, { text: q }); again(); }}>${q}</button>`)}`}</div>`}
      ${(data?.messages || []).map((m) => m.who === 'Kairos' ? html`<details class="msg told" key=${m.id}><summary>Kairos told the orchestrator what happened, ${ago(m.at)}</summary><div>${m.text}</div></details>` : m.who === 'you' ? html`<div class="msg you" key=${m.id} title=${ago(m.at)}>${m.text}</div>` : html`<div class="msg them" key=${m.id} title=${ago(m.at)}><${Markdown} text=${m.text} /></div>`)}
      ${['queued', 'starting', 'working'].includes(one?.state) && html`<div class="meander" style="width:72px"></div>`}
    </div>
    ${now.away ? html`<p class="dim" style="padding:0 18px 10px">${lead.name} is away: ${now.away.name} is off. What you write here is kept, and ${lead.name} hears it when that machine is back.</p>` : !able ? html`<p class="dim" style="padding:0 18px 10px">No machine is on, so nobody can answer now.</p>` : one && putAway(one, overview.machines) && html`<p class="faint" style="padding:0 18px 10px">${putAway(one, overview.machines)}</p>`}
    <${Say} where=${`${overview.me.id} ${path}`} hint=${`Message ${lead.name} of ${project.name}`} busy=${!able && !now.away} onSay=${async (text) => { const ok = await act('POST', path, { text }); again(); return ok; }} /></aside>`;
}
