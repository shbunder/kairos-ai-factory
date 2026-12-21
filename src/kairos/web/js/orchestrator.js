// How the orchestrator is now, and how the address says that the chat with it is open. It imports nothing, so a test
// can run it.

const OVER = ['ended', 'failed'];

// A moment, as short as it can be said: the time today, else with the day.
function since(at) {
  const [then, today] = [new Date(at * 1000), new Date()];
  const time = { hour: '2-digit', minute: '2-digit' };
  return then.toLocaleString('en-GB', then.toDateString() === today.toDateString() ? time : { day: 'numeric', month: 'short', ...time });
}

// The state for its colour, and the words. `away`: the machine it lives on, when that is off. What you say is kept
// until it is back.
export function orchestratorNow({ sessions, asks, on, machines = [] }) {
  const mine = sessions.filter((s) => s.role === 'orchestrator' && s.lead_of === '');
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

// This address, with the chat open or closed.
export function withChat(address, open) {
  const url = read(address);
  if (open) url.searchParams.set('chat', '1');
  else url.searchParams.delete('chat');
  return write(url);
}
// Where a link goes from `now`: the chat that is open stays open on every page of the same project.
export function keepChat(to, now) {
  const [next, here] = [read(to), read(now)];
  return here.searchParams.has('chat') && projectOf(next) && projectOf(next) === projectOf(here) ? withChat(to, true) : to;
}

// The card of a question opens the chat with `about`, the id of that question, in the address.
export const aboutIn = (search) => new URLSearchParams(search).get('about') || '';
export function withoutAbout(address) {
  const url = read(address);
  url.searchParams.delete('about');
  return write(url);
}
// What stands ready in the box: which question, in the owner's own sentence to finish.
export const aboutWords = (ask) => `About ${ask.number ? `question ${ask.number}` : 'your question'}, "${ask.question}": `;
