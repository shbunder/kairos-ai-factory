// The leads of a project: the one place where you choose whom you talk to. It stands beside every page of the project.
import { html, Icon, Helmet, whoIcon, mayChange, mayRule } from './lib.js';
import { tints, leadNow, withLead } from './leads.js';

// Who it is, as a small picture: a lead has the helmet in its own colour. The eyes say how it is now, when that is known.
export const Face = ({ who, team, size = 16, state = '', cls = '' }) => {
  const tint = tints(team)[who.id];
  return tint ? html`<span class="face tint-${tint} ${state}"><${Helmet} size=${size * 1.3} /></span>` : html`<${Icon} name=${whoIcon(who)} size=${size} cls=${cls} />`;
};

export const youCan = (project) => (mayChange(project)
  ? 'You can write tickets and documents, comment on tickets, answer most questions of sessions, and speak to a session at work that is not a lead.'
  : 'You can read along here, and comment on tickets.');

// `open`: the lead whose conversation shows. A click on that one closes it again.
export function Leads({ project, sessions, asks, me, machines, here, open, close, add }) {
  if (!mayRule(project)) return null; // others cannot start a lead yet
  const colours = tints(project.team);
  const on = machines.some((m) => m.on);
  const shut = (e) => { e.preventDefault(); e.stopPropagation(); close(); };
  return html`<nav class="leads" aria-label="Talk to"><span class="cap" aria-hidden="true">Talk to</span>
    ${project.team.filter((one) => one.lead).map((lead) => { const now = leadNow(lead, { sessions, asks, me, on, machines });
      return html`<a key=${lead.id} class="lead tint-${colours[lead.id]} ${now.state} ${open === lead.id ? 'on' : ''}" href=${withLead(here, lead.id)} title=${[lead.name, lead.about].filter(Boolean).join(': ')} aria-current=${open === lead.id ? 'true' : undefined} onClick=${open === lead.id ? shut : undefined}><${Helmet} size=${28} /><b>${lead.name}</b><span class="now">${now.words}</span></a>`; })}
    <button class="lead more" title="Add a lead" onClick=${add}><${Icon} name="plus" size=${18} /><span>Add a lead</span></button></nav>`;
}
