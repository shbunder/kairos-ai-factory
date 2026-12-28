// Yesterday, project by project, for the owner: what the hub's own records say of it (summary.py).
import { html } from './lib.js';

const dated = (iso) => new Date(`${iso}T00:00`).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' }); // the hub's day, not this device's

// One kind of news. The hub sends the first few and how many there were: the rest is one press away.
function Kind({ title, of, line, rest, cls = '' }) {
  if (!of.n) return null;
  const more = of.n - of.rows.length;
  return html`<div class="of-day"><h4 class=${cls}>${title} <span class="dim">${of.n}</span></h4><ul>${of.rows.map((r, i) => html`<li key=${i}>${line(r)}</li>`)}${more > 0 && html`<li><a class="dim" href=${rest}>${`${more} more`}</a></li>`}</ul></div>`;
}

function Day({ p }) {
  const { landed, decided, failed, waits } = p.yesterday;
  const ticket = (key) => html`<a class="mono" href=${`/p/${p.id}/board/${key}`}>${key}</a>`;
  const quiet = !landed.n && !decided.n && !failed.n;
  return html`<article class="day"><h3>${p.name}</h3>
    ${quiet && html`<p class="dim">Nothing landed, nothing was decided without you, and nothing failed.</p>`}
    <${Kind} title="Landed" of=${landed} rest=${`/p/${p.id}/history/finished`} line=${(r) => html`${ticket(r.ticket)} ${r.title}`} />
    <${Kind} title="Decided without you" of=${decided} rest=${`/p/${p.id}/history/decisions`} line=${(r) => html`${r.ticket && html`${ticket(r.ticket)} `}${r.what} <span class="dim">by ${r.by}${r.overturned ? ', overturned since' : ''}</span>`} />
    <${Kind} title="Failed" cls="c-trouble" of=${failed} rest=${`/p/${p.id}/history/wrong`} line=${(r) => html`${r.ticket && html`${ticket(r.ticket)} `}${r.why}`} />
    <${Kind} title="Waits for you now" cls="c-bronze" of=${waits} rest=${`/p/${p.id}/board`} line=${(r) => html`${r.ticket && html`${ticket(r.ticket)} `}${r.what}`} />
  </article>`;
}

export function Yesterday({ projects }) {
  const told = projects.filter((p) => p.yesterday);
  return told.length > 0 && html`<section class="sec yesterday"><h2>Yesterday, ${dated(told[0].yesterday.day)}</h2>${told.map((p) => html`<${Day} key=${p.id} p=${p} />`)}</section>`;
}
