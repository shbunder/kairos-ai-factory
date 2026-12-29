// The one bar at the top of every page: the project, the four words that every project has, Kairos's field, the pages
// the project made itself, and the settings. The field is fixed; what stands beside it never pushes it
// (docs/page-design.md, "The bar").
import { html, useRef, useState, useEffect, useLayoutEffect, Icon, ago, mayRule } from './lib.js';
import { hue } from './pillar.js';
import { fold } from './fold.js';

export const PAGES = [['board', 'Board'], ['sessions', 'At work'], ['docs', 'Documents'], ['history', 'History']];
const NARROW = '(max-width: 960px)'; // as in app.css: the words stand under the project, and the field at the bottom

const SHUTS = ['mousedown', 'keydown', 'focusin', 'popstate']; // the last one: Back

// A word that opens a list of links under it. It closes with Escape, with a press or the keyboard elsewhere, with Back, and when
// one of the links is taken.
function Menu({ word, title, cls = '', on, children }) {
  const [open, set] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return;
    box.current.querySelector('.menu a')?.focus({ preventScroll: true });
    const shut = (e) => { if (e.type === 'popstate') set(false); else if (e.type === 'keydown' ? e.key === 'Escape' : !box.current.contains(e.target)) { set(false); if (e.type === 'keydown') box.current.querySelector('button').focus(); } };
    for (const kind of SHUTS) addEventListener(kind, shut);
    return () => { for (const kind of SHUTS) removeEventListener(kind, shut); };
  }, [open]);
  return html`<div class="opens ${cls}" ref=${box}><button type="button" class="word ${on ? 'on' : ''}" aria-expanded=${String(open)} aria-current=${on ? 'page' : undefined} title=${title} aria-label=${title} onClick=${() => set(!open)}>${word}<${Icon} name="chevron-down" size=${12} width=${2} /></button>
    ${open && html`<nav class="menu" aria-label=${title} onClick=${(e) => { if (e.target.closest('a')) set(false); }}>${children}</nav>`}</div>`;
}

function Projects({ projects, project, asks }) {
  const waits = (p) => asks.filter((a) => a.project === p.id).length;
  return html`<${Menu} cls="which" title=${`${project?.name || 'All projects'}. Go to another project`} word=${html`${project && html`<i class=${`hue ${hue(project)}`}></i>`}<b class="cut">${project?.name || 'All projects'}</b>`}>
    <a href="/" aria-current=${project ? undefined : 'page'}>All projects</a>
    ${projects.map((p) => html`<a key=${p.id} href=${`/p/${p.id}/board`} aria-current=${p.id === project?.id ? 'page' : undefined}><i class=${`hue ${hue(p)}`}></i><span class="grow cut">${p.name}</span>${waits(p) > 0 && html`<span class="c-bronze">${waits(p)} for you</span>`}</a>`)}<//>`;
}

// A project's own pages, in their order: as many as there is room for, which is measured, and the others under one
// word. Each is measured in a line that nobody sees, so that it is known before it stands in the bar.
function Own({ project, screens, at }) {
  const line = useRef(null), ruler = useRef(null);
  const [size, setSize] = useState(null);
  const items = screens.map((s) => ({ id: s.id, title: s.title, updated: s.updated, to: `/p/${project.id}/screens/${s.id}`, on: at[2] === 'screens' && at[3] === s.id }));
  const names = items.map((one) => one.title).join('\n');
  useLayoutEffect(() => {
    const look = () => { const [more, ...widths] = [...ruler.current.children].map((one) => Math.ceil(one.getBoundingClientRect().width)); setSize({ narrow: matchMedia(NARROW).matches, room: line.current.clientWidth, more, widths }); };
    look();
    const seen = new ResizeObserver(look); // of the words too: they are as wide as their font, which may come later
    for (const one of [line.current, ...ruler.current.children]) seen.observe(one);
    return () => seen.disconnect();
  }, [names]);
  const known = size?.widths.length === items.length;
  const [shown, rest] = !known || size.narrow ? [[], items] : items.length === 1 ? [items, []] : fold(items, size.widths, size.room, size.more);
  const open = items.find((one) => one.on);
  const few = !shown.length; // all of them stand under one word: that word is then the page that is open
  const listed = few ? items : rest;
  const count = `${items.length} ${items.length === 1 ? 'page' : 'pages'}`;
  const word = !few ? `${rest.length} more` : size?.narrow ? 'Pages' : html`<span class="cut">${open ? open.title : count}</span>`;
  return html`<div class="own" ref=${line}>
    <div class="ruler" ref=${ruler} aria-hidden="true"><span class="word">${items.length} more<i></i></span>${items.map((one) => html`<span class="word" key=${one.id}><span class="cut">${one.title}</span></span>`)}</div>
    ${known && html`${!few && html`<nav class="words" aria-label=${`Pages of ${project.name}`}>${shown.map((one) => html`<a key=${one.id} class="word ${one.on ? 'on' : ''}" href=${one.to} title=${one.title} aria-current=${one.on ? 'page' : undefined}><span class="cut">${one.title}</span></a>`)}</nav>`}
      ${rest.length > 0 && html`<${Menu} cls="rest-of" title=${few ? `${count} of ${project.name}${open ? `. ${open.title} is open` : ''}` : `${rest.length} more pages of ${project.name}`} on=${few && !!open} word=${word}>${listed.map((one) => html`<a key=${one.id} href=${one.to} aria-current=${one.on ? 'page' : undefined}><span class="grow cut" title=${one.title}>${one.title}</span><span class="dim">${ago(one.updated)}</span></a>`)}<//>`}`}</div>`;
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
