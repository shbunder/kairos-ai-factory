// The order of a project's own pages, changed by the owner: a page is dragged, by mouse or by touch, or moved with
// the arrow keys while it has the focus. Each move puts one page in front of another, so that two people who change
// the order at once both keep what they did (screens.py, `move`). Pages of a finished ticket can be put back.
import { html, useState, useRef, useEffect, useLayoutEffect, Icon, act } from './lib.js';

const moved = (list, from, to) => { const next = list.filter((_, i) => i !== from); next.splice(to, 0, list[from]); return next; };

// `pages`: those of the bar, in their order. `done`: those that stepped back, as their ticket is finished.
export function Order({ project, pages, done }) {
  const ids = pages.map((one) => one.id);
  const [list, setList] = useState(ids);
  const [drag, setDrag] = useState(null); // { id, from, start, high, list }: the page that is dragged
  const [said, say] = useState('');
  const focus = useRef(''), box = useRef(null);
  const known = ids.join('\n');
  useEffect(() => { box.current.querySelector('.page')?.focus({ preventScroll: true }); }, []);
  useEffect(() => { if (!drag) setList(ids); }, [known]); // what the hub says, unless a page is in the hand
  useLayoutEffect(() => { // a row that moved lost the focus on the way: it gets it back
    if (focus.current) box.current?.querySelector(`[data-page="${CSS.escape(focus.current)}"]`)?.focus({ preventScroll: true });
    focus.current = '';
  });
  const named = Object.fromEntries(pages.map((one) => [one.id, one.title]));
  const shown = [...list.filter((id) => named[id]), ...ids.filter((id) => !list.includes(id))];
  const send = (next, id) => {
    const at = next.indexOf(id);
    say(`${named[id]} is now ${at + 1} of ${next.length}`);
    act('POST', `projects/${project.id}/screens/${id}/move`, { before: next[at + 1] || '' });
  };
  const shift = (id, by) => {
    const from = shown.indexOf(id), to = Math.max(0, Math.min(shown.length - 1, from + by));
    if (to === from) return;
    const next = moved(shown, from, to);
    focus.current = id;
    setList(next);
    send(next, id);
  };
  const keys = (e, id) => {
    const by = { ArrowUp: -1, ArrowDown: 1, Home: -shown.length, End: shown.length }[e.key];
    if (by) { e.preventDefault(); shift(id, by); }
  };
  const down = (e, id) => {
    if (e.button) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({ id, from: shown.indexOf(id), start: e.clientY, high: e.currentTarget.getBoundingClientRect().height, list: shown });
  };
  const over = (e) => {
    if (!drag) return;
    const to = Math.max(0, Math.min(drag.list.length - 1, drag.from + Math.round((e.clientY - drag.start) / drag.high)));
    setList(moved(drag.list, drag.from, to));
  };
  const up = () => {
    if (!drag) return;
    if (shown.indexOf(drag.id) !== drag.from) send(shown, drag.id);
    setDrag(null);
  };
  return html`<div class="order" ref=${box}>
    <p class="dim hint">Drag a page, or move it with the arrow keys. The first ones stand in the bar.</p>
    <div role="list" aria-label=${`Order of the pages of ${project.name}`}>${shown.map((id) => html`<div role="listitem" key=${id}><button type="button" data-stay data-page=${id} class=${`page ${drag?.id === id ? 'lifted' : ''}`} aria-roledescription="page that can be moved" aria-label=${`${named[id]}, ${shown.indexOf(id) + 1} of ${shown.length}. Arrow keys move it`}
      onKeyDown=${(e) => keys(e, id)} onPointerDown=${(e) => down(e, id)} onPointerMove=${over} onPointerUp=${up} onPointerCancel=${up}><${Icon} name="grip-vertical" size=${16} cls="dim" /><span class="grow cut">${named[id]}</span></button></div>`)}</div>
    ${done.length > 0 && html`<h2 class="cap">Of finished tickets</h2>${done.map((one) => html`<div class="row put" key=${one.id}><span class="grow cut" title=${one.title}>${one.title}</span><span class="dim">${one.ticket}</span><button type="button" data-stay class="btn quiet" aria-label=${`Put ${one.title} back`} onClick=${() => act('POST', `projects/${project.id}/screens/${one.id}/stays`, { stays: true })}>Put back</button></div>`)}`}
    <span class="only-sr" aria-live="polite">${said}</span></div>`;
}
