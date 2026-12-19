// The agents of a project, above its board: the leads you talk to, and the workers.
import { html, Icon, Helmet, whoIcon, remembered, atWork, mayChange, mayRule } from './lib.js';
import { tints, leadNow, withLead } from './leads.js';

// Who it is, as a small picture: a lead has the helmet in its own colour. The eyes say how it is now, when that is known.
export const Face = ({ who, team, size = 16, state = '', cls = '' }) => {
  const tint = tints(team)[who.id];
  return tint ? html`<span class="face tint-${tint} ${state}"><${Helmet} size=${size * 1.3} /></span>` : html`<${Icon} name=${whoIcon(who)} size=${size} cls=${cls} />`;
};

export const youCan = (project) => (mayChange(project)
  ? 'You can write tickets and documents, comment on tickets, answer most questions of sessions, and speak to a session at work that is not a lead.'
  : 'You can read along here, and comment on tickets.');

function Workers({ project, sessions }) {
  const [shut, setShut] = remembered('workers.shut', innerWidth <= 760);
  const workers = project.team.filter((one) => one.kind === 'agent' && !one.lead);
  const of = (list) => [list.filter(atWork).length, list.filter((s) => s.state === 'waiting').length];
  const say = ([busy, waits]) => html`${busy > 0 && html`<span>${busy} at work</span>`}${waits > 0 && html`<span class="c-bronze">${waits} ${waits === 1 ? 'waits' : 'wait'} for ${mayRule(project) ? 'you' : 'an answer'}</span>`}`;
  const runs = sessions.filter((s) => s.lead_of === null && workers.some((one) => one.id === s.who.id));
  if (!workers.length) return null;
  return html`<div class="workers"><button aria-expanded=${String(!shut)} onClick=${() => setShut(!shut)}><${Icon} name=${shut ? 'chevron-right' : 'chevron-down'} size=${13} />Work by themselves${shut && html`<span>${workers.length} ${workers.length === 1 ? 'agent' : 'agents'}</span>${say(of(runs))}`}</button>
    ${!shut && workers.map((one) => html`<a key=${one.id} href=${`/p/${project.id}/sessions`}><${Helmet} size=${14} />${one.name}${say(of(runs.filter((s) => s.who.id === one.id)))}</a>`)}</div>`;
}

// `open`: the lead whose conversation shows. `aside`: something else is open on the page, so a phone leaves this out.
export function Crew({ project, sessions, asks, me, machines, here, open, aside }) {
  const leads = project.team.filter((one) => one.lead);
  const colours = tints(project.team);
  const on = machines.some((m) => m.on);
  return html`<section class="crew ${aside ? 'aside' : ''}" aria-label="The agents of this project">
    ${mayRule(project) ? html`<nav class="leads" aria-label="Talk to">${leads.map((lead) => { const now = leadNow(lead, { sessions, asks, me, on, machines });
        return html`<a key=${lead.id} class="lead tint-${colours[lead.id]} ${now.state} ${open === lead.id ? 'on' : ''}" href=${withLead(here, lead.id)} title=${[lead.name, lead.about].filter(Boolean).join(': ')} aria-current=${open === lead.id ? 'true' : undefined}><${Helmet} size=${30} /><div class="grow"><div class="named"><b>${lead.name}</b><span class="now"><span class="dot ${now.state}"></span>${now.words}</span></div><p>${lead.about || 'A lead this project added'}</p></div></a>`; })}</nav>`
      : html`<p class="dim">Only the owner can talk to the leads of this project for now. ${youCan(project)}</p>`}
    <${Workers} project=${project} sessions=${sessions} /></section>`;
}
