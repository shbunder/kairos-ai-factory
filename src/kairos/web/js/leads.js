// Which colour a lead has, how it is now, and how the address says which one you talk to. It imports nothing, so a
// test can run it.

const KNOWN = { orchestrator: 1, product: 2, design: 3, architect: 4 };
const MORE = [5, 6, 7];

// The colour of each lead in a team, by its id: a number for the classes tint-1 to tint-7 in app.css. One the project
// added has the colour its id falls on; when a lead before it has that one, the next that is free.
export function tints(team) {
  const given = {};
  for (const { id } of team.filter((one) => one.lead)) {
    if (KNOWN[id]) { given[id] = KNOWN[id]; continue; }
    const first = [...id].reduce((sum, c) => (sum * 31 + c.charCodeAt(0)) % 9973, 7) % MORE.length;
    const turn = [...MORE.slice(first), ...MORE.slice(0, first)];
    given[id] = turn.find((n) => !Object.values(given).includes(n)) || turn[0];
  }
  return given;
}

const OVER = ['ended', 'failed'];

// A moment, as short as it can be said: the time today, else with the day.
function since(at) {
  const [then, today] = [new Date(at * 1000), new Date()];
  const time = { hour: '2-digit', minute: '2-digit' };
  return then.toLocaleString('en-GB', then.toDateString() === today.toDateString() ? time : { day: 'numeric', month: 'short', ...time });
}

// How your own lead is now: the state for its colour, and the words. `me`: whose leads count; '' is the owner.
// `away`: the machine it lives on, when that is off. What you say is kept until it is back.
export function leadNow(lead, { sessions, asks, me, on, machines = [] }) {
  const mine = sessions.filter((s) => s.role === lead.id && s.lead_of === me);
  const one = mine.find((s) => !OVER.includes(s.state));
  const state = one?.state;
  const away = one && machines.find((m) => m.id === one.machine && !m.on);
  if (away) return { state: 'off', words: `Away since ${since(away.seen)}`, away };
  if (state === 'waiting' || asks.some((a) => a.yours && mine.some((s) => s.id === a.session))) return { state: 'waiting', words: 'Waits for you' };
  if (state === 'working') return { state, words: 'At work' };
  if (state === 'queued' || state === 'starting') return { state: 'working', words: 'Starting' };
  return { state: 'idle', words: on ? 'Ready' : 'No machine is on' };
}

const read = (address) => new URL(address, 'http://here');
const write = (url) => url.pathname + url.search + url.hash;
const projectOf = (url) => (url.pathname.startsWith('/p/') ? url.pathname.split('/')[2] : null);

// This address, with the conversation with `lead` open, or with none when it is empty.
export function withLead(address, lead) {
  const url = read(address);
  if (lead) url.searchParams.set('lead', lead);
  else url.searchParams.delete('lead');
  return write(url);
}
// Where a link goes from `now`: the conversation that is open stays open on every page of the same project.
export function keepLead(to, now) {
  const [next, here] = [read(to), read(now)];
  const lead = here.searchParams.get('lead');
  return lead && !next.searchParams.has('lead') && projectOf(next) && projectOf(next) === projectOf(here) ? withLead(to, lead) : to;
}
