// One project on the home page: its name with the sentence that says how it stands, and three cells. A cell is one
// number, at most one small drawing and one line; with nothing to say it is empty. The row opens in its place.
import { html, useState, stateWord } from './lib.js';
import { hue, give, resume, working } from './pillar.js';
import { Stands } from './stands.js';
import { atWork } from './states.js';

const WAVES = 5; // the wave of a project grows with who is at work, up to so many
const about = (s) => s.about || s.ticket || s.name || s.who.name;

// One session: what it is on, and what it does. One that is at work says who it is.
export function Work({ s, machines }) {
  const inside = html`<span class="cut">${about(s)}</span><span class="dim">${atWork(s, machines) ? s.who.name : stateWord(s, machines)}</span>`;
  return s.project ? html`<a class="work" href=${`/p/${s.project}/sessions/${s.id}`}>${inside}</a>` : html`<div class="work">${inside}</div>`;
}

// What was finished on each of the last seven days, the oldest first.
const Days = ({ days, most }) => days?.some((n) => n > 0) && html`<span class="days" aria-hidden="true">${days.map((n, i) => html`<i key=${i} style=${`height:${Math.max(2, Math.round((20 * n) / most))}px`}></i>`)}</span>`;

export function Project({ p, most, sessions, machines, asks, told, division, show, point }) {
  const [open, setOpen] = useState(false);
  const { shares, save } = division;
  const paused = shares[p.id] === 0;
  const busy = sessions.filter((s) => atWork(s, machines));
  const count = p.counts.backlog + p.counts.active;
  const week = p.glance?.finished_week || 0;
  const given = p.given || []; // the tickets that are given to you: they wait as a question does
  const waits = asks.length + given.length;
  const inYours = waits > 0 && html`<span class="figure"><b class="c-bronze">${waits}</b><span class="word c-bronze"> for you</span></span>
    ${!open && html`<span class="line"><span class="cut">${asks.length ? asks[0].question : given[0].what}</span>${waits > 1 && html`<span class="dim">and ${waits - 1} more</span>`}</span>`}`;
  const forYou = waits > 0 && (asks.length ? html`<button type="button" class="cell for-you" onClick=${() => show(asks[0])}>${inYours}</button>`
    : html`<a class="cell for-you" href=${`/p/${p.id}/board/${given[0].ticket}`}>${inYours}</a>`);
  const rest = open && html`<${Rest} p=${p} sessions=${sessions} busy=${busy} machines=${machines} asks=${asks} show=${show} told=${told}>
    ${paused ? html`<button type="button" class="btn" aria-label=${`Resume ${p.name}`} onClick=${() => save(resume(shares, p.id))}>Resume</button>`
      : told && working(shares).length > 1 && html`<button type="button" class="btn quiet" aria-label=${`Pause ${p.name}`} title="It then starts nothing by itself" onClick=${() => save(give(shares, p.id, 0))}>Pause</button>`}<//>`;
  const row = { onMouseEnter: () => point(p.id), onMouseLeave: () => point(null), onFocusIn: () => point(p.id), onFocusOut: () => point(null) };
  const toggle = { type: 'button', 'aria-expanded': String(open), onClick: () => setOpen(!open) };
  if (paused) return html`<section class="proj paused ${open ? 'open' : ''}" aria-label=${p.name}>
    <div class="cells"><button class="who-is" ...${toggle}><i class="hue"></i><span><b class="name dim">${p.name}</b><span class="says dim">Paused. It starts nothing by itself.</span></span></button>${forYou}</div>${rest}</section>`;
  return html`<section class="proj ${open ? 'open' : ''}" aria-label=${p.name} ...${row}>
    <div class="cells">
      <button class="who-is" ...${toggle}><i class=${`hue ${hue(p)}`}></i><span><b class="name">${p.name}</b><span class=${`says dim ${p.standstill ? 'still' : ''}`}><${Stands} p=${p} busy=${busy.length > 0} /></span></span></button>
      ${count > 0 ? html`<a class="cell" href=${`/p/${p.id}/board`}><span class="figure"><b>${count}</b><span class="word dim"> open</span><${Days} days=${p.glance?.finished_days} most=${most} /></span>${week > 0 && html`<span class="line dim">${week} finished in 7 days</span>`}</a>` : html`<span></span>`}
      ${busy.length > 0 ? html`<a class="cell" href=${`/p/${p.id}/sessions`}><span class="figure"><b>${busy.length}</b><span class="word dim"> at work</span><i class="meander" aria-hidden="true" style=${`width:${12 * Math.min(WAVES, busy.length)}px`}></i></span>
        ${!open && html`<span class="line dim"><span class="cut">${about(busy[0])}</span>${busy.length > 1 && html`<span>and ${busy.length - 1} more</span>`}</span>`}</a>` : html`<span></span>`}
      ${forYou || html`<span></span>`}
    </div>${rest}</section>`;
}

// The rest of a row, under its cells: the tickets by state, everything at work, everything for you.
function Rest({ p, sessions, busy, machines, asks, show, told, children }) {
  const states = (p.glance?.states || []).filter((s) => s.n > 0 && s.column !== 'closed').reverse();
  const { done = 0, dropped = 0 } = p.glance || {};
  const quiet = sessions.filter((s) => !busy.includes(s));
  const alone = p.week?.alone || 0;
  return html`<div class="cells rest">
    <div class="part-of">${p.about && html`<p>${p.about}</p>`}${told?.got != null && html`<p class="dim">Got ${Math.round(told.got)}% of the work lately.</p>`}${told?.why && html`<p class="dim why-less">${told.why}</p>`}
      <div class="acts"><a class="btn" href=${`/p/${p.id}/board`}>Open the board</a>${children}</div></div>
    <ul>${states.map((s) => html`<li key=${s.id}>${s.title} ${s.n}</li>`)}${done > 0 && html`<li class="dim">${done} finished in all</li>`}${dropped > 0 && html`<li class="dim">${dropped} dropped</li>`}</ul>
    <div class="part-of">${[...busy, ...quiet].map((s) => html`<${Work} key=${s.id} s=${s} machines=${machines} />`)}</div>
    <div class="part-of">${asks.map((a) => html`<button type="button" class="question" key=${a.id} onClick=${() => show(a)}>${a.question}</button>`)}${(p.given || []).map((g) => html`<a class="question" key=${g.ticket} href=${`/p/${p.id}/board/${g.ticket}`}>${g.what}</a>`)}
      ${alone > 0 && html`<a class="dim" href=${`/p/${p.id}/history/decisions`}>${alone} decided without ${p.role === 'owner' ? 'you' : 'the owner'} in 7 days</a>`}</div>
  </div>`;
}
