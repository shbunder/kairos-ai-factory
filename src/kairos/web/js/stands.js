// The words of the home page: what matters most now, how each project stands, and what the day before brought. Plain
// code from what the hub knows, no model.
import { html, day } from './lib.js';

const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve'];
const number = (n) => WORDS[n] || String(n);
const many = (n, one, more = `${one}s`) => `${n} ${n === 1 ? one : more}`;

// The one headline. What waits for you comes first, then what stands still, then what moves: the first that holds.
// `given`: the open tickets that are given to you.
export function headline({ asks, given, still, busy, first }) {
  const waits = asks.length + given.length;
  if (waits) {
    const questions = asks.every((a) => a.kind !== 'permission');
    const what = !asks.length ? 'ticket' : questions && !given.length ? 'question' : 'thing';
    return `${number(waits)} ${waits === 1 ? `${what} waits` : `${what}s wait`} for you`;
  }
  if (still.length) return still.length === 1 ? `${still[0].name} stands still` : `${number(still.length)} projects stand still`;
  if (busy.length) return `${number(busy.length)} ${busy.length === 1 ? 'session is' : 'sessions are'} at work`;
  return first ? 'Three first steps' : 'Nothing waits for you';
}

// The hub's words of a standstill begin with the name of the project, which stands above them in its row already.
const STILL = ' has stood still ';

// Why a project moves or stands still, in one or two sentences.
export function Stands({ p, busy }) {
  if (p.standstill) {
    const { text } = p.standstill;
    const at = text.indexOf(STILL);
    return at < 0 ? html`<span class="c-trouble">${text}</span>` : html`<span class="c-trouble">Stands still</span> ${text.slice(at + STILL.length)}`;
  }
  const { backlog, active, closed } = p.counts;
  if (backlog + active + closed === 0) return 'No tickets yet.';
  if (busy) return `Moving.${backlogWords(p.glance)}`;
  return backlog + active === 0 ? 'Everything is finished.' : 'Nobody is at work on it now.';
}

function backlogWords(glance) {
  const change = glance?.backlog_change;
  if (!change) return '';
  const when = glance.since ? `since ${day(glance.since)}` : 'in 7 days';
  return ` The backlog ${change > 0 ? 'grew' : 'shrank'} by ${Math.abs(change)} ${when}.`;
}

// What the day before brought, in words, from how many of each there were. `quiet`: what is said when nothing was.
export const dayWords = ({ landed, decided, failed, waits }) => [
  landed && `${many(landed, 'ticket')} finished`,
  failed && `${failed} failed`,
  decided && `${decided} decided without you`,
  waits && `${waits} for you now`,
].filter(Boolean).join(', ');

// The same of all projects together: what was finished, and what went wrong. The rest is one press away.
export function newsWords(days) {
  const all = (kind) => days.reduce((n, one) => n + one[kind], 0);
  const failed = all('failed');
  return `${all('landed') ? many(all('landed'), 'ticket') : 'Nothing'} finished yesterday${failed ? `, and ${failed} failed` : ''}.`;
}
