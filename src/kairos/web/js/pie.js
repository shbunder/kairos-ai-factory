// The pie: one bar, divided over the projects by the owner's shares. A part is dragged at its right edge, or its edge
// is focused and moved with the arrow keys. Beside the bar, each project says what it was given and what it got.
// The hub keeps the rule (the others move in proportion, and all stay at 100); the same rule here only previews a drag.
import { html, useState, useRef, act } from './lib.js';

// The same rule as `shares.give` on the hub: the others move in proportion, so that all stay at 100.
export function movedTo(parts, id, value) {
  const others = parts.filter((p) => p.id !== id);
  const total = others.reduce((sum, p) => sum + p.share, 0);
  const rest = 100 - value;
  return parts.map((p) => {
    if (p.id === id) return { ...p, share: value };
    if (total > 0) return { ...p, share: (p.share * rest) / total };
    return { ...p, share: others.length ? rest / others.length : 0 };
  });
}

const before = (parts, id) => {
  let sum = 0;
  for (const p of parts) {
    if (p.id === id) return sum;
    sum += p.share;
  }
  return sum;
};

const clamp = (value) => Math.max(0, Math.min(100, value));
const round = (value) => Math.round(value);
const KEYS = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10 };

export function Pie({ projects }) {
  const [drag, setDrag] = useState(null); // { id, parts } while a part is dragged or moved from the keyboard
  const bar = useRef(null);
  const given = projects.map((p) => ({ id: p.id, share: p.given }));
  const parts = drag ? drag.parts : given;
  const many = projects.length > 1;

  const save = async (id, value) => {
    const next = movedTo(given, id, value);
    setDrag({ id, parts: next });
    const told = await act('PUT', `projects/${id}/share`, { share: value });
    setDrag(null);
    return told;
  };

  const onPointerDown = (event, id) => {
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({ id, parts: given });
  };

  const onPointerMove = (event, id) => {
    if (!drag || drag.id !== id || !bar.current) return;
    const box = bar.current.getBoundingClientRect();
    const at = ((event.clientX - box.left) / box.width) * 100;
    const value = clamp(round(at - before(drag.parts, id)));
    setDrag({ id, parts: movedTo(drag.parts, id, value) });
  };

  const onPointerUp = (id) => {
    if (!drag || drag.id !== id) return;
    const value = drag.parts.find((p) => p.id === id).share;
    save(id, clamp(round(value)));
  };

  const onKey = (event, id, current) => {
    const step = event.shiftKey ? 5 : 1;
    let value = null;
    if (event.key === 'Home') value = 0;
    else if (event.key === 'End') value = 100;
    else if (event.key in KEYS) value = clamp(round(current + KEYS[event.key] * (event.key.startsWith('Page') ? 10 : step)));
    if (value === null) return;
    event.preventDefault();
    save(id, value);
  };

  return html`<div class="pie">
    <div class="pie-bar" ref=${bar} role="group" aria-label="Share of the work of each project">
      ${parts.map((p) => {
        const name = projects.find((x) => x.id === p.id)?.name || p.id;
        return html`<i key=${p.id} style=${`width:${p.share}%`} title=${`${name}: ${round(p.share)}%`}></i>`;
      })}
      ${many && parts.map((p, i) => {
        const name = projects.find((x) => x.id === p.id)?.name || p.id;
        const at = parts.slice(0, i + 1).reduce((sum, x) => sum + x.share, 0);
        return html`<button key=${`h-${p.id}`} type="button" class="pie-handle" style=${`left:${at}%`} role="slider"
          aria-label=${`Share of ${name}`} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${round(p.share)}
          aria-valuetext=${`${round(p.share)}% of the work`}
          onPointerDown=${(e) => onPointerDown(e, p.id)} onPointerMove=${(e) => onPointerMove(e, p.id)}
          onPointerUp=${() => onPointerUp(p.id)} onKeyDown=${(e) => onKey(e, p.id, p.share)}></button>`;
      })}
    </div>
    <ul class="pie-legend">
      ${projects.map((p) => html`<li key=${p.id}>
        <span class="pie-name cut">${p.name}</span>
        <span class="dim">given ${round(p.given)}%</span>
        <span>got ${p.got === null ? 'nothing yet' : `${round(p.got)}%`}</span>
        ${p.why && html`<span class="pie-why">${p.why}</span>`}
      </li>`)}
    </ul>
  </div>`;
}
