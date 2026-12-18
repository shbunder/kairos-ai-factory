// One conversation for each lead of a project. The lead runs as a session on one of the machines.
import { html, useRef, useEffect, Icon, useData, act, Markdown, Say, whoIcon, ago, mayRule } from './lib.js';
import { Where } from './sessions.js';

export function Chat({ project, overview, leads, lead, choose, close }) {
  const path = `projects/${project.id}/thread?lead=${lead.id}`;
  const { data, again } = useData(path, project.id, ['thread', 'sessions']);
  const end = useRef(null);
  const count = data?.messages.length;
  useEffect(() => { if (end.current) end.current.scrollTop = end.current.scrollHeight; }, [count, data?.session?.state]);
  const one = data?.session;
  const able = overview.machines.some((m) => m.on);
  const owner = mayRule(project);
  const first = lead.id === 'orchestrator';
  const now = !one ? (owner ? 'Starts when you say something' : 'Not at work now') : { queued: 'Starting', starting: 'Starting', working: 'Thinking', waiting: 'Waits for you', idle: 'Ready' }[one.state];
  return html`<aside class="side" aria-label=${`The conversation with ${lead.name}`}><header><${Icon} name=${whoIcon(lead)} size=${18} width=${1.5} cls="c-bronze" /><div class="grow">${leads.length > 1 ? html`<select class="field" aria-label="Who you talk to" value=${lead.id} onChange=${(e) => choose(e.target.value)}>${leads.map((x) => html`<option value=${x.id}>${x.name}</option>`)}</select>` : html`<b>${lead.name}</b>`}${first && project.settings.coordinator && html` <span class="chip" title="It hears what happens on the board and hands out the work itself">coordinates</span>`}<div class="row faint" style="font-size:12px;gap:6px">${one ? html`<${Where} machines=${overview.machines} id=${one.machine} size=${12} /><span>·</span>` : ''}<span class="cut">${now}</span></div></div>
      ${one && html`<a class="tool" title="See what it does" aria-label="See what it does" href=${`/p/${project.id}/sessions/${one.id}`}><${Icon} name="terminal" size=${15} /></a>`}<button class="tool" aria-label="Close the conversation" onClick=${close}><${Icon} name="x" /></button></header>
    <div class="thread" ref=${end}>
      ${data && !count && !owner && html`<div class="empty" style="padding:6px 0"><p>Here the owner talks with ${lead.name}. Nothing was said yet.</p></div>`}
      ${data && !count && owner && html`<div class="empty" style="padding:6px 0"><h2>${first ? `Say what you want for ${project.name}` : `Talk with ${lead.name}`}</h2>${!first && html`<p>It reads the code, the tickets and the documents, and answers here. It changes no code and hands out no work: the orchestrator does that. This conversation is apart from the others.</p>`}${first && html`<p>The orchestrator writes the tickets, hands them to sessions on your machines, and tells you how things stand. It builds nothing itself.</p><p>You can ask things like:</p>${['What waits for me, and what do you advise?', 'What could be built next, at the same time?'].map((q) => html`<button class="btn" style="white-space:normal;height:auto;padding:6px 11px;text-align:left" disabled=${!able} onClick=${async () => { await act('POST', path, { text: q }); again(); }}>${q}</button>`)}`}</div>`}
      ${(data?.messages || []).map((m) => m.who === 'Kairos' ? html`<details class="msg told" key=${m.id}><summary>Kairos told the orchestrator what happened, ${ago(m.at)}</summary><div>${m.text}</div></details>` : m.who === 'you' ? html`<div class="msg you" key=${m.id} title=${owner ? ago(m.at) : `The owner, ${ago(m.at)}`}>${m.text}</div>` : html`<div class="msg them" key=${m.id} title=${ago(m.at)}><${Markdown} text=${m.text} /></div>`)}
      ${['queued', 'starting', 'working'].includes(one?.state) && html`<div class="meander" style="width:72px"></div>`}
    </div>
    ${owner && !able && html`<p class="dim" style="padding:0 18px 10px">No machine is on, so nobody can answer now.</p>`}
    ${!owner ? html`<p class="faint" style="padding:0 18px 14px">Only the owner talks to the leads. Write a ticket, or a comment on one.</p>` : html`<${Say} hint=${`Message ${lead.name} of ${project.name}`} busy=${!able} onSay=${async (text) => { const ok = await act('POST', path, { text }); again(); return ok; }} />`}</aside>`;
}
