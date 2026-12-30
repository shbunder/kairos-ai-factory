// What can be done with a press, once for the whole page: the buttons (`Does`) and Kairos's field (`toDo`) both read this
// list, so they have the same names, the same rules and the same way to the hub. A new button goes in here, and is then
// in both; tests/test_doing.py names the few that are not, and why.
//
// Of each act: `word` is what its button says, `title` its whole name in the field, and `also` other words it is found
// by. `may` says who may do it, and when; the hub decides, and says so when it refuses. `does` does it. `asks` is there
// when it stops or changes something: what happens to the work, and the word that does it. The field asks that before;
// a button only where `sure` is set. `said` is what the field says afterwards. `on` finds, from what somebody looks at, what it can be done with; `near` is 0 for
// the very thing they look at, 1 for the project or the page around it, and 2 for the rest.
import { html, useState, useEffect, act, go, Icon, mayChange, mayRule, STATE_WORDS, offMachine, toast } from './lib.js';
import { give, resume, whole, working, divide } from './pillar.js';
import { opens } from './opened.js';
import { answerWords } from './face.js';
import { span } from './timeline.js';

const OVER = ['ended', 'failed'];
const live = (s) => !OVER.includes(s.state);
const nameOf = (s) => s.who.name.toLowerCase();
const closed = (project, ticket) => project.settings.states.find((s) => s.id === ticket.state)?.column === 'closed';
const board = (project, key) => `/p/${project.id}/board${key ? `/${key}` : ''}`;
const here = ({ project }) => (project ? 2 : 1); // what belongs to no project is not near while you look at one
const looked = (at) => (at.ticket ? [{ on: { project: at.project, ticket: at.ticket, busy: at.sessions.some((s) => s.id === at.ticket.session && live(s)), editing: at.editing }, near: 0 }] : []);
const projectsOf = (at, near = 1) => at.projects.map((project) => ({ on: { project, at }, near: project.id === at.project?.id ? near : 2 }));
const sessionsOf = (at) => at.sessions.map((session) => ({
  on: { session, machines: at.machines, project: at.projects.find((p) => p.id === session.project) },
  near: session.id === at.session || (at.ticket && session.ticket === at.ticket.key && session.project === at.project.id) ? 0 : session.project === at.project?.id ? 1 : 2,
}));
const sharesOf = (at) => whole(Object.fromEntries(at.shares.map((p) => [p.id, p.given])));
const divided = (at) => (at.shares.length ? at.projects.filter((p) => at.shares.some((s) => s.id === p.id)).map((project) => ({ on: { project, owner: at.owner, shares: sharesOf(at) }, near: project.id === at.project?.id ? 1 : 2 })) : []);

// What becomes of the work of a session that is stopped, as floor/sessions.py and floor/rules.py have it.
function stopped({ session: s, project, machines }) {
  if (offMachine(s, machines)) return 'Its machine is off, so it stops once that machine is on again. What it committed stays on its branch.';
  if (s.lead_of !== null) return 'It stops what it does now. What it wrote stays, and it goes on when there is something new for it, or when you talk to it.';
  if (s.schedule) return 'This run ends here. The job runs again at its next time.';
  if (!s.ticket) return 'What it committed stays on its branch. It goes on only when somebody says something to it.';
  return `What it committed stays on its branch. ${s.ticket} stays where it is, and no ${nameOf(s)} takes it by itself: ${mayRule(project) ? 'you or the orchestrator start' : 'the owner or the orchestrator starts'} the next one.`;
}

