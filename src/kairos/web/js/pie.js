// The division of the work over the projects. The bar shows it whole: a line between two parts is dragged, or moved
// with the arrow keys, and only those two change. The row of a project holds its number (Share): with that one the
// others move in proportion. A project at 0 is paused. Nothing but Pause brings a project to 0, and Resume brings it
// back, so there is always a way out. The hub gets every share at once, in whole percents that make 100.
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

const working = (shares) => Object.keys(shares).filter((id) => shares[id] > 0);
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

// The line between two neighbours moves to `edge`, counted from the left end of the bar.
export function slide(shares, order, left, right, edge) {
  const before = sum(order.slice(0, order.indexOf(left)).map((id) => shares[id]));
  const both = shares[left] + shares[right];
  const low = Math.min(least(order.length), shares[left], shares[right]);
  const mine = at(edge - before, low, both - low);
  return { ...shares, [left]: mine, [right]: both - mine };
}

export const resume = (shares, id) => give(shares, id, 100 / (working(shares).length + 1));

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
    const ok = await act('PUT', 'shares', { shares: next });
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

export function Pie({ projects, division }) {
  const { shares, show, save } = division;
  const bar = useRef(null);
  const [held, setHeld] = useState(null); // the line that is dragged: the shares it began with, and where it was taken
  const parts = projects.filter((p) => shares[p.id] > 0);
  const order = parts.map((p) => p.id);
  const edge = (i) => sum(order.slice(0, i + 1).map((id) => shares[id]));
  const move = (event, i) => {
    if (held?.i !== i) return;
    const spot = (100 * (event.clientX - bar.current.getBoundingClientRect().left)) / bar.current.offsetWidth;
    show(slide(held.shares, order, order[i], order[i + 1], Math.round((spot - held.off) / STEP) * STEP));
  };
  const take = (event, i) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    const spot = (100 * (event.clientX - bar.current.getBoundingClientRect().left)) / bar.current.offsetWidth;
    setHeld({ i, shares, off: spot - edge(i) });
  };
  const drop = (i) => { if (held?.i === i) { setHeld(null); if (JSON.stringify(shares) !== JSON.stringify(held.shares)) save(shares); } };
  const key = (event, i) => {
    const way = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
    if (!way) return;
    event.preventDefault();
    save(slide(shares, order, order[i], order[i + 1], edge(i) + way * (event.shiftKey ? 1 : STEP)), 400);
  };
  return html`<div class="pie-bar" ref=${bar} role="group" aria-label="How the work is divided over the projects">
    ${parts.map((p) => html`<span key=${p.id} class=${`pie-part ${hue(p)}`} style=${`width:${shares[p.id]}%`} title=${`${p.name}: ${shares[p.id]}%`}><span class="cut">${p.name}</span></span>`)}
    ${parts.slice(0, -1).map((p, i) => html`<button key=${`${p.id}-line`} type="button" class="pie-line" style=${`left:${edge(i)}%`} role="slider"
      aria-label=${`Between ${p.name} and ${parts[i + 1].name}`} aria-valuemin="0" aria-valuemax=${shares[p.id] + shares[order[i + 1]]} aria-valuenow=${shares[p.id]}
      aria-valuetext=${`${p.name} ${shares[p.id]}%, ${parts[i + 1].name} ${shares[order[i + 1]]}%`}
      onPointerDown=${(e) => take(e, i)} onPointerMove=${(e) => move(e, i)} onPointerUp=${() => drop(i)} onPointerCancel=${() => { if (held) show(held.shares); setHeld(null); }}
      onKeyDown=${(e) => key(e, i)}></button>`)}
  </div>`;
}

// The share of one project, in its row: less, the number, more. At 0 it is paused, and one button brings it back.
export function Share({ p, told, division }) {
  const { shares, save, change } = division;
  const mine = shares[p.id];
  const alone = working(shares).length === 1 && mine > 0;
  if (mine === 0) return html`<div class="share"><span class="row"><span>Paused</span><button type="button" class="btn" aria-label=${`Resume ${p.name}`} onClick=${() => save(resume(shares, p.id))}>Resume</button></span>
    <small>Starts nothing by itself</small></div>`;
  const low = least(working(shares).length);
  const less = mine - STEP < low ? (mine > low ? low : 0) : mine - STEP;
  const set = (value) => change(p.id, value);
  const typed = (event) => {
    const value = event.target.value.trim() === '' ? NaN : Number(event.target.value);
    if (Number.isFinite(value) && value !== mine) set(value);
    event.target.value = mine; // what holds is drawn again: typing past the ends is put right
  };
  return html`<div class="share"><span class="row" role="group" aria-label=${`Share of ${p.name}`}>
      <button type="button" class="tool" disabled=${alone} title=${alone ? 'The other projects are paused' : less ? `${less}%` : 'Pause'} aria-label=${less ? `Less for ${p.name}` : `Pause ${p.name}`} onClick=${() => set(less)}><${Icon} name=${less || alone ? 'minus' : 'pause'} size=${14} /></button>
      <span class="share-n"><input class="field" inputmode="numeric" aria-label=${`Percent of the work for ${p.name}`} disabled=${alone} value=${mine} onFocus=${(e) => e.target.select()} onChange=${typed} onKeyDown=${(e) => { if (e.key === 'Enter') e.target.blur(); }} />%</span>
      <button type="button" class="tool" disabled=${alone} title=${alone ? 'The other projects are paused' : `${mine + STEP}%`} aria-label=${`More for ${p.name}`} onClick=${() => set(mine + STEP)}><${Icon} name="plus" size=${14} /></button>
    </span>
    <small>${told.got === null ? 'No work done lately' : `Got ${Math.round(told.got)}% of the work lately`}</small></div>`;
}
