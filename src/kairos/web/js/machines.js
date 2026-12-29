// The machines and the Claude plans they use, each as a card. They stand in the settings.
import { html, Icon, MACHINE, ago, day, moment } from './lib.js';

// As whom a machine's sessions run, in plain words. The hub says which words each viewer may see: `owner` for
// the owner, `person` for anybody else. Any other word is not known.
const RUN_AS = {
  owner: 'The sessions on this machine run as you. They can read your files, your keys and your sign-in, and the files of other sessions.',
  person: "The sessions on this machine run as the person whose machine it is, so what a session can read is that person's.",
  user: 'The sessions on this machine run as a Linux user of its own, not as the owner. What a session can read is what that user can read: its own files, its own sign-in and keys, and those of the other sessions.',
};
const RUN_AS_NOT_KNOWN = 'This runner does not say as whom its sessions run, so Kairos does not know.';
// The hours a machine keeps for the command lines of any project, in words: each from its start, for its minutes,
// with the project and the line, newest first. `kept` is what the hub gives a machine as `kept`.
const keptWords = (kept) => kept.map((k) => `${moment(k.started)} for ${k.minutes} min, ${k.project_name}: ${k.line}${k.open ? ' (at work)' : ''}`).join('; ');

// A machine's card says what is about the machine: on or off, its version, as whom its sessions run, and when its
// sign-in ends. The Claude plan is not on it: see Plan.
// `kairos`: the factory's own version. With it, the card also says which version the runner has.
export function Machine({ m, kairos }) {
  const ends = m.report.signed_in_until;
  const days = ends && (ends - Date.now() / 1000) / 86400;
  const word = m.report.run_as;
  const runs = Object.hasOwn(RUN_AS, word) ? RUN_AS[word] : RUN_AS_NOT_KNOWN;
  return html`<article class="machine ${m.on || m.refused ? '' : 'off'}">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name=${MACHINE[m.kind] || 'server'} size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">${m.name}</h3><div class="row dim" style="gap:6px;"><span class="dot ${m.refused ? 'failed' : m.on ? 'on' : 'off'}"></span><span class="cut">${m.refused ? 'Refused' : m.on ? m.report.system || 'On' : m.seen ? `Off, last seen ${ago(m.seen)}` : 'Never seen'}</span></div></div></div>
    ${m.report.trouble && html`<p class="c-trouble">${m.report.trouble}</p>`}
    ${days < 7 && html`<p class="row ${days < 3 ? 'c-trouble' : 'c-bronze'}" style="align-items:flex-start"><${Icon} name="key-round" size=${14} /><span>The Claude sign-in here ends ${day(ends)}. On this machine, run: <span class="mono">claude auth login</span></span></p>`}
    ${m.refused
      ? html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>It gets no work: ${m.refused.split('`').map((part, i) => (i % 2 ? html`<span class="mono">${part}</span>` : part))}</span></p>`
      : kairos && m.report.runner && html`<p class="faint">Kairos ${m.report.runner}</p>`}
    ${m.seen && html`<p class="dim">${runs}</p>`}
    ${m.seen && html`<${Places} report=${m.report} />`}
    ${m.kept?.length > 0 && html`<p class="dim">Hours kept here for command lines, which no Claude session takes: ${keptWords(m.kept)}.</p>`}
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
  return parts.length ? html`<p class="dim">${parts.join('. ')}.</p>` : null;
}

// A Claude plan, once for each account: the machines that use it are named beside its numbers. The numbers are the
// newest reading of the machines that are on. With none on, they are the newest there is, and it says from when.
export function Plan({ p }) {
  const names = p.machines.map((m) => `${m.name}${m.on ? '' : ' (off)'}`).join(', ');
  return html`<article class="machine plan">
    <div class="row" style="gap:12px"><span class="logo"><${Icon} name="gauge" size=${22} width=${1.4} /></span><div class="grow"><h3 class="cut">Claude plan</h3><div class="dim cut">Used by ${names}</div></div></div>
    ${p.plan.map((line) => html`<div class="meter ${line.percent >= 90 ? 'full' : line.percent >= 75 ? 'high' : ''}"><div class="row"><span class="cut grow">${line.title.replace('Current ', '').replace(/^./, (c) => c.toUpperCase())}</span><span>${line.percent}%</span></div><i><b style=${`width:${Math.min(100, line.percent)}%`}></b></i>${line.resets && html`<small>Starts again ${line.resets}</small>`}</div>`)}
    ${p.from && html`<p class="dim">The numbers are from ${moment(p.from)}. No machine that uses this plan is on.</p>`}
  </article>`;
}

// The Claude plans, each once, and then the machines.
export function Machines({ machines, plans, kairos }) {
  return html`<div class="machines">${plans.map((p) => html`<${Plan} key=${p.machines.map((m) => m.id).join()} p=${p} />`)}${machines.map((m) => html`<${Machine} key=${m.id} m=${m} kairos=${kairos} />`)}</div>`;
}

// The same in short, on the page At work: a line for each machine, and one for each plan with all its limits.
export function MachineLines({ machines, plans }) {
  return html`<div class="lines">${machines.map((m) => html`<div class="row" key=${m.id}><span class="dot ${m.refused ? 'failed' : m.on ? 'on' : 'off'}"></span><b>${m.name}</b><span class=${m.on && !m.refused ? 'dim' : 'c-trouble'}>${m.refused ? 'Refused: it gets no work' : m.on ? 'On' : m.seen ? `Off since ${moment(m.seen)}` : 'Never seen'}</span></div>`)}
    ${plans.map((p) => html`<div class="row" key=${p.machines.map((m) => m.id).join()}><b>Plan</b><span class="dim">${p.plan.map((line, i) => html`${i > 0 && ', '}<span class=${line.percent >= 90 ? 'c-trouble' : ''}>${line.title.replace('Current ', '')} ${line.percent}% used</span>${line.resets && `, starts again ${line.resets}`}`)}${plans.length > 1 && `. Used by ${p.machines.map((m) => m.name).join(', ')}`}</span></div>`)}</div>`;
}
