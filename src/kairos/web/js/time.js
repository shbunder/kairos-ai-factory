// Where the time of a ticket or a week went, in plain words. What the hub keeps: see clock.py.
import { html, useData, Icon } from './lib.js';

// The parts of the time, in the order they are shown. Held covers both a wait for a place and a machine away.
export const PARTS = [
  ['working', 'Working'],
  ['checks', 'Checks'],
  ['landing', 'Landing'],
  ['waiting', 'Waiting for you'],
  ['held', 'Held for a place or a machine'],
];

export function spent(seconds) {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

const shown = (time) => PARTS.filter(([id]) => time[id] > 0);

// On a ticket: one line under its title. Nothing when nothing is known about it. A running ticket says so, as its
// time still counts up. Not measured: the stretches the hub was not running, or a change to a session it did not keep.
export function Spent({ time }) {
  const parts = shown(time);
  if (!parts.length && !time.unmeasured && !(time.gap > 0)) return null;
  return html`<div class="spent" aria-label="Where the time went">
    ${parts.length > 0
      ? parts.map(([id, word]) => html`<span key=${id}><b>${word}</b> ${spent(time[id])}</span>`)
      : html`<span>No time kept</span>`}
    ${time.gap > 0 && html`<span class="faint">Not measured ${spent(time.gap)}: the hub was not running, or a change was not kept</span>`}
    ${time.running && html`<span>Still counting: a session on it is running</span>`}
    ${time.unmeasured > 0 && html`<span class="faint">${time.unmeasured === 1 ? 'One session' : `${time.unmeasured} sessions`} ran before times were kept, not counted</span>`}
  </div>`;
}

const weekOf = (day) => new Date(`${day}T00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

// On the project's page: the time of all its sessions, per week, the newest first. Weeks without time are left out.
export function Weeks({ project }) {
  const { data, error } = useData(`projects/${project.id}/time`, project.id, ['sessions', 'tickets']);
  if (!data) return null;
  const weeks = data.filter((week) => shown(week).length > 0 || week.gap > 0);
  return html`<section class="sec" aria-label="Time per week"><h2><${Icon} name="clock" size=${14} cls="dim" />Time per week</h2>
    ${error && !weeks.length && html`<p class="faint">The time could not be read.</p>`}
    ${!error && !weeks.length && html`<p class="faint">No time kept in the last eight weeks.</p>`}
    ${weeks.map((week) => html`<div class="week" key=${week.week}><b>Week of ${weekOf(week.week)}</b><${Spent} time=${week} /></div>`)}
  </section>`;
}