export const ACTS = {
  answer: {
    word: 'Answer', title: ({ asks }) => answerWords(asks), tone: 'c-bronze',
    on: (at) => (at.asks.length ? [{ on: { asks: at.asks, project: at.project }, near: 0 }] : []),
    may: () => true,
    // On this page when all of them are of this project, else on the home page, where all of them stand.
    does: ({ asks, project }) => (project && asks.every((a) => a.project === project.id) ? opens(`asks ${project.id}`) : opens('answer', '/')),
  },
  start: {
    word: 'Start an agent', title: ({ ticket }) => `Start an agent on ${ticket.key}`, also: 'begin run', on: looked,
    may: ({ project, ticket, busy, editing }) => mayRule(project) && !busy && !editing && !ticket.at_ceiling && !closed(project, ticket),
    does: ({ project, ticket }) => opens(`start ${project.id}/${ticket.key}`, board(project, ticket.key)),
  },
  edit: {
    word: 'Edit', title: ({ ticket }) => `Edit ${ticket.key}`, also: 'change', on: looked,
    may: ({ project, editing }) => mayChange(project) && !editing,
    does: ({ project, ticket }) => opens(`edit ${project.id}/${ticket.key}`, board(project, ticket.key)),
  },
  first: { // on the ticket this is its priority, First
    word: 'First', title: ({ ticket }) => `Do ${ticket.key} first`, also: 'do priority', on: looked,
    may: ({ project, ticket, editing }) => mayChange(project) && !editing && ticket.priority !== 1 && !closed(project, ticket),
    asks: ({ ticket }) => ({ says: `The priority of ${ticket.key} becomes First. Of the tickets that are as far as it is, it gets a free place before those with a lower priority. What is at work goes on.`, yes: 'Do it first' }),
    does: ({ project, ticket }) => act('PATCH', `projects/${project.id}/tickets/${ticket.key}`, { priority: 1, version: ticket.version }),
    said: ({ ticket }) => `${ticket.key} goes first now`,
  },
  remove_page: {
    word: 'Remove', title: ({ screen }) => `Remove the page ${screen.title}`, sure: true,
    on: (at) => (at.screen ? [{ on: { project: at.project, screen: at.screen }, near: 0 }] : []),
    may: ({ project, screen }) => mayRule(project) && !screen.standard,
    asks: () => ({ says: 'You can bring it back in the project settings.', yes: 'Remove it' }),
    does: async ({ project, screen }) => { const done = await act('DELETE', `projects/${project.id}/screens/${screen.id}`); if (done) go(board(project)); return done; },
  },
  ticket: {
    word: 'New ticket', title: ({ project, at }) => (project.id === at?.project?.id ? 'New ticket' : `New ticket in ${project.name}`), also: 'add a',
    on: (at) => projectsOf(at), may: ({ project }) => mayChange(project),
    does: ({ project }) => opens(`ticket ${project.id}`, board(project)),
  },
  flow: {
    word: 'Open the flow', title: ({ project, at }) => (project.id === at?.project?.id ? 'Open the flow' : `Open the flow of ${project.name}`), also: 'steps',
    on: (at) => projectsOf(at), to: ({ project }) => `/p/${project.id}/settings/flow`, may: ({ project }) => mayRule(project),
    does: ({ project }) => go(`/p/${project.id}/settings/flow`),
  },
  talk: {
    word: 'Talk', title: () => 'Talk with the orchestrator', also: 'chat',
    on: (at) => (at.project && !at.talking ? [{ on: { project: at.project, talk: at.talk }, near: 1 }] : []),
    may: ({ project }) => mayRule(project),
    does: ({ talk }) => talk(),
  },
  link: {
    word: 'Add a link', title: ({ project, at }) => (at?.project ? 'Add a link' : `Add a link in ${project.name}`), also: 'new',
    on: (at) => projectsOf(at, at.links ? 0 : 1).filter((one) => !at.project || one.near < 2), may: ({ project }) => mayChange(project),
    does: ({ project }) => opens(`link ${project.id}`, `/p/${project.id}/screens/links`),
  },
  stop: {
    word: 'Stop', busy: 'Stopping', also: 'end', on: sessionsOf,
    title: ({ session: s }) => `Stop the ${nameOf(s)}${s.ticket ? ` on ${s.ticket}` : s.lead_of === null && s.about ? `: ${s.about}` : ''}`,
    more: ({ session: s, machines }) => (offMachine(s, machines) ? 'Its machine is off' : s.state === 'working' ? `${span(Date.now() / 1000 - s.started)} at work` : STATE_WORDS[s.state]),
    // A member stops who works in their project, but not the orchestrator: it works for the owner.
    may: ({ project, session: s }) => !!project && live(s) && s.ours === 1 && (mayRule(project) || (mayChange(project) && s.lead_of === null)),
    asks: (on) => ({ says: stopped(on), yes: 'Stop it' }),
    said: (on) => `Stopping${ACTS.stop.title(on).slice('Stop'.length)}`,
    does: ({ session: s }) => act('POST', `sessions/${s.id}/stop`),
  },
  pause: {
    word: 'Pause', title: ({ project }) => `Pause ${project.name}`, also: 'stop', on: divided,
    may: ({ project, owner, shares }) => owner && shares[project.id] > 0 && working(shares).length > 1,
    asks: () => ({ says: 'It starts nothing by itself any more, until you resume it. What is at work goes on, and the other projects get its part of the compute.', yes: 'Pause it' }),
    said: ({ project }) => `${project.name} is paused`,
    does: ({ project, shares, save = divide }) => save(give(shares, project.id, 0)),
  },
  resume: {
    word: 'Resume', title: ({ project }) => `Resume ${project.name}`, also: 'start', on: divided,
    may: ({ project, owner, shares }) => owner && shares[project.id] === 0,
    asks: () => ({ says: 'It starts work by itself again, with an equal part of the compute. The other projects give up some of theirs.', yes: 'Resume it' }),
    said: ({ project }) => `${project.name} goes on`,
    does: ({ project, shares, save = divide }) => save(resume(shares, project.id)),
  },
  again: {
    word: 'Try again', title: ({ session: s }) => `Try the ${nameOf(s)} on ${s.ticket} again`, also: 'start retry', on: sessionsOf,
    may: ({ project, session: s, free = true }) => !!project && s.state === 'failed' && !!s.retry && free && mayRule(project),
    asks: ({ session: s }) => ({ says: `Starts the ${nameOf(s)} on ${s.ticket} once more, under the same limits as any start.`, yes: 'Try again' }),
    does: async ({ project, session: s, stay }) => { const one = await act('POST', `sessions/${s.id}/retry`); if (one && !stay) go(`/p/${project.id}/sessions/${one.id}`); return one; },
  },
  project: {
    word: 'Add a project', also: 'new', on: (at) => [{ on: at, near: here(at) }], may: ({ owner }) => owner, does: () => opens('project', '/'),
  },
  computer: {
    word: 'Connect a computer', also: 'add machine', on: (at) => [{ on: at, near: here(at) }], may: ({ owner }) => owner, does: () => opens('computer', '/settings'),
  },
  invite: {
    word: 'Invite somebody', also: 'add people person', on: (at) => [{ on: at, near: here(at) }], may: ({ owner }) => owner, does: () => opens('invite', '/settings/people'),
  },
  key: {
    word: 'Make a key', also: 'new add', on: (at) => [{ on: at, near: here(at) }], may: ({ owner, projects }) => owner || projects.some((p) => p.role === 'member'), does: () => opens('key', '/settings/claude-code'),
  },
  out: {
    word: 'Sign out on this device', also: 'leave log', on: (at) => [{ on: at, near: 2 }], may: ({ owner }) => owner,
    asks: () => ({ says: 'You need your key to come in again here. The work goes on.', yes: 'Sign out' }),
    does: async () => { await act('POST', 'sign-out'); location.assign('/'); },
  },
};

