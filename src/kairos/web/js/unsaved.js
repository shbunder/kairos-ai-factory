// What was changed on a page and is not saved yet: its names in words, and the question before the page is left.
// It imports nothing, so a test can run it.

// What each setting of a project is called: on its row, and where it is said that it is not saved.
export const TITLES = {
  about: 'What it is', repo: 'Repository', branch: 'Main branch', branches: 'Branches', start: 'Where new tickets start', permission_mode: 'What a session may do without asking',
  setup: 'Getting a fresh copy ready', check: 'The project\'s check', land: 'How finished work reaches the main branch',
  agent: 'Coding agent', coordinator: 'Kairos hands out the work', builder_starts_per_ticket: 'Builder starts on one ticket',
  sessions_per_day: 'Sessions in 24 hours', reserve: 'Reserve on the Claude plan',
  schedule_lines: 'Jobs that agents may keep', schedule_dollars: 'Cost of those jobs',
};

const differ = (a, b) => JSON.stringify(a) !== JSON.stringify(b);
// The names of those in two lists, by id, that are not the same in both.
const unlike = (was, is, name) => {
  const of = (list, id) => list.find((one) => one.id === id);
  return [...new Set([...was, ...is].map((one) => one.id))].filter((id) => differ(of(was, id), of(is, id))).map((id) => name(of(is, id) || of(was, id)));
};

// What differs between the project as the hub has it and as it stands on the page: `{ about, repo, settings }`. A state
// is named once, whatever of it changed: its steps, its agent or how many tickets it takes.
export function namesOf(from, mine) {
  const [was, is] = [from.settings, mine.settings];
  const state = (s) => s.states.map((x) => ({ ...x, most: s.at_most[x.id], agent: s.workers[x.id] || '', phase: s.phases?.[x.id] }));
  const kept = (s) => s.states.map((x) => x.id).filter((id) => [was, is].every((one) => one.states.some((x) => x.id === id)));
  const plain = Object.keys(is).filter((name) => TITLES[name] && differ(was[name], is[name])).map((name) => TITLES[name]);
  return [
    ...['about', 'repo'].filter((name) => differ(from[name], mine[name])).map((name) => TITLES[name]),
    ...plain,
    ...(was.states ? unlike(state(was), state(is), (x) => x.title) : []),
    ...(was.states && differ(kept(was), kept(is)) ? ['The order of the states'] : []),
    ...(was.agents ? unlike(was.agents, is.agents, (one) => one.name) : []),
  ];
}

export const inWords = (names, most = 3) => (names.length > most + 1 ? `${names.slice(0, most).join(', ')} and ${names.length - most} more` : names.join(', '));

// One page at a time may ask before it is left. `ask(to, leave)` says whether it keeps the page for now; `leave` goes on.
let asks = null;
export const askBefore = (ask) => { asks = ask; return () => { if (asks === ask) asks = null; }; };
export const stays = (to, leave) => !!asks?.(to, () => { asks = null; leave(); });
