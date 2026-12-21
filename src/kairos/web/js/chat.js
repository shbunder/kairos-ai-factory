// The one place on the page to talk to the orchestrator, with the log of what it was told and said. It runs as a
// session on one of the machines.
import { html, useRef, useState, useEffect, Icon, useData, act, go, Markdown, Say, ago, mayRule } from './lib.js';
import { typed, type } from './typed.js';
import { aboutIn, withoutAbout, aboutWords } from './orchestrator.js';
import { orchestratorNow } from './orchestrator.js';

const Shut = ({ close }) => html`<button class="tool" title="Close the chat" aria-label="Close the chat" onClick=${close}><${Icon} name="x" size=${15} /></button>`;

// Only for whoever rules the project: the hub gives nobody else the log.
export function Chat({ width, close, ...more }) {
  if (!mayRule(more.project)) return null;
  const name = more.project.team.find((one) => one.id === 'orchestrator')?.name || 'Orchestrator';
  return html`<aside class="side panel" style=${`--chat:${width}px`} aria-label=${`The conversation with ${name}`}><div class="head"><h1 class="tab on">${name}</h1><span class="grow"></span><${Shut} close=${close} /></div><${Talk} name=${name} ...${more} /></aside>`;
}

function Talk({ project, overview, sessions, asks, name }) {
  const path = `projects/${project.id}/thread`;
  const { data, again } = useData(path, project.id, ['thread', 'sessions']);
  const end = useRef(null);
  const count = data?.messages.length;
  // The newest stays in view while you are at it. Reading back, nothing moves: a button brings you down again.
  const near = useRef(true);
  const [below, setBelow] = useState(false);
  const down = () => { near.current = true; setBelow(false); end.current.scrollTop = end.current.scrollHeight; };
  const moved = (e) => { const el = e.currentTarget; near.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; setBelow(!near.current); };
  useEffect(() => { if (end.current && near.current) down(); }, [count, data?.session?.state]);
  // From the card of a question: its number and words stand ready to ask about, before what was typed already.
  const about = aboutIn(location.search);
  const asked = about && asks.find((a) => a.id === about);
  useEffect(() => {
    if (!about) return;
    const where = `${overview.me.id} ${path}`;
    if (asked && !typed(where).includes(aboutWords(asked))) type(where, aboutWords(asked) + typed(where));
    if (asked || overview.asks) go(withoutAbout(location.pathname + location.search), true, true);
  }, [about, !!asked]);
  const one = data?.session;
  const able = overview.machines.some((m) => m.on);
  const now = orchestratorNow({ sessions, asks, on: able, machines: overview.machines });
  const tools = one && html`<a class="tool" title="See what it does" aria-label="See what it does" href=${`/p/${project.id}/sessions/${one.id}`}><${Icon} name="terminal" size=${15} /></a>`;
  return html`<div class="under"><span class=${`cut ${now.state === 'waiting' ? 'c-bronze' : now.state === 'working' ? 'c-alive' : ''}`} title=${overview.machines.find((m) => m.id === one?.machine)?.name}>${now.words}</span><span class="grow"></span>${tools}</div>
    <div class="thread" ref=${end} onScroll=${moved}>
      ${data && !count && html`<div class="empty" style="padding:6px 0"><h2>Say what you want for ${project.name}</h2><p>The orchestrator writes the tickets, hands them to sessions on your machines, and tells you how things stand. It builds nothing itself.</p><p>You can ask things like:</p>${['What waits for me, and what do you advise?', 'What could be built next, at the same time?'].map((q) => html`<button class="btn" style="white-space:normal;height:auto;padding:6px 11px;text-align:left" disabled=${!able} onClick=${async () => { await act('POST', path, { text: q }); again(); }}>${q}</button>`)}</div>`}
      ${(data?.messages || []).map((m) => m.who === 'Kairos, to you' ? html`<div class="msg them" key=${m.id} title=${ago(m.at)}><small class="faint">Kairos asks you</small><${Markdown} text=${m.text} /></div>` : m.who === 'Kairos' ? html`<details class="msg told" key=${m.id}><summary>Kairos told the orchestrator what happened, ${ago(m.at)}</summary><div>${m.text}</div></details>` : m.who === 'you' ? html`<div class="msg you" key=${m.id} title=${ago(m.at)}>${m.text}</div>` : m.who !== 'orchestrator' ? html`<details class="msg told" key=${m.id}><summary>The session ${m.who} asked the orchestrator something, ${ago(m.at)}</summary><div>${m.text}</div></details>` : html`<div class="msg them" key=${m.id} title=${ago(m.at)}><${Markdown} text=${m.text} /></div>`)}
      ${['queued', 'starting', 'working'].includes(one?.state) && html`<div class="meander" style="width:72px"></div>`}
    </div>
    ${below && html`<button class="latest" title="To the newest" aria-label="To the newest" onClick=${down}><${Icon} name="arrow-up" size=${16} /></button>`}
    ${now.away ? html`<p class="dim" style="padding:0 18px 10px">${name} is away: ${now.away.name} is off. What you write here is kept, and ${name} hears it when that machine is back.</p>` : !able ? html`<p class="dim" style="padding:0 18px 10px">No machine is on, so nobody can answer now.</p>` : null}
    <${Say} first where=${`${overview.me.id} ${path}`} hint=${`Message ${name}`} busy=${!able && !now.away} onSay=${async (text) => { near.current = true; const ok = await act('POST', path, { text }); again(); return ok; }} />`;
}
