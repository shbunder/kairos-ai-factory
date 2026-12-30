// The division of the compute over the projects, as a pillar with a part for each. A joint between two parts is
// dragged, or moved with the arrow keys, and only those two change. The - and + of a part move the others in
// proportion. A project at 0 is paused, and has no part. Nothing but Pause brings a project to 0, and Resume brings
// it back (project.js), so there is always a way out. The hub gets every share at once, in whole percents that make 100.
import { html, useState, useRef, useEffect, act, Icon } from './lib.js';

const STEP = 5;
const HUES = 5; // the colours in app.css; a project past them is grey, with its name beside it as always
export const hue = (p) => (p.number < HUES ? `hue-${p.number}` : 'hue-none');
const sum = (list) => list.reduce((all, n) => all + n, 0);
const at = (value, low, high) => Math.max(low, Math.min(high, value));

// Whole numbers that make 100, each at most one from the real one. A project that works keeps at least 1.
export function whole(shares) {
  const ids = Object.keys(shares);
  const out = Object.fromEntries(ids.map((id) => [id, shares[id] > 0 ? Math.max(1, Math.floor(shares[id])) : 0]));
  const byRest = ids.filter((id) => shares[id] > 0).sort((a, b) => (shares[b] - out[b]) - (shares[a] - out[a]));
  let left = 100 - sum(Object.values(out));
  for (let i = 0; left > 0 && byRest.length; i = (i + 1) % byRest.length, left--) out[byRest[i]]++;
  while (left < 0) { out[ids.reduce((a, b) => (out[b] > out[a] ? b : a))]--; left++; }
  return out;
}

export const working = (shares) => Object.keys(shares).filter((id) => shares[id] > 0);
// The least a project that works can have: 5, or less when there are very many.
const least = (n) => Math.max(1, Math.min(STEP, Math.floor(100 / (2 * n))));

// One project gets `value`; the others that work move in proportion. 0 pauses it.
export function give(shares, id, value) {
  const others = working(shares).filter((x) => x !== id);
  if (!others.length) return shares; // the only one that works has it all
  const low = least(others.length + 1);
  const mine = value <= 0 ? 0 : at(Math.round(value), low, 100 - low * others.length);
  const out = { ...shares, [id]: mine };
  // Whoever would fall under the least stays on it, and the rest is divided over those above it.
  let free = others, rest = 100 - mine;
  for (;;) {
    const all = sum(free.map((x) => shares[x]));
    const under = free.filter((x) => (shares[x] * rest) / all < low);
    if (!under.length || under.length === free.length) { free.forEach((x) => { out[x] = (shares[x] * rest) / all; }); break; }
    under.forEach((x) => { out[x] = low; });
    rest -= low * under.length;
    free = free.filter((x) => !under.includes(x));
  }
  return whole(out);
}

// The line between two neighbours moves to `edge`, counted from where the pillar begins.
export function slide(shares, order, left, right, edge) {
  const before = sum(order.slice(0, order.indexOf(left)).map((id) => shares[id]));
  const both = shares[left] + shares[right];
  const low = Math.min(least(order.length), shares[left], shares[right]);
  const mine = at(edge - before, low, both - low);
  return { ...shares, [left]: mine, [right]: both - mine };
}

export const resume = (shares, id) => give(shares, id, 100 / (working(shares).length + 1));

// Sends every share to the hub at once.
export const divide = (next) => act('PUT', 'shares', { shares: next });

// What the page shows of the shares: what the hub said, or what the owner is changing right now.
export function useShares(told) {
  const [draft, setDraft] = useState(null);
  const timer = useRef(0);
  const sending = useRef(0);
  const from = useRef(null);
  const said = JSON.stringify(told.map((p) => [p.id, p.given]));
  useEffect(() => { if (!timer.current && !sending.current) setDraft(null); }, [said]);
  const shares = draft || whole(Object.fromEntries(told.map((p) => [p.id, p.given])));
  const send = async (next) => {
    timer.current = 0;
    sending.current++;
    const ok = await divide(next);
    sending.current--;
    if (!ok && !timer.current) setDraft(null); // the hub said no, and why: show what holds
  };
  // `wait`: more presses may follow, so they go to the hub as one change.
  const save = (next, wait = 0) => {
    clearTimeout(timer.current);
    setDraft(next);
    timer.current = setTimeout(() => send(next), wait);
  };
  // A row of presses for one project counts from where it began, so that rounding each of them moves nobody.
  const change = (id, value) => {
    if (!timer.current || from.current?.id !== id) from.current = { id, shares };
    save(give(from.current.shares, id, value), 400);
  };
  return { shares, show: setDraft, save, change };
}

const FLAT = '(max-width: 900px)'; // with less room than this the pillar lies under the rows
const LINE = 20; // pixels of one name

// Where each name stands, from the middle of its part: moved as little as keeps them from lying over each other.
export function beside(middles, height) {
  const tops = [];
  middles.forEach((middle, i) => tops.push(Math.max(middle - LINE / 2, i ? tops[i - 1] + LINE : 0)));
  for (let i = tops.length - 1, end = height; i >= 0; end = tops[i], i--) tops[i] = Math.min(tops[i], end - LINE);
  return tops;
}

