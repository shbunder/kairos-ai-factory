// How fast the project's work goes, from the board's own record. What is counted, and what is not: see pace.py.
import { html, useData, Icon } from './lib.js';
import { spent } from './time.js';

const DAY = 86400;
const DATE = { day: 'numeric', month: 'short', year: 'numeric' };
const weekOf = (day) => new Date(`${day}T00:00`).toLocaleDateString(undefined, DATE); // a week's Monday, by the hub
const sinceOf = (seconds) => new Date(seconds * 1000).toLocaleDateString(undefined, DATE);
const long = (seconds) => (seconds >= 2 * DAY ? `${Math.round(seconds / DAY)} days` : spent(seconds));
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// What the record does not show, in plain words. Only what is not zero is said.
function gaps(holes) {
  return [
    holes.start > 0 && `${plural(holes.start, 'ticket has', 'tickets have')} no record of the state they began in: the time before their first move is not counted.`,
    holes.unrecorded > 0 && `${plural(holes.unrecorded, 'ticket has', 'tickets have')} no record at all, so none of its time is counted.`,
    holes.no_ready > 0 && `${plural(holes.no_ready, 'finished story has', 'finished stories have')} no record of when it became ready, so it is not in the time from ready to done.`,
  ].filter(Boolean); // fmt: skip
}

// On the project's page, beside the time per week. Each number says what it is, and what the record does not show.
export function Pace({ project }) {
  const { data, error } = useData(`projects/${project.id}/pace`, project.id, ['tickets', 'activity']);
  if (!data && !error) return null;
  const head = html`<h2><${Icon} name="gauge" size=${14} cls="dim" />How fast the work goes</h2>`;
  if (!data) return html`<section class="sec pace" aria-label="How fast the work goes">${head}<p class="faint">The speed could not be read.</p></section>`;
  const { weeks, finished, states, holes, since } = data;
  const counted = weeks.filter((w) => w.stories > 0 || w.closed_by_kairos > 0);
  const shown = states.filter((s) => s.column !== 'closed' && (s.visits > 0 || s.standing > 0 || s.not_timed > 0));
  const slowest = shown.filter((s) => s.median !== null).sort((a, b) => b.median - a.median)[0];
  const missing = gaps(holes);
  return html`<section class="sec pace" aria-label="How fast the work goes">${head}
    ${since === null
      ? html`<p class="faint">The board has no record yet.</p>`
      : html`<p class="faint">Each number is from the board's own record, since ${sinceOf(since)}. Nothing before that is known.</p>
        <h3>Stories finished per week</h3>
        ${counted.length === 0 && html`<p class="faint">No story finished in the last eight weeks.</p>`}
        ${counted.map((w) => html`<div class="week" key=${w.week}><b>Week of ${weekOf(w.week)}</b>${w.stories > 0 && html`<span>${plural(w.stories, 'story', 'stories')} finished</span>`}${w.closed_by_kairos > 0 && html`<span class="faint">${w.closed_by_kairos} closed at once by a move of Kairos, not counted here</span>`}</div>`)}
        <h3>From ready to done</h3>
        ${finished.stories === 0 && html`<p class="faint">No story has been finished by a person or an agent yet.</p>`}
        ${finished.stories > 0 && finished.timed === 0 && html`<p class="faint">None of the ${finished.stories} finished stories has a record of when it became ready.</p>`}
        ${finished.timed > 0 && html`<p>The median is <b>${long(finished.median)}</b>, over ${plural(finished.timed, 'story', 'stories')} of the ${finished.stories} finished by a person or an agent.</p>`}
        <h3>Time in each state</h3>
        ${shown.length === 0 && html`<p class="faint">No ticket has a timed stretch in a state yet.</p>`}
        ${shown.map((s) => html`<div class="week" key=${s.state}><b>${s.state}${s.column === null && ' (taken out)'}</b>${s.visits > 0 && html`<span>median ${long(s.median)}, ${plural(s.visits, 'time', 'times')}, ${long(s.total)} in all</span>`}${s.standing > 0 && html`<span class="faint">${plural(s.standing, 'ticket', 'tickets')} in it now</span>`}</div>`)}
        ${slowest && html`<p>The slowest step is <b>${slowest.state}</b>, with a median of ${long(slowest.median)}.</p>`}
        ${missing.length > 0 && html`<h3>Not in the numbers</h3>${missing.map((text) => html`<p class="faint" key=${text}>${text}</p>`)}`}`}
  </section>`;
}
