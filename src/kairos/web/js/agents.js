// The agents of a project, as rows: with which model each thinks, how many work at once, where, and what each is told.
import { html, useState, useEffect, call } from './lib.js';
import { programs, offersOf, noEffortIn } from './places.js';
import { TITLES } from './unsaved.js';
import { Row, Part, Adder } from './rows.js';

export const idOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');
export const hasTickets = (one) => one.id !== 'orchestrator';
// What the agents that come with Kairos do. Of another one its name says it.
const DOES = { orchestrator: 'Hands out the tickets and answers you', builder: 'Writes the code', reviewer: 'Judges what a builder made', sweeper: 'Does the jobs' };

// What an agent is told, in its row: the project's own text, or the one Kairos brings. `loose`: what is typed and not
// saved yet, by id, and `keep` changes that (settings.js).
export function RoleText({ project, one, loose, keep }) {
  const id = `role ${one.id}`;
  const [role, set] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { call('GET', `projects/${project.id}/roles/${one.id}`).then(set, (problem) => setError(problem.message)); }, [one.id]);
  if (error) return html`<p class="c-trouble">${error}</p>`;
  if (!role) return null;
  const mine = loose[id]?.value;
  const type = (text) => keep(id, text === role.text ? null : {
    name: `What ${one.name} is told`, value: { text, version: mine?.version ?? role.version }, cannot: text.trim() ? '' : `What ${one.name} is told is empty.`,
    save: async (value) => {
      const saved = await call('PUT', `projects/${project.id}/docs/roles/${one.id}`, { body: value.text, title: `What the ${one.name} is told`, version: value.version });
      set({ text: value.text, version: saved.version });
      return (later) => ({ ...later, version: saved.version });
    },
  });
  return html`<label class="lab"><span>What it is told. ${role.version ? `This project's own text, in the document roles/${one.id}.` : role.text ? 'This text comes with Kairos. Changed and saved here, it becomes this project\'s own.' : 'It has no text yet, and cannot start without one.'}</span>
    <textarea class="field code" rows="14" aria-label=${`What ${one.name} is told`} value=${mine ? mine.text : role.text} onInput=${(e) => type(e.target.value)}></textarea></label>`;
}

// The button that shows that text.
export function Told(props) {
  const [reading, set] = useState(!!props.loose[`role ${props.one.id}`]);
  return reading ? html`<${RoleText} ...${props} />` : html`<div class="set-does"><button type="button" class="btn" onClick=${() => set(true)}>What it is told</button></div>`;
}

// Works with: the programs the machines offer, for the project or for one worker. Shown where there is a choice.
const worksOffered = (machines, runs) => {
  const all = programs(machines);
  return all.length > 1 || (!!runs && !all.includes(runs));
};
const Program = ({ label, value, none, machines, set }) => html`<select class="field" aria-label=${label} value=${value || ''} onChange=${(e) => set(e.target.value)}>${none && html`<option value="">${none}</option>`}${[...new Set([...programs(machines), value].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select>`;

// A menu of one agent: nothing chosen, what is offered, and a value set already that is not offered, as it is.
const Choice = ({ label, none, offered, kept, value, set }) => html`<select class="field" aria-label=${label} value=${value || ''} onChange=${(e) => set(e.target.value)}><option value="">${none}</option>${offered.map(([id, name]) => html`<option key=${id} value=${id}>${name}</option>`)}${[...new Set([kept, value])].filter((x) => x && !offered.some(([id]) => id === x)).map((x) => html`<option key=${x} value=${x}>${x}</option>`)}</select>`;

// One agent with some fields changed. What goes back to nothing, and was never said before, is left out again: so a
// choice that was taken back is no change.
export function changedAgent(one, fields, before) {
  const next = { ...one, ...fields };
  for (const name of ['model', 'effort', 'runs', 'cloud']) if (!next[name] && !(name in before)) delete next[name];
  return next;
}

export function Agents({ project, s, set, machines, one, loose, keep }) {
  const [open, press, show] = one;
  const change = (who, fields) => set({ ...s, agents: s.agents.map((x) => (x === who ? changedAgent(x, fields, before(who)) : x)) });
  // As the hub has it: what was set stays in its menu until another choice is saved.
  const before = (who) => project.settings.agents.find((x) => x.id === who.id) || {};
  const cannot = (name) => (!idOf(name) ? 'Its name needs a letter.' : [...s.agents, ...project.team].some((x) => x.id === idOf(name)) ? 'There is one with this name.' : '');
  const add = (name) => { set({ ...s, agents: [...s.agents, { id: idOf(name), name, at_once: 0 }] }); show(idOf(name)); };
  // The place outside a machine, as the runners say it is called: the factory names none.
  const outside = machines.flatMap((m) => Object.values(m.report?.where || {}).filter((w) => w.far).map((w) => w.place))[0] || 'a place outside the machine';
  // What an empty Model comes to, per machine that says so.
  const models = machines.filter((m) => m.report?.agents).map((m) => `${m.report.model === '' ? 'none chosen, so Claude Code decides' : m.report.model || 'not reported'} on ${m.name}`).join(', ');
  const flat = noEffortIn(machines);
  const offers = (who) => offersOf(machines, who.runs || s.agent);
  const thinks = (who) => [who.model ? offers(who).models.find(([id]) => id === who.model)?.[1] || who.model : 'The machine\'s model', who.effort].filter(Boolean).join(', ');
  const says = (who) => [DOES[who.id], who.runs && `Works with ${who.runs}`, who.at_once > 0 && `At most ${who.at_once} at once`, who.cloud && `May work in ${outside}`].filter(Boolean).join('. ');
  return html`${worksOffered(machines, s.agent) && html`<${Row} title=${TITLES.agent} says="For each agent that names none" now=${s.agent} open=${open === '@agent'} press=${press('@agent')}>
      <${Program} label="Coding agent, for the project" value=${s.agent} machines=${machines} set=${(agent) => set({ ...s, agent })} />
      <p class="dim">Kairos picks the machine it runs on, and says why on each ticket.</p><//>`}
    <${Part}>${s.agents.map((who) => html`<${Row} key=${who.id} title=${who.name || who.id} says=${says(who)} now=${thinks(who)} open=${open === who.id} press=${press(who.id)}>
      <div class="pair">
        <label class="lab"><span>Name</span><input class="field" aria-label=${`Name of ${who.id}`} value=${who.name} onInput=${(e) => change(who, { name: e.target.value })} /></label>
        ${worksOffered(machines, who.runs) && html`<label class="lab"><span>Works with</span><${Program} label=${`Coding agent of ${who.name}`} none="As the project" value=${who.runs} machines=${machines} set=${(runs) => change(who, { runs })} /></label>`}
        ${hasTickets(who) && html`<label class="lab"><span>At most this many at once</span><input class="field" type="number" min="0" placeholder="Any" aria-label=${`How many ${who.name} does at once`} value=${who.at_once || ''} onInput=${(e) => change(who, { at_once: Number(e.target.value) })} /></label>`}
        <label class="lab"><span>Model</span><${Choice} label=${`Model of ${who.name}`} none="The machine's own choice" offered=${offers(who).models} kept=${before(who).model} value=${who.model} set=${(model) => change(who, { model })} /></label>
        <label class="lab"><span>Effort: how hard it thinks</span><${Choice} label=${`Effort of ${who.name}`} none="The agent's own default" offered=${offers(who).efforts.map((x) => [x, x])} kept=${before(who).effort} value=${who.effort} set=${(effort) => change(who, { effort })} /></label>
      </div>
      ${!who.model && models && html`<p class="dim">The machine's own choice is the model chosen in Claude Code there: ${models}.</p>`}
      ${hasTickets(who) && html`<label class="row tick"><input type="checkbox" aria-label=${`${who.name} may also work outside its machine`} checked=${!!who.cloud} onChange=${(e) => change(who, { cloud: e.target.checked })} /><span>May also work in ${outside}: it goes there first, while there is a place.${flat.length > 0 ? ` ${flat.join(' and ')} takes no effort from here.` : ''}</span></label>`}
      <${Told} project=${project} one=${who} loose=${loose} keep=${keep} />
      ${hasTickets(who) && html`<div class="set-does"><button type="button" class="btn quiet stop" aria-label=${`Remove ${who.name}`} onClick=${() => { set({ ...s, agents: s.agents.filter((x) => x !== who) }); keep(`role ${who.id}`, null); show(''); }}>Remove</button></div>`}<//>`)}
      <${Adder} word="Add an agent" label="Name of a new agent" hint="Name, such as Translator" cannot=${cannot} add=${add} /><//>`;
}
