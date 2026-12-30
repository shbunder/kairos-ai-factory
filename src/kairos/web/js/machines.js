// The machines and the Claude plans they use, each as a row in the settings, and in short on the page At work.
import { html, ago, day, moment } from './lib.js';
import { Row } from './rows.js';

// As whom a machine's sessions run, in plain words. The hub says which words each viewer may see: `owner` for
// the owner, `person` for anybody else. Any other word is not known.
const RUN_AS = {
  owner: 'The sessions on this machine run as you. They can read your files, your keys and your sign-in, and the files of other sessions.',
  person: "The sessions on this machine run as the person whose machine it is, so what a session can read is that person's.",
  user: 'The sessions on this machine run as a Linux user of its own, not as the owner. What a session can read is what that user can read: its own files, its own sign-in and keys, and those of the other sessions.',
};
const RUN_AS_NOT_KNOWN = 'This runner does not say as whom its sessions run, so Kairos does not know.';
// The hours a machine keeps for the commands of jobs of any project, in words: each from its start, for its minutes,
// with the project and the job, newest first. `kept` is what the hub gives a machine as `kept`.
const keptWords = (kept) => kept.map((k) => `${moment(k.started)} for ${k.minutes} min, ${k.project_name}: ${k.line}${k.open ? ' (at work)' : ''}`).join('; ');

// The row of a machine says what is about the machine: whether it is on, how many of its places are taken and what is
// wrong with it. Open, also its version, as whom its sessions run and what it offers. The Claude plan is not on it: see
// Plans. `kairos`: the factory's own version. With it, the row also says which version the runner has. `taken`: how many
// sessions work there now.
function Machine({ m, kairos, taken }) {
  const ends = m.report.signed_in_until;
  const days = ends && (ends - Date.now() / 1000) / 86400;
  const word = m.report.run_as;
  const runs = Object.hasOwn(RUN_AS, word) ? RUN_AS[word] : RUN_AS_NOT_KNOWN;
  const stands = m.refused ? 'Refused: it gets no work' : m.on ? 'On' : m.seen ? `Off, last seen ${ago(m.seen)}` : 'Never seen';
  const room = m.on && !m.refused && Number.isInteger(m.report.room) ? m.report.room : null;
  const says = html`<span class=${m.on && !m.refused ? '' : 'c-trouble'}>${stands}</span>${m.report.trouble && html`<span class="c-trouble">. ${m.report.trouble}</span>`}${days < 7 && html`<span class=${days < 3 ? 'c-trouble' : 'c-bronze'}>. Its Claude sign-in ends ${day(ends)}</span>`}`;
  return html`<${Row} cls="machine" title=${m.name} says=${says} now=${room !== null && `${taken} of ${room} ${room === 1 ? 'place' : 'places'} taken`}>
    ${days < 7 && html`<p>To sign in again, run on this machine: <span class="mono">claude auth login</span></p>`}
    ${m.refused && html`<p>${m.refused.split('`').map((part, i) => (i % 2 ? html`<span class="mono">${part}</span>` : part))}</p>`}
    ${(m.report.system || (kairos && m.report.runner)) && html`<p class="dim">${[m.report.system, kairos && m.report.runner && `Kairos ${m.report.runner}`].filter(Boolean).join(', ')}</p>`}
    ${m.seen && html`<p class="dim">${runs}</p>`}
    ${m.seen && html`<${Places} report=${m.report} />`}
    ${m.kept?.length > 0 && html`<p class="dim">Hours kept here for the commands of jobs, which no Claude session takes: ${keptWords(m.kept)}.</p>`}<//>`;
}

// What the runner says of its places: the sessions it takes at once, the jobs at once, and what it offers outside
// itself. A runner that says none of them is shown without them, as it was.
function Places({ report }) {
  const room = Number.isInteger(report.room) ? report.room : null;
  const horae = Number.isInteger(report.horae) ? report.horae : null;
  const outside = Object.values(report.where || {}).filter((w) => w.far).map((w) => w.place);
  const parts = [
    room !== null && `${room} ${room === 1 ? 'place' : 'places'} for sessions`,
    horae !== null && `${horae} ${horae === 1 ? 'job' : 'jobs'} at once`,
    report.where && (outside.length ? `Also offers ${outside.join(', ')}, outside itself` : 'Works on this machine only'),
  ].filter(Boolean);
  return parts.length ? html`<p class="dim">${parts.join('. ')}.</p>` : null;
}

// The Claude plans, once for each account: the machines that use one are named with its numbers. The numbers are the
// newest reading of the machines that are on. With none on, they are the newest there is, and it says from when. The row
// has the window of the week; open, it shows every one.
export const Plans = ({ plans }) => plans.map((p) => {
  const week = p.plan.find((line) => /week/i.test(line.title)) || p.plan[0];
  const by = `${p.machines.length > 1 ? 'Shared by' : 'Used by'} ${p.machines.map((m) => `${m.name}${m.on ? '' : ' (off)'}`).join(', ')}.`;
  const name = (line) => line.title.replace('Current ', '').replace(/^./, (c) => c.toUpperCase());
  return html`<${Row} key=${p.machines.map((m) => m.id).join()} cls="plan" title=${/week/i.test(week?.title) ? 'Used this week' : 'Used'} says=${`${week?.resets ? `Starts again ${week.resets}. ` : ''}${by}`} now=${week && html`<b class=${week.percent >= 90 ? 'c-trouble' : 'c-text'}>${week.percent}%</b>`}>
    ${p.plan.map((line) => html`<div class="meter ${line.percent >= 90 ? 'full' : line.percent >= 75 ? 'high' : ''}"><div class="row"><span class="cut grow">${name(line)}</span><span>${line.percent}%</span></div><i><b style=${`width:${Math.min(100, line.percent)}%`}></b></i>${line.resets && html`<small>Starts again ${line.resets}</small>`}</div>`)}
    ${p.from && html`<p class="dim">The numbers are from ${moment(p.from)}. No machine that uses this plan is on.</p>`}<//>`;
});

// A session in a place outside its machine takes none of the machine's own.
export const Machines = ({ machines, sessions, kairos }) => machines.map((m) => html`<${Machine} key=${m.id} m=${m} kairos=${kairos} taken=${sessions.filter((s) => s.machine === m.id && !s.place).length} />`);

// The same in short, on the page At work: a line for each machine, and one for each plan with all its limits.
export function MachineLines({ machines, plans }) {
  return html`<div class="lines">${machines.map((m) => html`<div class="row" key=${m.id}><span class="dot ${m.refused ? 'failed' : m.on ? 'on' : 'off'}"></span><b>${m.name}</b><span class=${m.on && !m.refused ? 'dim' : 'c-trouble'}>${m.refused ? 'Refused: it gets no work' : m.on ? 'On' : m.seen ? `Off since ${moment(m.seen)}` : 'Never seen'}</span></div>`)}
    ${plans.map((p) => html`<div class="row" key=${p.machines.map((m) => m.id).join()}><b>Plan</b><span class="dim">${p.plan.map((line, i) => html`${i > 0 && ', '}<span class=${line.percent >= 90 ? 'c-trouble' : ''}>${line.title.replace('Current ', '')} ${line.percent}% used</span>${line.resets && `, starts again ${line.resets}`}`)}${plans.length > 1 && `. Used by ${p.machines.map((m) => m.name).join(', ')}`}</span></div>`)}</div>`;
}
