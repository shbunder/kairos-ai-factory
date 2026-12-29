// Yesterday, for the owner: what the hub's own records say of it (summary.py). On the home page it is one small line,
// which opens to a line for each project; History of that project shows the day whole.
import { html, useState, Icon } from './lib.js';
import { dayWords, newsWords } from './stands.js';

export function News({ projects }) {
  const [open, set] = useState(false);
  const told = projects.filter((p) => p.yesterday);
  const some = told.filter((p) => dayWords(p.yesterday));
  const words = newsWords(told.map((p) => p.yesterday));
  if (!some.length) return html`<p class="dim">${words}</p>`;
  return html`<button type="button" class="news dim" aria-expanded=${String(open)} onClick=${() => set(!open)}>${words}<${Icon} name=${open ? 'chevron-down' : 'chevron-right'} size=${14} /></button>
    ${open && html`<ul class="news-of">${some.map((p) => html`<li key=${p.id}><a href=${`/p/${p.id}/history`}><b>${p.name}</b> <span class="dim">${dayWords(p.yesterday)}</span></a></li>`)}</ul>`}`;
}
