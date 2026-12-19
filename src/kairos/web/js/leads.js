// The colours of the leads, how one is now, and how the address says which one you talk to. It imports nothing, so a
// test can run it.

// The colours a lead can have, in the order in which they are shown to choose from. Each is a class in app.css, such as
// tint-pink, and has the same name in the Claude app: so a lead looks the same in both.
export const COLOURS = ['blue', 'purple', 'pink', 'red', 'orange', 'yellow', 'green', 'cyan'];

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
