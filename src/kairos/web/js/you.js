// The settings that belong to no project: this device and the machines, the people, and Claude Code with its keys. What
// is chosen here takes effect at once.
import { html, useState, useEffect, useData, act, ago, day, Copy, Dialog, Switch, toast, atWork } from './lib.js';
import { Machines, Plans } from './machines.js';
import { NewKey } from './connect.js';
import { outsidePlaces, outsideWords } from './places.js';
import { SUPPORTED, turnOn, turnOff } from './push.js';
import { Row, Flat, Picks, Part } from './rows.js';

// What the notices switch says, by what this browser allows.
const NOTICE = {
  none: 'This browser cannot send them. On an iPhone, add Kairos to the Home Screen and open it from there.',
  denied: 'This browser blocks them. Allow notifications for this site first.',
  default: 'Works also when Kairos is closed. On an iPhone, open Kairos from the Home Screen and turn it on there.',
  granted: 'Works also when Kairos is closed. On an iPhone, open Kairos from the Home Screen and turn it on there.',
};

export function You({ overview, look, setLook }) {
  const { owner, name } = overview.me;
  const [making, setMaking] = useState(false);
  const [note, setNote] = useState(SUPPORTED ? Notification.permission : 'none');
  // Turns this device's notices on or off. Turning on asks the browser's permission first.
  const switchOn = async (on) => {
    try {
      if (on) { const said = await turnOn(); setNote(said); setLook({ ...look, notify: said === 'granted' }); }
      else { await turnOff(); setLook({ ...look, notify: false }); }
    } catch (problem) { toast.say(problem.message, 'trouble'); }
  };
  const out = async () => { await act('POST', 'sign-out'); location.assign('/'); };
  const away = overview.sessions.filter((s) => atWork(s, overview.machines));
  const rooms = outsidePlaces(overview.machines).length > 0;
  const outside = outsideWords(away, overview.outside_places).trim();
  return html`<${Part} title="This device">
      <${Flat} title="Look"><${Picks} label="Look" value=${look.theme} of=${[['device', 'As the device'], ['light', 'Light'], ['dark', 'Dark']]} set=${(theme) => setLook({ ...look, theme })} /><//>
      <${Flat} title="Side of the talk"><${Picks} label="Side of the talk" value=${look.right ? 'left' : 'right'} of=${[['left', 'Left'], ['right', 'Right']]} set=${(side) => setLook({ ...look, right: side === 'left' })} /><//>
      ${owner && html`<${Flat} title="Tell me on this device when I am needed" says=${html`When a question or a permission holds up work, of every question of an orchestrator, and once when a project has stood still for half an hour. Nothing else is sent. ${NOTICE[note]}`}>${note !== 'none' && html`<${Switch} label="Notices" on=${look.notify && note === 'granted'} set=${switchOn} />`}<//>`}
      <${Flat} title=${owner ? 'You are signed in as the owner' : `You are here as ${name}`} says=${!owner && 'That name stands under what you do.'}>${owner ? html`<button type="button" class="btn" onClick=${out}>Sign out on this device</button>` : html`<a class="btn" href="/cdn-cgi/access/logout" target="_self">Sign out</a>`}<//>
    <//>
    ${(owner || overview.machines.length > 0) && html`<${Part} title="Machines">
      ${overview.machines.length ? html`<${Machines} machines=${overview.machines} sessions=${away} kairos=${owner && overview.version} />` : html`<p class="dim">Work happens on your own machines, under your own Claude sign-in. Each one calls the factory; the factory never calls a machine.</p>`}
      ${owner && rooms && html`<${OutsidePlaces} machines=${overview.machines} places=${overview.outside_places} says=${outsideWords(away).trim()} />`}
      ${!(owner && rooms) && outside && html`<p class="dim">${outside}</p>`}
      ${owner && overview.version && html`<p class="dim">The factory runs Kairos ${overview.version}. A machine with another version gets work too, as long as the two understand each other. When they do not, the machine says so here, with what to do.</p>`}
      ${owner && html`<button type="button" class="btn add-set" onClick=${() => setMaking(true)}>Connect a computer</button>`}<//>`}
    ${overview.plans?.length > 0 && html`<${Part} title=${overview.plans.length > 1 ? 'Claude plans' : 'Claude plan'}><${Plans} plans=${overview.plans} /><//>`}
    ${making && html`<${NewKey} owner=${owner} close=${() => setMaking(false)} />`}`;
}

// How many sessions work at once in a place outside the machines, through all machines
// together. Shown once a machine that is on offers such a place. Saved when the number is changed.
function OutsidePlaces({ machines, places, says }) {
  const where = outsidePlaces(machines);
  const [n, setN] = useState(places);
  useEffect(() => setN(places), [places]);
  // An emptied field is no number: the one that is kept stands again. Read as 0, nothing would go there.
  const save = async (typed) => { const value = Number(typed); if (typed === '') setN(places); else if (Number.isInteger(value) && value !== places && await act('PUT', 'outside-places', { places: value })) toast.say('Saved'); };
  return html`<${Row} cls="outside-places" title=${`Sessions at once in ${where.join(', ')}`} says=${says} now=${String(places)}>
    <input id="outside-places" class="field few" aria-label=${`Sessions at once in ${where.join(', ')}`} type="number" min="0" max="100" step="1" value=${n} onInput=${(e) => setN(e.target.value)} onChange=${(e) => save(e.target.value)} />
    <p class="dim">A worker you let work there goes there first. A machine takes what needs it, and what does not fit there. A ticket with the need <code>machine</code> stays on a machine: its workers must ask you something. The number is saved when you leave the field.</p><//>`;
}