// `over`: the project whose row is pointed at. `told`: what the hub says of each share, with what the project got.
export function Pillar({ projects, division, told, over, plan }) {
  const { shares, show, save, change } = division;
  const drum = useRef(null);
  const [flat, setFlat] = useState(() => matchMedia(FLAT).matches);
  useEffect(() => { const media = matchMedia(FLAT); const look = () => setFlat(media.matches); media.addEventListener('change', look); return () => media.removeEventListener('change', look); }, []);
  const [held, setHeld] = useState(null); // the joint that is dragged: the shares it began with, and where it was taken
  const parts = projects.filter((p) => shares[p.id] > 0);
  const order = parts.map((p) => p.id);
  const low = least(order.length);
  const height = Math.max(400, 40 * parts.length);
  const edge = (i) => sum(order.slice(0, i + 1).map((id) => shares[id]));
  const spot = (event) => { const box = drum.current.getBoundingClientRect(); return flat ? (100 * (event.clientX - box.left)) / box.width : (100 * (event.clientY - box.top)) / box.height; };
  const take = (event, i) => { event.currentTarget.setPointerCapture(event.pointerId); setHeld({ i, shares, off: spot(event) - edge(i) }); };
  const move = (event, i) => { if (held?.i === i) show(slide(held.shares, order, order[i], order[i + 1], Math.round((spot(event) - held.off) / STEP) * STEP)); };
  const drop = (i) => { if (held?.i === i) { setHeld(null); if (JSON.stringify(shares) !== JSON.stringify(held.shares)) save(shares); } };
  // The joint goes the way of the arrow. Lying flat, up is more, as on any slider that lies.
  const key = (event, i) => {
    const way = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: flat ? 1 : -1, ArrowDown: flat ? -1 : 1 }[event.key];
    if (!way) return;
    event.preventDefault();
    save(slide(shares, order, order[i], order[i + 1], edge(i) + way * (event.shiftKey ? 1 : STEP)), 400);
  };
  const lit = (p) => (over && order.includes(over) && over !== p.id ? 'dimmed' : '');
  const names = beside(parts.map((p, i) => ((edge(i) - shares[p.id] / 2) * height) / 100), height);
  const got = (p) => { const one = told.find((s) => s.id === p.id); return one?.got == null ? '' : `, got ${Math.round(one.got)}% of the work lately`; };
  const room = (p) => (shares[p.id] * height) / 100; // pixels of a part that stands
  return html`<aside class="pillar ${flat ? 'flat' : ''}" aria-label="Compute">
    <h2 class="dim">Compute</h2>
    ${!flat && html`<${Capital} />`}
    ${!flat && html`<div class="names dim" aria-hidden="true">${parts.map((p, i) => html`<span key=${p.id} class="cut ${lit(p)}" title=${p.name} style=${`top:${names[i]}px`}>${p.name}</span>`)}</div>`}
    <div class="drums" ref=${drum} role="group" aria-label="How the compute is divided over the projects" style=${flat ? '' : `height:${height}px`}>
      ${parts.map((p, i) => html`<div key=${p.id} class=${`drum ${hue(p)} ${lit(p)}`} title=${`${p.name}: ${shares[p.id]}%${got(p)}`} style=${flat ? `left:${edge(i) - shares[p.id]}%;width:${shares[p.id]}%` : `top:${edge(i) - shares[p.id]}%;height:${shares[p.id]}%`}>
        ${!flat && room(p) >= 40 && parts.length > 1 && html`<button type="button" tabindex="-1" aria-label=${`Less for ${p.name}`} onClick=${() => change(p.id, Math.max(low, shares[p.id] - STEP))}><${Icon} name="minus" size=${14} /></button>`}
        <b>${shares[p.id]}%</b>
        ${!flat && room(p) >= 40 && parts.length > 1 && html`<button type="button" tabindex="-1" aria-label=${`More for ${p.name}`} onClick=${() => change(p.id, shares[p.id] + STEP)}><${Icon} name="plus" size=${14} /></button>`}</div>`)}
      ${parts.slice(0, -1).map((p, i) => { const next = parts[i + 1]; return html`<button key=${`${p.id}-joint`} type="button" class="joint" role="slider" aria-orientation=${flat ? 'horizontal' : 'vertical'}
        style=${`${flat ? 'left' : 'top'}:${edge(i)}%;--near:${Math.min(shares[p.id], shares[next.id])}%`}
        aria-label=${`Between ${p.name} and ${next.name}`} aria-valuemin="0" aria-valuemax=${shares[p.id] + shares[next.id]} aria-valuenow=${shares[p.id]}
        aria-valuetext=${`${p.name} ${shares[p.id]}%, ${next.name} ${shares[next.id]}%`}
        onPointerDown=${(e) => take(e, i)} onPointerMove=${(e) => move(e, i)} onPointerUp=${() => drop(i)} onPointerCancel=${() => { if (held) show(held.shares); setHeld(null); }}
        onKeyDown=${(e) => key(e, i)}><i></i></button>`; })}
    </div>
    ${!flat && html`<${Base} />`}
    ${plan && html`<p class="dim plan-used" title=${`${plan.title}${plan.resets ? `, starts again ${plan.resets}` : ''}`}>Plan ${plan.percent}% used</p>`}
  </aside>`;
}

const Capital = () => html`<svg class="capital" aria-hidden="true" viewBox="0 0 96 22" preserveAspectRatio="none"><path d="M1 1h94v7H1z M5 8c2 7 5 9 8 10h70c3-1 6-3 8-10 M12 18v4 M84 18v4" /></svg>`;
const Base = () => html`<svg class="base" aria-hidden="true" viewBox="0 0 96 18" preserveAspectRatio="none"><path d="M12 0v3 M84 0v3 M7 3h82c4 1 4 6 0 7H7c-4-1-4-6 0-7z M1 10h94v7H1z" /></svg>`;
