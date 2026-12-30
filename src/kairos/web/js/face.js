// Kairos's face and his one line in the field of the bar, from what the hub knows. Plain code: no model, no cost.
// It imports nothing, so a test can run it.

const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve'];
export const number = (n) => WORDS[n] || String(n);
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
const named = (names) => (names.length < 3 ? names.join(' and ') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`);

// What waits for the owner. `given`: the open tickets that are given to them. '' when nothing does.
export function waitWords(asks, given = []) {
  const waits = asks.length + given.length;
  if (!waits) return '';
  const questions = asks.every((a) => a.kind !== 'permission');
  const what = !asks.length ? 'ticket' : questions && !given.length ? 'question' : 'thing';
  return `${number(waits)} ${waits === 1 ? `${what} waits` : `${what}s wait`} for you`;
}

// The way to those questions, by name.
export const answerWords = (asks) => (asks.length === 1 ? `Answer the ${asks[0].kind === 'permission' ? 'permission' : 'question'}`
  : asks.some((a) => a.kind === 'permission') ? `Answer the ${number(asks.length).toLowerCase()} things that wait for you` : `Answer the ${number(asks.length).toLowerCase()} questions`);

// The machines that are off and hold work up, over all projects. '' when none does. `brief`: without the number of
// tickets, where the line has more to say than fits in it.
export function heldWords(projects, brief = false) {
  const held = projects.flatMap((p) => p.held_by_off || []);
  if (!held.length) return '';
  const names = [...new Set(held.flatMap((one) => one.machines))];
  if (brief) return `${named(names)} ${names.length === 1 ? 'is' : 'are'} off`;
  const tickets = plural(held.reduce((n, one) => n + one.tickets, 0), 'ticket');
  return names.length === 1 ? `${names[0]} is off and holds up ${tickets}` : `${named(names)} are off and hold up ${tickets}`;
}

function stillWords(projects, now) {
  const still = projects.filter((p) => p.standstill);
  if (!still.length) return '';
  if (still.length > 1) return `${number(still.length)} projects stand still`;
  const minutes = Math.max(1, Math.floor((now - still[0].standstill.since) / 60));
  const long = minutes >= 1440 ? plural(Math.floor(minutes / 1440), 'day') : minutes >= 60 ? plural(Math.floor(minutes / 60), 'hour') : plural(minutes, 'minute');
  return `${still[0].name} stands still for ${long}`;
}

export const canRun = (machines) => machines.some((m) => m.on && !m.refused);
export const FINDS = 'Find or do anything';

// `asks`: the questions that wait for whoever looks. `live`: whether the hub is heard. `home`: on the home page the
// line only says what the field is for, as the headline there says what waits. Without the hub it says so there too.
export function faceOf({ live, home, asks, projects, machines, now = Date.now() / 1000 }) {
  if (!live) return { face: 'worried', line: 'Not connected, trying again' };
  const waits = waitWords(asks, projects.flatMap((p) => p.given || []));
  const held = heldWords(projects);
  const wrong = held || stillWords(projects, now);
  const and = (more) => `${waits.replace(' for you', '')}, and ${more}`; // short, so that both fit in a narrow field
  const say = (face, line) => ({ face, line: home ? FINDS : line });
  if (!canRun(machines)) return say('asleep', waits ? and('no machine is on') : held || `${FINDS}. Kairos sleeps until a machine is on`);
  if (waits) return say('waits', wrong ? and(heldWords(projects, true) || wrong) : waits);
  return wrong ? say('worried', wrong) : say('still', 'Everything goes well');
}
