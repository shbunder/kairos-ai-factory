// The leads of a project: who they are, and the tabs by which you choose whom you talk to.
import { html, Strip, Icon, Helmet, whoIcon, mayChange } from './lib.js';
import { leadNow, withLead } from './leads.js';

// Who it is, as a small picture: a lead has the helmet in its own colour.
export const Face = ({ who, team, size = 16, cls = '' }) => {
  const tint = who.colour || team.find((one) => one.id === who.id)?.colour;
  return tint ? html`<span class="face tint-${tint}"><${Helmet} size=${size * 1.3} /></span>` : html`<${Icon} name=${whoIcon(who)} size=${size} cls=${cls} />`;
};

export const youCan = (project) => (mayChange(project)
  ? 'You can write tickets and documents, comment on tickets, answer most questions of sessions, and speak to a session at work that is not a lead.'
  : 'You can read along here, and comment on tickets.');

const WAITS = { waiting: 'wants', working: 'live', off: 'away' };

// One tab for each lead, in the panel where you talk to them. `open`: whose conversation shows below.
export function Tabs({ project, sessions, asks, me, machines, here, open, add }) {
  const on = machines.some((m) => m.on);
  return html`<${Strip} label="Leads" open=${open}>${project.team.filter((one) => one.lead).map((lead) => { const { state, words } = leadNow(lead, { sessions, asks, me, on, machines });
    return html`<a key=${lead.id} class="tab ${open === lead.id ? 'on' : ''}" href=${withLead(here, lead.id)} title=${`${lead.about ? `${lead.about}. ` : ''}${words}`} aria-label=${`${lead.name}. ${words}`} aria-current=${open === lead.id ? 'true' : undefined}><span class="pic ${WAITS[state] || ''}"><${Face} who=${lead} size=${12} /></span>${lead.name}</a>`; })}<//><button class="tool" title="Add a lead" aria-label="Add a lead" onClick=${add}><${Icon} name="plus" size=${15} /></button>`;
}