const titleOf = (one, on) => one.title?.(on) || one.word;

// The button of an act, or nothing where it may not be done. `more`: what else its button has, as a class or a tooltip.
// `then` hears that it was done. What takes its time says so until what it is about changed.
export function Does({ id, on, icon, then, children, ...more }) {
  const one = ACTS[id];
  const [busy, setBusy] = useState(false);
  useEffect(() => setBusy(false), [on.session?.state]);
  if (!one.may(on)) return null;
  const title = titleOf(one, on);
  const press = async () => {
    if (one.sure && !confirm(`${title}? ${one.asks(on).says}`)) return;
    setBusy(true);
    const done = await one.does(on);
    if (!one.busy || !done) setBusy(false);
    then?.(done);
  };
  const word = busy && one.busy ? one.busy : one.word;
  return html`<button type="button" data-does=${id} aria-label=${title !== one.word && word === one.word ? title : undefined} disabled=${busy} onClick=${press} ...${more}>${icon && html`<${Icon} name=${icon} size=${13} />`}${children || word}</button>`;
}

// Everything that can be done now by whoever looks, what they look at first. `at`: what they look at.
export function toDo(at) {
  return Object.entries(ACTS).flatMap(([id, one]) => one.on(at).filter(({ on }) => one.may(on)).map(({ on, near }) => ({
    id, one, on, near, title: titleOf(one, on), what: one.more?.(on) || '', tone: one.tone || '', to: one.to?.(on),
    key: `do ${id} ${on.session?.id || on.ticket?.key || on.screen?.id || on.project?.id || ''}`,
  }))).sort((a, b) => a.near - b.near);
}

const wordsOf = (text) => text.toLowerCase().split(/[\s:]+/).filter(Boolean);
// Whether these typed words mean this act: each begins a word of its name, and one of them says what is done. So the
// key of a ticket alone finds the ticket, and does not offer to stop who works on it. `only`: nothing else is looked for.
export function meant({ one, title }, typed, only = false) {
  const says = wordsOf(`${one.word} ${one.also || ''}`), all = [...says, ...wordsOf(title)];
  const begins = (list) => (word) => list.some((x) => x.startsWith(word));
  const words = wordsOf(typed);
  return words.every(begins(all)) && (only || words.some(begins(says)));
}

// Does what the field was asked to do, and says so where nothing on the page would.
export async function carryOut({ one, on }) {
  const done = await one.does(on);
  if (done && one.said) toast.say(one.said(on));
  return done;
}
