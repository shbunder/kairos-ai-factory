// The marks that draw how things stand (design/the-page, "Drawn, not told"): the stone, the wave, the way of a
// ticket, and the wall of stones per day. They are made here once, for every page, each with its words for who cannot
// see it. Their look is the part "The marks" of app.css.
import { html } from './lib.js';

// A ticket. `kind`: can (it can start, or it was finished on the day you look at), held (only an edge: it waits),
// yes (a bronze edge: it waits for your yes), you (bronze: it waits for you), bad (red: it went wrong), go (at work);
// none is grey, finished earlier. Pointing at one says `title`.
export const Stone = ({ kind = '', small = false, title, style }) => html`<i class="stone ${kind} ${small ? 'small' : ''}" title=${title} style=${style} aria-hidden=${title ? undefined : 'true'}></i>`;

// So many tickets, as stones. `words`: what a screen reader hears for all of them; the stones themselves are still.
export const Stones = ({ n, kind, words, most = 200, line = false }) => n > 0 && html`<span class="stones ${line ? 'line' : ''}" role="img" aria-label=${words}>${Array.from({ length: Math.min(n, most) }, (_, i) => html`<${Stone} key=${i} kind=${kind} />`)}</span>`;

// At work now, and nothing else: the strongest mark after bronze. It stands still with reduced motion.
export const Wave = ({ large = true, style }) => html`<i class="wave ${large ? 'large' : ''}" aria-hidden="true" style=${style}></i>`;

// The names of the steps of a way, from the flow of the project: each step of a state's phase in the order of the
// states, and one step for a state in progress without a phase. As the hub counts them (floor/way.py).
export function stepsOfWay({ settings, team }, owner) {
  const agents = settings.agents || [];
  const named = (state) => agents.find((one) => one.id === settings.workers?.[state.id])?.name || state.title;
  return settings.states.flatMap((state) => {
    const spec = settings.phases?.[state.id];
    if (!spec) return state.column === 'active' ? [{ name: named(state), state: state.id, kind: 'agent' }] : [];
    return (spec.steps || [{ kind: 'command', ...spec }]).map((step) => ({
      state: state.id,
      kind: step.kind,
      yours: step.kind === 'person' && step.who === OWNER,
      name: step.kind === 'agent' ? named(state) : step.kind === 'person' ? (step.who === OWNER ? (owner ? 'Your yes' : 'Owner’s yes') : (team || []).find((one) => one.id === step.who)?.name || 'A person') : step.kind === 'wait' ? `On ${step.on}` : step.command.split('\n')[0],
    }));
  });
}
const OWNER = '@owner'; // as the hub names the owner (crew.OWNER)

// What a ticket does at its step, as the hub says it (floor/way.py), in words and as a mark.
const AT = {
  work: ['at work now'],
  waits: ['waits there', 'held'],
  you: ['waits for you', 'you'],
  still: ['stands still there until somebody starts it', 'bad'],
};
// The same for a ticket that has not started: its stone stands before the first step. `none`: an idea, or one that
// stopped without going through, has no stone.
const BEFORE = {
  can: ['can start now', 'can'],
  waits: ['waits to start', 'held'],
  you: ['waits for you', 'you'],
  still: ['stands still until somebody starts it', 'bad'],
};

