// The settings as rows (docs/page-design.md, "Settings"): each says what holds now, and opens in its place to change it.
// What was changed is saved together, from one line at the bottom that is there only then.
import { html, useState, useRef, useEffect, useLayoutEffect, Dialog } from './lib.js';
import { askBefore, inWords } from './unsaved.js';

// `says`: a line under the title. `now`: what holds, at the right. `hint`: a word there for who points at the row.
// Without `press` the row keeps by itself whether it is open.
export function Row({ title, says, now, hint, cls = '', open, press, children }) {
  const [mine, set] = useState(false);
  const shown = press ? open : mine;
  return html`<article class="set ${shown ? 'open' : ''} ${cls}">
    <button type="button" class="set-line" aria-expanded=${String(!!shown)} onClick=${press || (() => set(!mine))}><span class="set-name"><span>${title}</span>${says && html`<span class="dim">${says}</span>`}</span>
      ${(now || hint) && html`<span class="set-now dim">${hint && html`<span class="hint">${hint}</span>`}${now}</span>`}</button>
    ${shown && html`<div class="set-fields">${children}</div>`}</article>`;
}

// A row with its control on it, for what takes effect at once.
export const Flat = ({ title, says, children }) => html`<div class="set flat"><span class="set-name"><span>${title}</span>${says && html`<span class="dim">${says}</span>`}</span>${children}</div>`;

// One of a few words, all of them in sight.
export const Picks = ({ label, value, of, set }) => html`<span class="picks" role="group" aria-label=${label}>${of.map(([id, word]) => html`<button type="button" key=${id} aria-pressed=${String(id === value)} onClick=${() => set(id)}>${word}</button>`)}</span>`;

export const Part = ({ title, n, label, children }) => html`<section class="set-of" aria-label=${label}>${title && html`<h3>${title}${n > 0 && html`<span class="faint">${n}</span>`}</h3>`}${children}</section>`;

// Of the rows of a page one is open. The row you press stays under the pointer when one above it closes.
export function useOne() {
  const [open, set] = useState('');
  const held = useRef(null);
  useLayoutEffect(() => {
    const was = held.current;
    held.current = null;
    if (was?.row.isConnected) was.row.closest('.scroll').scrollTop += was.row.getBoundingClientRect().top - was.top;
  }, [open]);
  const press = (id) => (e) => { const row = e.currentTarget; held.current = { row, top: row.getBoundingClientRect().top }; set(open === id ? '' : id); };
  return [open, press, set];
}

// A button that asks for a name and adds something with it. `cannot`: why this name will not do, or nothing.
export function Adder({ word, label, hint, cannot, add }) {
  const [name, set] = useState(null);
  const box = useRef(null);
  useEffect(() => { if (name === '') box.current?.focus(); }, [name === null]);
  if (name === null) return html`<button type="button" class="btn add-set" onClick=${() => set('')}>${word}</button>`;
  const why = name.trim() && cannot(name.trim());
  const go = () => { if (name.trim() && !why) { add(name.trim()); set(null); } };
  return html`<div class="set-add"><input ref=${box} class="field" aria-label=${label} placeholder=${hint} value=${name} onInput=${(e) => set(e.target.value)} onKeyDown=${(e) => { if (e.key === 'Enter') { e.preventDefault(); go(); } else if (e.key === 'Escape') set(null); }} />
    <button type="button" class="btn" disabled=${!name.trim() || !!why} onClick=${go}>${word}</button><button type="button" class="btn quiet" onClick=${() => set(null)}>Cancel</button>${why && html`<span class="c-trouble">${why}</span>`}</div>`;
}

// The keyboard stays on the button that moved something, also when that is drawn anew. At the end of the list the
// button that goes the other way has it.
export const focusOn = (...labels) => requestAnimationFrame(() => {
  const all = [...document.querySelectorAll('.set-fields button')];
  labels.map((label) => all.find((one) => one.getAttribute('aria-label') === label)).find((one) => one && !one.disabled)?.focus();
});

// What is not saved yet, with its one Save. `within`: whether an address is still a part of this page. Leaving it asks
// once, and Escape stays.
export function Unsaved({ names, cannot, busy, save, back, within }) {
  const [leave, setLeave] = useState(null);
  const any = names.length > 0;
  const best = useRef(null);
  useEffect(() => { if (leave) best.current?.focus(); }, [!!leave]); // Enter keeps the work
  useEffect(() => {
    if (!any) return;
    const closing = (e) => { e.preventDefault(); };
    addEventListener('beforeunload', closing);
    const free = askBefore((to, go) => { if (within(to)) return false; setLeave(() => go); return true; });
    return () => { removeEventListener('beforeunload', closing); free(); };
  }, [any]);
  if (!any) return null;
  return html`<div class="unsaved" role="region" aria-label="Not saved yet"><p class="grow"><b>Not saved:</b> ${inWords(names)}.${cannot && html` <span class="c-trouble">${cannot}</span>`}</p>
      <button type="button" class="btn quiet" disabled=${busy} onClick=${back}>Put back</button><button type="button" class="btn main-act" disabled=${busy || !!cannot} onClick=${save}>Save</button></div>
    ${leave && html`<${Dialog} title="Save before you go?" close=${() => setLeave(null)} onSubmit=${async () => { if (await save()) leave(); else setLeave(null); }}>
      <p>This is not saved yet:</p><ul class="names">${names.map((name) => html`<li key=${name}>${name}</li>`)}</ul>${cannot && html`<p class="c-trouble">${cannot}</p>`}
      <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${() => { back(); leave(); }}>Leave without saving</button><button class="btn main-act" ref=${best} disabled=${busy || !!cannot}>Save and leave</button></div><//>`}`;
}
