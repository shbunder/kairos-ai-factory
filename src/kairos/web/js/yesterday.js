// Yesterday, for the owner: what the hub's own records say of it (summary.py). On the home page it is one small line,
// which opens to a line for each project; all of it stands at the top of What happened of that project.
import { html, useState, useData, Icon } from './lib.js';
import { dayWords, newsWords } from './stands.js';

const SHORT = 5; // lines of one kind before the rest is a press away
const dated = (iso) => new Date(`${iso}T00:00`).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' }); // the hub's day, not this device's

export function News({ projects }) {
  const [open, set] = useState(false);
  const told = projects.filter((p) => p.yesterday);
  const some = told.filter((p) => dayWords(p.yesterday));
  const words = newsWords(told.map((p) => p.yesterday));
  if (!some.length) return html`<p class="dim">${words}</p>`;
  return html`<button type="button" class="news dim" aria-expanded=${String(open)} onClick=${() => set(!open)}>${words}<${Icon} name=${open ? 'chevron-down' : 'chevron-right'} size=${14} /></button>
    ${open && html`<ul class="news-of">${some.map((p) => html`<li key=${p.id}><a href=${`/p/${p.id}/activity`}><b>${p.name}</b> <span class="dim">${dayWords(p.yesterday)}</span></a></li>`)}</ul>`}`;
}

// One kind of news: the first few, and the rest in its own place.
function Kind({ title, rows, line, cls = '' }) {
  const [all, setAll] = useState(false);
  if (!rows.length) return null;
  const shown = all ? rows : rows.slice(0, SHORT);
  return html`<div class="of-day"><h3 class=${cls}>${title} <span class="dim">${rows.length}</span></h3><ul>${shown.map((r, i) => html`<li key=${i}>${line(r)}</li>`)}</ul>
    ${rows.length > shown.length && html`<button type="button" class="btn quiet" onClick=${() => setAll(true)}>${`${rows.length - shown.length} more`}</button>`}</div>`;
}

export function Yesterday({ project }) {
  const { data } = useData(`projects/${project.id}/yesterday`, project.id, ['tickets', 'asks', 'decisions', 'activity']);
  if (!data) return null;
  const { landed, decided, failed, waits } = data;
  const ticket = (r) => r.ticket && html`<a class="mono" href=${`/p/${project.id}/board/${r.ticket}`}>${r.ticket}</a> `;
  const quiet = !landed.length && !decided.length && !failed.length;
  return html`<section class="yesterday"><h2>Yesterday, ${dated(data.day)}</h2>
    ${quiet && html`<p class="dim">Nothing landed, nothing was decided without you, and nothing failed.</p>`}
    <${Kind} title="Landed" rows=${landed} line=${(r) => html`${ticket(r)}${r.title}`} />
    <${Kind} title="Decided without you" rows=${decided} line=${(r) => html`${ticket(r)}${r.what} <span class="dim">by ${r.by}${r.overturned ? ', overturned since' : ''}</span>`} />
    ${decided.length > 0 && html`<p><a class="dim" href=${`/p/${project.id}/decisions`}>Why, and overturn one: Decisions</a></p>`}
    <${Kind} title="Failed" cls="c-trouble" rows=${failed} line=${(r) => html`${ticket(r)}${r.why}`} />
    <${Kind} title="Waits for you now" cls="c-bronze" rows=${waits} line=${(r) => html`${ticket(r)}${r.what}`} />
  </section>`;
}