// The way of a ticket: a solid line for what is behind it, the wave for the step at work now, a stone where it waits,
// and a red mark that stands up at a step it came back from and has not passed since. `steps`: from `stepsOfWay`.
// `reason`: why it waits, as the hub says it; who points at the way, or cannot see it, hears it.
// `way.at` is -1 for a ticket that has not started (its stone stands before the first step, or none with mark `none`),
// and the number of steps for one that went through all of them.
export function Way({ steps, way, reason = '' }) {
  const n = Math.max(steps.length, 1);
  const pct = (x) => `${(x * 100) / n}%`;
  const said = reason && way.mark !== 'work' ? ` ${reason}` : '';
  if (way.at < 0 || way.at >= n) {
    const through = way.at >= n;
    const [doing, kind] = BEFORE[way.mark] || [];
    const words = through ? `Went through all ${n} steps.` : doing ? `Not on its way yet, ${doing}.${said}` : 'Not on its way.';
    return html`<span class="way" role="img" aria-label=${words} title=${words} style=${`--steps:${n}`}>
      <i class="wire"></i>${through ? html`<i class="behind" style="width:100%"></i>` : kind && html`<${Stone} kind=${kind} style="left:0" />`}</span>`;
  }
  const at = Math.max(way.at, 0);
  const [doing, kind] = AT[way.mark] || AT.waits;
  const back = (way.back || []).filter((i) => i > at && i < n);
  const words = `At ${steps[at]?.name || 'its step'}, step ${at + 1} of ${n}, ${doing}.${back.length ? ` Came back from ${back.map((i) => steps[i].name).join(' and ')}.` : ''}${said}`;
  return html`<span class="way" role="img" aria-label=${words} title=${words} style=${`--steps:${n}`}>
    <i class="wire"></i>
    ${at > 0 && html`<i class="behind" style=${`width:${pct(at)}`}></i>`}
    ${kind ? html`<i class="behind" style=${`left:${pct(at)};width:calc(${pct(0.5)} - 12px)`}></i><${Stone} kind=${kind} style=${`left:calc(${pct(at + 0.5)} - 8px)`} />`
      : html`<${Wave} style=${`left:calc(${pct(at)} + 3px)`} />`}
    ${back.map((i) => html`<i class="back" key=${i} title="Came back from here" style=${`left:calc(${pct(i + 0.5)} - 2px)`}></i>`)}
  </span>`;
}

// The names of the steps once, above the ways. `short`: on a phone a step of yours is only "You".
// A command is named by its last word there, such as "check" for "make check": the whole of it is in its title.
const wordOf = (one, short) => (short && one.yours ? 'You' : one.kind === 'command' ? one.name.trim().split(/\s+/).at(-1) : one.name);
// `at`: the step the ticket stands at, which is named in bold.
export const StepNames = ({ steps, short = false, at = -1 }) => html`<span class="step-names" aria-hidden="true" style=${`--steps:${Math.max(steps.length, 1)}`}>${steps.map((one, i) => html`<span key=${i} class=${`${one.yours ? 'c-bronze' : ''} ${i === at ? 'here' : ''}`} title=${one.name}>${wordOf(one, short)}</span>`)}</span>`;

const WEEKDAY = (iso) => new Date(`${iso}T12:00`).toLocaleDateString('en-GB', { weekday: 'short' });
export const MOST_A_DAY = 36; // stones of one day: more, and the wall stays that high and the number says the rest

// What was finished on each day, as a wall of stones: today's are full and light, those before grey. `days`: oldest
// first, as the hub gives them (history.wall). A press on a day calls `choose` with it. The day `chosen` is in bold,
// and without one, today.
export const Days = ({ days, today, chosen, choose }) => html`<div class="day-wall" role="group" aria-label="Finished per day">${days.map((d) => {
  const name = d.day === today ? 'Today' : WEEKDAY(d.day);
  return html`<button type="button" key=${d.day} class="day ${d.day === (chosen ?? today) ? 'on' : ''}" aria-pressed=${chosen === undefined ? undefined : String(d.day === chosen)} title=${`${name}: ${d.n} finished`} aria-label=${`${name}: ${d.n} finished`} onClick=${() => choose?.(d)}>
    <span class="pile">${Array.from({ length: Math.min(d.n, MOST_A_DAY) }, (_, i) => html`<${Stone} key=${i} small kind=${d.day === today ? 'can' : 'old'} />`)}</span>
    <span class="name">${name}</span><span class="dim">${d.n || '\u00a0'}</span></button>`;
})}</div>`;
