// The bar of pages: the pages of the project, the project's own pages, and the settings. Board, Who is at work,
// Documents and Decisions stand in it always. Branches, Links, What happened and the project's own pages stand under
// More; the page that is open stands in the bar, never under More (docs/page-design.md, rule 10).
import { html, useRef, useState, useEffect, Icon, mayRule, atWork } from './lib.js';
import { KIND_ICON } from './screens.js';
import { fold } from './fold.js';

export const PAGES = [
  ['board', 'square-kanban', 'Board'],
  ['sessions', 'users-round', 'Who is at work'],
  ['docs', 'book-text', 'Documents'],
  ['decisions', 'scale', 'Decisions'],
  ['branches', 'git-branch', 'Branches'],
  ['screens/links', 'link', 'Links'],
  ['activity', 'activity', 'What happened'],
];
const ALWAYS = ['board', 'sessions', 'docs', 'decisions'];
const PHONE = '(max-width: 760px)';

export function Bar({ project, at, screens, asks, sessions, machines, tip }) {
  const bar = useRef(null);
  const [room, setRoom] = useState({ long: Infinity, phone: false });
  const [more, setMore] = useState(null); // where its list stands, while it is open
  useEffect(() => { const look = () => { const phone = matchMedia(PHONE).matches; setRoom({ phone, long: phone ? bar.current.clientWidth - 8 : bar.current.clientHeight }); setMore(null); }; const seen = new ResizeObserver(look); seen.observe(bar.current); return () => seen.disconnect(); }, []);
  useEffect(() => { if (!more) return; document.querySelector('.more a').focus(); const shut = (e) => { if (e.type === 'keydown' ? e.key === 'Escape' : !e.target.closest('.more, .bar')) { setMore(null); if (e.type === 'keydown') bar.current.querySelector('button').focus(); } }; addEventListener('mousedown', shut); addEventListener('keydown', shut); return () => { removeEventListener('mousedown', shut); removeEventListener('keydown', shut); }; }, [!!more]);
  const tips = (title) => ({ onMouseEnter: (e) => tip(title, e.currentTarget), onMouseLeave: () => tip(null), onFocus: (e) => tip(title, e.currentTarget), onBlur: () => tip(null) });
  const link = ({ to, icon, title, on, badge }) => html`<a key=${to} href=${to} class=${on ? 'on' : ''} aria-label=${title} aria-current=${on ? 'page' : undefined} ...${tips(title)} onClick=${() => tip(null)}><${Icon} name=${icon} size=${22} width=${1.5} />${badge}</a>`;
  const base = project && `/p/${project.id}`;
  const busy = sessions.filter((s) => atWork(s, machines)).length;
  const home = { to: '/', icon: 'boxes', title: 'All projects', on: at[0] === undefined, badge: asks.length > 0 && html`<span class="badge">${asks.length}</span>` };
  const pages = project ? PAGES.map(([id, icon, title]) => ({ key: id, to: `${base}/${id}`, icon, title, on: at[0] === 'p' && at.slice(2, id.includes('/') ? 4 : 3).join('/') === id, badge: id === 'sessions' && busy > 0 && html`<span class="badge live">${busy}</span>` })) : [];
  const own = project ? screens.map((s) => ({ key: `screens/${s.id}`, to: `${base}/screens/${s.id}`, own: true, icon: s.settings.icon || KIND_ICON[s.kind], title: s.title, on: at[2] === 'screens' && at[3] === s.id })) : [];
  const last = [...(project && mayRule(project) ? [{ key: 'settings', to: `${base}/settings`, icon: 'sliders-horizontal', title: `${project.name} settings`, on: at[2] === 'settings' }] : []), { key: 'all-settings', to: '/settings', icon: 'settings', title: 'Settings', on: at[0] === 'settings' }];
  // On a phone the settings fold away too; elsewhere they keep their place at the bottom.
  const [size, line, stay] = room.phone ? [56, 9, []] : [46, 21, last];
  const all = [...pages, ...own, ...(room.phone ? last : [])];
  const open = all.find((one) => one.on);
  const fixed = pages.filter((one) => ALWAYS.includes(one.key));
  const first = [...fixed, ...(open && !fixed.includes(open) ? [open] : [])];
  const under = all.filter((one) => !first.includes(one));
  const room_for = Math.floor((room.long - (pages.length ? line : 0) - (own.length ? line : 0)) / size) - stay.length;
  const [shown, dropped] = fold(first, room_for - (under.length > 0 ? 1 : 0)); // one place is for More, when there is a list under it
  const rest = [...dropped, ...under];
  const moreLink = (one) => html`<a key=${one.to} href=${one.to} onClick=${() => setMore(null)}><${Icon} name=${one.icon} size=${16} cls="dim" /><span class="grow cut">${one.title}</span></a>`;
  const openMore = (e) => { const b = e.currentTarget.getBoundingClientRect(); tip(null); setMore(more ? null : room.phone ? `right:6px;bottom:${innerHeight - b.top + 4}px` : `bottom:${Math.max(8, innerHeight - b.bottom)}px;${b.left > innerWidth / 2 ? `right:${innerWidth - b.left + 4}px` : `left:${b.right + 4}px`}`); };
  return html`<nav class="bar" aria-label="Pages" ref=${bar}>${link(home)}${shown.length > 0 && html`<hr />`}${shown.map((one, i) => html`${one.own && i > 0 && !shown[i - 1].own && html`<hr />`}${link(one)}`)}
    ${rest.length > 0 && html`<button aria-label="More pages" aria-haspopup="true" aria-expanded=${String(!!more)} ...${tips('More')} onClick=${openMore}><${Icon} name="ellipsis" size=${22} width=${1.5} /></button>`}<span class="gap"></span>${stay.map(link)}</nav>
    ${more && rest.length > 0 && html`<nav class="menu more" aria-label="More pages" style=${more}>${rest.map(moreLink)}</nav>`}`;
}