// Who the owner let in, and to which projects.
const ROLES = [['', 'Not in it'], ['member', 'Member'], ['guest', 'Guest']];

export function People({ projects }) {
  const { data, again } = useData('people', '', ['people']);
  const [inviting, setInviting] = useState(false);
  if (!data) return null;
  const put = async (one, project, role) => { if (await act('PUT', `people/${one.id}/projects/${project.id}`, { role })) toast.say('Saved'); again(); };
  const end = async (one) => { if (confirm(`End the invitation of ${one.name}? They cannot sign in any more, from now on.`)) { await act('DELETE', `people/${one.id}`); again(); } };
  const isIn = (one) => ['member', 'guest'].map((role) => [role, projects.filter((p) => one.projects[p.id] === role).map((p) => p.name)]).filter(([, names]) => names.length)
    .map(([role, names], i) => `${i ? role : role[0].toUpperCase() + role.slice(1)} of ${names.join(', ')}`).join(', ');
  return html`${!data.can_come && html`<p class="c-trouble set-text">Nobody you invite can sign in yet. That goes through Cloudflare Access, which is not set up for this factory.</p>`}
    <${Part} title="In this factory">
      <${Flat} title="You"><span class="dim">Owner</span><//>
      ${data.people.map((one) => html`<${Row} key=${one.id} title=${one.name} says=${one.seen ? `Last here ${ago(one.seen)}` : 'Never here yet'} now=${isIn(one) || 'In no project yet'}>
        <p class="dim">Signs in with ${one.address}. A change here counts at once.</p>
        <div class="pair">${projects.map((p) => html`<label class="lab" key=${p.id}><span>${p.name}</span><select class="field" aria-label=${`${one.name} in ${p.name}`} value=${one.projects[p.id] || ''} onChange=${(e) => put(one, p, e.target.value)}>${ROLES.map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select></label>`)}</div>
        <div class="set-does"><button type="button" class="btn quiet stop" onClick=${() => end(one)}>End the invitation</button></div><//>`)}
      <button type="button" class="btn add-set" onClick=${() => setInviting(true)}>Invite somebody</button><//>
    ${inviting && html`<${Invite} close=${() => { setInviting(false); again(); }} />`}`;
}

function Invite({ close }) {
  const [p, set] = useState({ address: '', name: '' });
  const put = (name) => (e) => set({ ...p, [name]: e.target.value });
  return html`<${Dialog} title="Invite somebody" close=${close} onSubmit=${async () => { if (await act('POST', 'people', p)) close(); }}>
    <label class="lab"><span>The address they sign in with</span><input class="field" type="email" value=${p.address} onInput=${put('address')} /></label>
    <label class="lab"><span>Their name. It stands under everything they do.</span><input class="field" value=${p.name} onInput=${put('name')} /></label>
    <p class="dim">Kairos sends no message. Let the address in at Cloudflare Access too, add them to a project here, and tell them where this page is.</p>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!p.address.trim() || !p.name.trim()}>Invite</button></div><//>`;
}

// What ending a key does, asked before it ends.
const ending = (k) => k.kind !== 'owner' ? `End the key for ${k.name}? Whatever uses it stops working at once.`
  : k.here ? `End the key ${k.name}? This browser is signed in with it. To sign in again you need another key of yours.`
  : `End your key ${k.name}? It no longer signs in, and every browser signed in with it is out at once.`;
const KIND = { owner: 'To sign in here', machine: 'Of a machine', agent: 'For Claude Code' };

// `makes`: whether they may make a key at all. A guest may not, but may still have one from before.
export function ClaudeCode({ overview, makes }) {
  const { owner } = overview.me;
  const { data: keys, again } = useData('keys', '', ['machines', 'keys', 'people']);
  const [making, setMaking] = useState(false);
  const end = async (k) => { if (confirm(ending(k))) { await act('DELETE', `keys/${k.id}`); again(); } };
  const only = (k) => k.kind === 'owner' && keys.filter((one) => one.kind === 'owner').length < 2;
  return html`${makes && html`<${Part} title="On your own computer"><div class="set-text">
        <p>Run this once on a computer that joined Kairos, and give it a key from below. After it, every Claude session you open there yourself can read and change tickets and documents${owner ? ', and can bring a new project in' : ', in the projects you are a member of, under your name'}.</p><${Copy} text="kairos connect" />
        <p class="dim">A computer that did not join needs another line: <i>Make a key</i> shows it.</p>
        <p>The plugin does not renew itself. To bring the newest to a computer that has it, run this there, and then open its Claude sessions again. It needs no key.</p><${Copy} text="claude plugin marketplace update kairos && claude plugin update kairos@kairos" /></div><//>`}
    <${Part} title="Keys">
      ${keys && !keys.length && html`<p class="dim">You have no keys.</p>`}
      ${(keys || []).map((k) => html`<${Row} key=${k.id} cls="key" title=${html`${k.name}${k.here && html` <span class="chip">This browser</span>`}`} says=${`${KIND[k.kind]}${k.project ? `, ${k.project} only` : ''}${owner && k.whose ? `, of ${k.whose}` : ''}`} now=${k.used ? `Used ${ago(k.used)}` : 'Never used'}>
        <p class="dim">Made ${day(k.created)}.${only(k) ? ' It is your only key to sign in, so it cannot be ended.' : ''}</p>
        ${!only(k) && html`<div class="set-does"><button type="button" class="btn quiet stop" onClick=${() => end(k)}>End this key</button></div>`}<//>`)}
      ${makes && html`<button type="button" class="btn add-set" onClick=${() => setMaking(true)}>Make a key</button>`}<//>
    ${making && html`<${NewKey} owner=${owner} forWork=${false} close=${() => { setMaking(false); again(); }} />`}`;
}
