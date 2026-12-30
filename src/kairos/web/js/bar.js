// The one bar at the top of every page: the project, the four words that every project has, Kairos's field, the pages
// the project made itself, and the settings. The field is fixed; what stands beside it never pushes it
// (docs/page-design.md, "The bar").
import { html, useRef, useState, useLayoutEffect, ago, mayChange, mayRule } from './lib.js';
import { hue } from './pillar.js';
import { fold } from './fold.js';
import { Menu } from './menu.js';
import { Order } from './order.js';

export const PAGES = [['board', 'Board'], ['sessions', 'At work'], ['docs', 'Documents'], ['history', 'History']];
const NARROW = '(max-width: 960px)'; // as in app.css: the words stand under the project, and the field at the bottom

function Projects({ projects, project, asks }) {
  const waits = (p) => asks.filter((a) => a.project === p.id).length;
  return html`<${Menu} cls="which" title=${`${project?.name || 'All projects'}. Go to another project`} word=${html`${project && html`<i class=${`hue ${hue(project)}`}></i>`}<b class="cut">${project?.name || 'All projects'}</b>`}>
    <a href="/" aria-current=${project ? undefined : 'page'}>All projects</a>
    ${projects.map((p) => html`<a key=${p.id} href=${`/p/${p.id}/board`} aria-current=${p.id === project?.id ? 'page' : undefined}><i class=${`hue ${hue(p)}`}></i><span class="grow cut">${p.name}</span>${waits(p) > 0 && html`<span class="c-bronze">${waits(p)} for you</span>`}</a>`)}<//>`;
}

// A project's own pages, in their order: as many as there is room for, which is measured, and the others under one
// word. Each is measured in a line that nobody sees, so that it is known before it stands in the bar. A page of a
// finished ticket stands at the end of that word's list, unless it is the one that is open.
function Own({ project, screens, at }) {
  const line = useRef(null), ruler = useRef(null);
  const [size, setSize] = useState(null);
  const all = screens.map((s) => ({ id: s.id, title: s.title, updated: s.updated, ticket: s.ticket, finished: s.finished, to: `/p/${project.id}/screens/${s.id}`, on: at[2] === 'screens' && at[3] === s.id }));
  const items = all.filter((one) => !one.finished || one.on), done = all.filter((one) => one.finished && !one.on);
  const names = items.map((one) => one.title).join('\n');
  useLayoutEffect(() => {
    const look = () => { const [more, ...widths] = [...ruler.current.children].map((one) => Math.ceil(one.getBoundingClientRect().width)); setSize({ narrow: matchMedia(NARROW).matches, room: line.current.clientWidth, more, widths }); };
    look();
    const seen = new ResizeObserver(look); // of the words too: they are as wide as their font, which may come later
    for (const one of [line.current, ...ruler.current.children]) seen.observe(one);
    return () => seen.disconnect();
  }, [names]);
  const known = size?.widths.length === items.length;
  const room = known && done.length ? size.room - size.more - 2 : size?.room; // the word stands there for those that stepped back
  const [shown, rest] = !known || size.narrow ? [[], items] : items.length === 1 && !done.length ? [items, []] : fold(items, size.widths, room, done.length ? 0 : size.more);
  const open = items.find((one) => one.on);
  const few = !shown.length; // all of them stand under one word: that word is then the page that is open
  const listed = few ? items : rest;
  const pages = (n, kind = '') => `${n} ${kind}${n === 1 ? 'page' : 'pages'}`;
  const count = items.length ? pages(items.length) : `${done.length} finished`; // when all stepped back
  const word = !few ? (rest.length ? `${rest.length} more` : `${done.length} finished`) : size?.narrow ? 'Pages' : html`<span class="cut">${open ? open.title : count}</span>`;
  return html`<div class="own" ref=${line}>
    <div class="ruler" ref=${ruler} aria-hidden="true"><span class="word">${all.length} more<i></i></span>${items.map((one) => html`<span class="word" key=${one.id}><span class="cut">${one.title}</span></span>`)}</div>
    ${known && html`${!few && html`<nav class="words" aria-label=${`Pages of ${project.name}`}>${shown.map((one) => html`<a key=${one.id} class="word ${one.on ? 'on' : ''}" href=${one.to} title=${one.title} aria-current=${one.on ? 'page' : undefined}><span class="cut">${one.title}</span></a>`)}</nav>`}
      ${(rest.length > 0 || done.length > 0) && html`<${Menu} cls="rest-of" title=${few ? `${items.length ? count : `${pages(done.length)} of finished tickets`} of ${project.name}${open ? `. ${open.title} is open` : ''}` : `${pages(rest.length + done.length, 'more ')} of ${project.name}`} on=${few && !!open} word=${word}><${List} project=${project} items=${items} listed=${listed} done=${done} /><//>`}`}</div>`;
}

// What the word of the other pages opens: those pages, those of finished tickets, and the way to change the order.
function List({ project, items, listed, done }) {
  const [ordering, setOrdering] = useState(false);
  const page = (one, right) => html`<a key=${one.id} href=${one.to} aria-current=${one.on ? 'page' : undefined}><span class="grow cut" title=${one.title}>${one.title}</span><span class="dim">${right}</span></a>`;
  if (ordering) return html`<${Order} project=${project} pages=${items} done=${done} /><button type="button" class="change" onClick=${() => setOrdering(false)}>Done</button>`;
  return html`${listed.map((one) => page(one, ago(one.updated)))}
    ${done.length > 0 && html`<h2 class="cap">Of finished tickets</h2>${done.map((one) => page(one, one.ticket))}`}
    ${mayChange(project) && items.length + done.length > 1 && html`<button type="button" class="change dim" data-stay onClick=${() => setOrdering(true)}>Change the order</button>`}`;
}

// `field`: Kairos's field. `chat`: the word that opens and closes the talk with the orchestrator, where there is one.
export function Bar({ project, projects, at, screens, asks, field, chat }) {
  const base = project && `/p/${project.id}`;
  const open = at[0] !== 'p' ? '' : at[2] === 'screens' && at[3] === 'links' ? 'docs' : at[2] || 'board'; // the links stand in Documents
  const settings = at[0] === 'settings' || open === 'settings';
  return html`<header class="top">
    <div class="left"><${Projects} projects=${projects} project=${project} asks=${asks} />
      ${project && html`<nav class="words four" aria-label="Pages of every project">${PAGES.map(([id, title]) => html`<a key=${id} class="word ${open === id ? 'on' : ''}" href=${`${base}/${id}`} aria-current=${open === id ? 'page' : undefined}>${title}</a>`)}</nav>`}</div>
    ${field}
    <div class="right">${project && screens.length > 0 && html`<${Own} key=${project.id} project=${project} screens=${screens} at=${at} />`}
      <div class="ends">${chat}<a class="word ${settings ? 'on' : ''}" href=${project && mayRule(project) ? `${base}/settings` : '/settings'} aria-current=${settings ? 'page' : undefined}>Settings</a></div></div></header>`;
}
