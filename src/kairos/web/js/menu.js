// A word that opens a list, and the subpages of a page in a list at the left, which is such a word on a phone.
import { html, useRef, useState, useEffect, Icon } from './lib.js';

const SHUTS = ['mousedown', 'keydown', 'focusin', 'popstate']; // the last one: Back

// What opens is a list of links or buttons. It closes with Escape, with a press or the keyboard elsewhere, with Back,
// and when one of them is taken, except a button marked `data-stay`, which changes what the list shows.
export function Menu({ word, title, cls = '', on, children }) {
  const [open, set] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return;
    box.current.querySelector('.menu :is(a, button)')?.focus({ preventScroll: true });
    const shut = (e) => { if (e.type === 'popstate') set(false); else if (e.type === 'keydown' ? e.key === 'Escape' : !box.current.contains(e.target)) { set(false); if (e.type === 'keydown') box.current.querySelector('button').focus(); } };
    for (const kind of SHUTS) addEventListener(kind, shut);
    return () => { for (const kind of SHUTS) removeEventListener(kind, shut); };
  }, [open]);
  return html`<div class="opens ${cls}" ref=${box}><button type="button" class="word ${on ? 'on' : ''}" aria-expanded=${String(open)} aria-current=${on ? 'page' : undefined} title=${title} aria-label=${title} onClick=${() => set(!open)}>${word}<${Icon} name="chevron-down" size=${12} width=${2} /></button>
    ${open && html`<nav class="menu" aria-label=${title} onClick=${(e) => { if (e.target.closest('a, button:not([data-stay])')) set(false); }}>${children}</nav>`}</div>`;
}

// One of a list: a link with `to`, or a button with `press` where the choice has no address.
// `shows`: what stands in the list in place of the title, where it has more than a word.
const One = ({ one, cls, full }) => (one.to
  ? html`<a class=${cls} href=${one.to} aria-current=${one.on ? 'page' : undefined}>${(full && one.shows) || one.title}</a>`
  : html`<button type="button" class=${cls} aria-current=${one.on ? 'true' : undefined} onClick=${one.press}>${(full && one.shows) || one.title}</button>`);

// The one that is open, as a word that opens the others.
export const Choose = ({ label, groups, cls = '' }) => {
  const open = groups.flatMap((g) => g.items).find((one) => one.on);
  return html`<${Menu} cls="choose ${cls}" title=${`${label}: ${open?.title}. Choose another`} word=${html`<span class="cut">${open?.title}</span>`}>
    ${groups.map((g) => html`${g.title && html`<h2 class="cap">${g.title}</h2>`}${g.items.map((one) => html`<${One} key=${one.id} one=${one} />`)}`)}<//>`;
};

// A page with subpages. `groups`: [{ title, items: [{ id, title, on, to or press, shows }] }]. `tools`: what stands at
// the right above the subpage. Beside each other as in Documents; on a phone the list is one word above the subpage.
// `wide`: a list whose items say more than their title, as the sessions at work.
export const Subpages = ({ label, groups, tools, wide, children }) => html`<div class="split subs ${wide ? 'wide' : ''}"><nav aria-label=${label}>
    ${groups.map((g) => html`${g.title && html`<h2 class="cap">${g.title}${wide && html`<span class="ct">${g.items.length}</span>`}</h2>`}${g.items.map((one) => html`<${One} key=${one.id} one=${one} full cls="item ${one.on ? 'on' : ''}" />`)}`)}</nav>
  <section><div class="head ${tools ? '' : 'phone-only'}"><h1 class="only-sr">${label}</h1><${Choose} cls="phone-only" label=${label} groups=${groups} /><span class="grow"></span>${tools}</div>${children}</section></div>`;
