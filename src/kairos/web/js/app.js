// The frame: the bar with pages, the conversation, the palette, and which page shows.
import { html, render, useState, useEffect, useMemo, useRef, Icon, Helmet, MACHINE, useData, useAddress, call, go, listen, onSignedOut, remembered, toast, Ask, Problem, mayRule, atWork } from './lib.js';
import { Home } from './home.js';
import { Talos } from './talos.js';
import { Board, Happened } from './board.js';
import { Sessions } from './sessions.js';
import { Branches } from './branches.js';
import { Docs } from './docs.js';
import { Decisions } from './decisions.js';
import { Screen, KIND_ICON } from './screens.js';
import { Chat } from './chat.js';
import { leadNow } from './leads.js';
import { LeadSetUp } from './leadsetup.js';
import { withLead } from './leads.js';
import { Settings, ProjectSettings } from './settings.js';
import { isNewer } from './version.js';
import { useNew } from './told.js';
import { fold } from './fold.js';

const PAGES = [['board', 'square-kanban', 'Board'], ['sessions', 'users-round', 'Who is at work'], ['branches', 'git-branch', 'Branches'], ['docs', 'book-text', 'Documents'], ['screens/links', 'link', 'Links'], ['decisions', 'scale', 'Decisions'], ['activity', 'activity', 'What happened']];

function Door({ enter, why }) {
  const [key, set] = useState('');
  const [said, setSaid] = useState('');
  return html`<div class="door"><form onSubmit=${async (e) => { e.preventDefault(); try { await call('POST', 'sign-in', { key }); enter(); } catch (problem) { setSaid(problem.message); } }}>
    <${Talos} mood="calm" /><h1>ΚΑΙΡΟΣ</h1><p class="dim">The right moment to build. The owner signs in with a key: it is in the file owner.key, in the folder where the factory keeps its data.</p>
    ${why && why !== 'Sign in first.' && html`<p class="c-trouble" role="alert">${why}</p>`}
    <input class="field" type="password" autocomplete="current-password" aria-label="Your key" placeholder="kairos_owner_…" value=${key} onInput=${(e) => set(e.target.value)} />${said && html`<p class="c-trouble" role="alert">${said}</p>`}<button class="btn main-act" disabled=${!key}>Sign in</button></form></div>`;
}

const PHONE = '(max-width: 760px)';
function Bar({ project, at, screens, asks, sessions, tip }) {
  const bar = useRef(null);
  const [room, setRoom] = useState({ long: Infinity, phone: false });
  const [more, setMore] = useState(null); // where its list stands, while it is open
  useEffect(() => { const look = () => { const phone = matchMedia(PHONE).matches; setRoom({ phone, long: phone ? bar.current.clientWidth - 8 : bar.current.clientHeight }); setMore(null); }; const seen = new ResizeObserver(look); seen.observe(bar.current); return () => seen.disconnect(); }, []);
  useEffect(() => { if (!more) return; document.querySelector('.more a').focus(); const shut = (e) => { if (e.type === 'keydown' ? e.key === 'Escape' : !e.target.closest('.more, .bar')) { setMore(null); if (e.type === 'keydown') bar.current.querySelector('button').focus(); } }; addEventListener('mousedown', shut); addEventListener('keydown', shut); return () => { removeEventListener('mousedown', shut); removeEventListener('keydown', shut); }; }, [!!more]);
  const tips = (title) => ({ onMouseEnter: (e) => tip(title, e.currentTarget), onMouseLeave: () => tip(null), onFocus: (e) => tip(title, e.currentTarget), onBlur: () => tip(null) });
  const link = ({ to, icon, title, on, badge }) => html`<a key=${to} href=${to} class=${on ? 'on' : ''} aria-label=${title} aria-current=${on ? 'page' : undefined} ...${tips(title)} onClick=${() => tip(null)}><${Icon} name=${icon} size=${22} width=${1.5} />${badge}</a>`;
  const base = project && `/p/${project.id}`;
  const busy = sessions.filter(atWork).length;
  const home = { to: '/', icon: 'boxes', title: 'All projects', on: at[0] === undefined, badge: asks.length > 0 && html`<span class="badge">${asks.length}</span>` };
  const pages = project ? PAGES.map(([id, icon, title]) => ({ to: `${base}/${id}`, icon, title, on: at[0] === 'p' && at.slice(2, id.includes('/') ? 4 : 3).join('/') === id, badge: id === 'sessions' && busy > 0 && html`<span class="badge live">${busy}</span>` })) : [];
  const own = project ? screens.map((s) => ({ to: `${base}/screens/${s.id}`, own: true, icon: s.settings.icon || KIND_ICON[s.kind], title: s.title, on: at[2] === 'screens' && at[3] === s.id })) : [];
  const last = [...(project && mayRule(project) ? [{ to: `${base}/settings`, icon: 'sliders-horizontal', title: `${project.name} settings`, on: at[2] === 'settings' }] : []), { to: '/settings', icon: 'settings', title: 'Settings', on: at[0] === 'settings' }];
  // On a phone the settings fold away too; elsewhere they keep their place at the bottom.
  const [size, line, stay] = room.phone ? [56, 9, []] : [46, 21, last];
  const [shown, rest] = fold([...pages, ...own, ...(room.phone ? last : [])], Math.floor((room.long - (pages.length ? line : 0) - (own.length ? line : 0)) / size) - 1 - stay.length);
  const open = (e) => { const b = e.currentTarget.getBoundingClientRect(); tip(null); setMore(more ? null : room.phone ? `right:6px;bottom:${innerHeight - b.top + 4}px` : `bottom:${Math.max(8, innerHeight - b.bottom)}px;${b.left > innerWidth / 2 ? `right:${innerWidth - b.left + 4}px` : `left:${b.right + 4}px`}`); };
  return html`<nav class="bar" aria-label="Pages" ref=${bar}>${link(home)}${shown.length > 0 && html`<hr />`}${shown.map((one, i) => html`${one.own && i > 0 && !shown[i - 1].own && html`<hr />`}${link(one)}`)}
    ${rest.length > 0 && html`<button aria-label="More pages" aria-haspopup="true" aria-expanded=${String(!!more)} ...${tips('More')} onClick=${open}><${Icon} name="ellipsis" size=${22} width=${1.5} /></button>`}<span class="gap"></span>${stay.map(link)}</nav>
    ${more && rest.length > 0 && html`<nav class="menu more" aria-label="More pages" style=${more}>${rest.map((one) => html`<a key=${one.to} href=${one.to} onClick=${() => setMore(null)}><${Icon} name=${one.icon} size=${16} cls="dim" /><span class="grow cut">${one.title}</span></a>`)}</nav>`}`;
}

function Picker({ projects, project, asks }) {
  const [open, set] = useState(false);
  useEffect(() => { if (!open) return; const shut = (e) => (e.type === 'keydown' ? e.key === 'Escape' : !e.target.closest('.picker')) && set(false); addEventListener('mousedown', shut); addEventListener('keydown', shut); return () => { removeEventListener('mousedown', shut); removeEventListener('keydown', shut); }; }, [open]);
  return html`<div class="picker" style="position:relative"><button class="pick" aria-haspopup="menu" aria-expanded=${String(open)} onClick=${() => set(!open)}><span class="cut">${project?.name || 'All projects'}</span><${Icon} name="chevron-down" size=${14} cls="faint" /></button>
    ${open && html`<div class="menu" role="menu" style="top:32px;left:0"><button role="menuitem" onClick=${() => { set(false); go('/'); }}><${Icon} name="boxes" cls="dim" />All projects</button>${projects.map((p) => html`<button role="menuitem" onClick=${() => { set(false); go(`/p/${p.id}/board`); }}><${Icon} name=${p.id === project?.id ? 'check' : 'square-kanban'} cls=${p.id === project?.id ? 'c-bronze' : 'dim'} /><span class="grow cut">${p.name}</span>${p.asks > 0 && html`<span class="chip bronze">${p.asks}</span>`}</button>`)}</div>`}</div>`;
}

function Palette({ project, projects, screens, close }) {
  const [words, set] = useState('');
  const [found, setFound] = useState([]);
  const [at, setAt] = useState(0);
  const box = useRef(null);
  useEffect(() => { const before = document.activeElement; box.current.focus(); return () => before?.focus?.(); }, []);
  useEffect(() => { setAt(0); if (!words.trim()) { setFound([]); return; } let live = true; const timer = setTimeout(async () => { const rows = await call('GET', `search?words=${encodeURIComponent(words)}&project=${project?.id || ''}`).catch(() => []); if (live) setFound(rows); }, 120); return () => { live = false; clearTimeout(timer); }; }, [words, project?.id]);
  const pages = [...(project ? [...PAGES.map(([id, icon, title]) => [`/p/${project.id}/${id}`, icon, title]), ...screens.map((s) => [`/p/${project.id}/screens/${s.id}`, s.settings.icon || KIND_ICON[s.kind], s.title])] : []), ...projects.filter((p) => p.id !== project?.id).map((p) => [`/p/${p.id}/board`, 'square-kanban', p.name]), ['/', 'boxes', 'All projects'], ['/settings', 'settings', 'Settings']];
  const rows = [...found.map((f) => ({ to: `/p/${f.project}/${f.kind === 'doc' ? 'docs' : 'board'}/${f.ref}`, icon: f.kind === 'doc' ? 'file-text' : 'bookmark', title: f.title, more: f.part })), ...pages.filter(([, , t]) => t.toLowerCase().includes(words.toLowerCase())).map(([to, icon, title]) => ({ to, icon, title }))];
  const pick = (row) => { if (row) { close(); go(row.to); } };
  return html`<div class="veil" onMouseDown=${(e) => e.target === e.currentTarget && close()}><div class="dialog palette" role="dialog" aria-modal="true" aria-label="Search"><input ref=${box} aria-label="Search tickets, documents and pages" placeholder=${project ? `Search ${project.name}` : 'Search everything'} value=${words} onInput=${(e) => set(e.target.value)}
      onKeyDown=${(e) => { if (e.key === 'ArrowDown') { e.preventDefault(); setAt(Math.min(at + 1, rows.length - 1)); } if (e.key === 'ArrowUp') { e.preventDefault(); setAt(Math.max(at - 1, 0)); } if (e.key === 'Enter') pick(rows[at]); if (e.key === 'Escape') close(); }} />
    <ul role="listbox">${rows.map((r, i) => html`<li role="option" aria-selected=${String(i === at)} class=${i === at ? 'on' : ''} ref=${(el) => i === at && el?.scrollIntoView({ block: 'nearest' })} onMouseMove=${() => setAt(i)} onClick=${() => pick(r)}><${Icon} name=${r.icon} cls="dim" /><span class="cut" style="flex:0 1 auto">${r.title}</span>${r.more && html`<span class="faint cut grow" style="font-size:12px">${r.more}</span>`}</li>`)}${!rows.length && html`<li class="faint">Nothing found</li>`}</ul></div></div>`;
}

function Toast() {
  const [it, set] = useState(null);
  toast.show = set;
  useEffect(() => { if (!it) return; const timer = setTimeout(() => set(null), it.kind ? 7000 : 2500); return () => clearTimeout(timer); }, [it]);
  return it && html`<div class="toast" role=${it.kind ? 'alert' : 'status'}><${Icon} name=${it.kind ? 'triangle-alert' : 'check'} cls=${it.kind ? 'c-trouble' : 'c-alive'} />${it.text}</div>`;
}

function Activity({ project }) {
  const { data, error } = useData(`projects/${project.id}/activity`, project.id, ['activity']);
  return html`<div class="head"><h1>What happened</h1></div><div class="scroll"><div class="page" style="max-width:820px">${data ? html`<${Happened} list=${data} keys base=${`/p/${project.id}`} />` : html`<${Problem} error=${error} />`}</div></div>`;
}

function Asks({ asks }) {
  const [open, set] = useState(false);
  if (!asks.length) return null;
  return html`<div class="panel wants"><button class="askbar" aria-expanded=${String(open)} onClick=${() => set(!open)}><${Icon} name="hand" size=${15} width=${1.9} /><span class="cut grow">${asks.length === 1 ? asks[0].question : `${asks.length} things wait for you: ${asks[0].question}`}</span><${Icon} name=${open ? 'chevron-down' : 'chevron-right'} size=${15} /></button>
    ${open && html`<div class="asks" style="flex:none;max-height:56vh;overflow:auto;padding:12px 16px">${asks.map((a) => html`<${Ask} key=${a.id} ask=${a} />`)}</div>`}</div>`;
}

const Newer = () => html`<div class="newer" role="status"><${Icon} name="refresh-cw" size=${15} /><span class="grow">There is a newer version of this page.</span><button class="btn" onClick=${() => location.reload()}>Load it</button></div>`;

// The gap between the page and the chat: drag it, or use the arrow keys, to give one of them more room.
function Sash({ width, set, right }) {
  const fit = (w) => Math.round(Math.min(Math.max(w, 240), Math.max(240, innerWidth - 480)));
  const by = { ArrowLeft: right ? -24 : 24, ArrowRight: right ? 24 : -24 };
  const drag = (e) => { e.preventDefault(); const [from, at] = [e.clientX, width]; const move = (m) => set(fit(at + (right ? m.clientX - from : from - m.clientX))); const end = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', end); document.body.classList.remove('sizing'); }; document.body.classList.add('sizing'); addEventListener('pointermove', move); addEventListener('pointerup', end); };
  return html`<div class="sash" role="separator" aria-orientation="vertical" aria-label="Width of the chat" aria-valuenow=${width} aria-valuemin="240" tabindex="0" title="Drag to resize" onPointerDown=${drag} onDblClick=${() => set(380)} onKeyDown=${(e) => { if (by[e.key]) { e.preventDefault(); set(fit(width + by[e.key])); } }}></div>`;
}

function App() {
  const { at, here, talking } = useAddress();
  const [live, setLive] = useState(true);
  const [newer, setNewer] = useState(false);
  const [look, setLook] = remembered('look', { theme: 'dark', right: false, notify: false });
  const [chat, setChat] = remembered('chat', innerWidth > 1180);
  const [last, setLast] = remembered('project', null);
  const [settingUp, setSettingUp] = useState(null); // a lead, by its id; empty is a new one
  const [talksWith, setWith] = remembered('lead', 'orchestrator');
  const [width, setWidth] = remembered('chat-width', 380);
  const [finding, setFinding] = useState(false);
  const [tip, setTip] = useState(null);
  const { data: overview, error, again } = useData('overview', '', ['projects', 'people', 'tickets', 'asks', 'machines', 'sessions', 'decisions']);
  const id = at[0] === 'p' ? at[1] : at.length ? last : null;
  const project = overview?.projects.find((p) => p.id === id);
  const leads = (project?.team || []).filter((one) => one.lead);
  const lead = leads.find((one) => one.id === talksWith) || leads.find((one) => one.id === 'orchestrator');
  const inProject = at[0] === 'p';
  const rules = inProject && project && mayRule(project);
  const talk = (id) => go(withLead(here, id));
  const stopTalking = () => { setChat(false); go(withLead(here, ''), false, true); };
  const toggle = () => { if (talking) stopTalking(); else if (rules) talk(lead.id); };
  const brought = (useData(project ? `projects/${project.id}/screens` : null, project?.id, ['screens']).data || []).filter((one) => !one.standard);

  useEffect(() => listen(setLive, (version) => setNewer(isNewer(version))), []);
  document.documentElement.dataset.theme = look.theme; // before what is drawn below, which reads it
  useEffect(() => { if (at[0] === 'p' && at[1] !== last) setLast(at[1]); }, [at[1]]);
  useEffect(() => { const key = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'k') { e.preventDefault(); setFinding((on) => !on); } if ((e.metaKey || e.ctrlKey) && e.key === 'j') { e.preventDefault(); toggle(); } }; addEventListener('keydown', key); return () => removeEventListener('keydown', key); }, [here, rules, lead?.id]);
  // The address says whose conversation is open. A wide page opens the last one again, in each project you come to.
  useEffect(() => { if (rules && chat && !talking && innerWidth > 1180) go(withLead(here, lead.id), true); }, [rules && project.id]);
  useEffect(() => { if (rules && leads.some((one) => one.id === talking)) { setWith(talking); setChat(true); } }, [rules, talking]);
  const waiting = (overview?.asks || []).filter((a) => a.yours);
  useEffect(() => { document.title = `${waiting.length ? `(${waiting.length}) ` : ''}${project?.name ? `${project.name} · ` : ''}Kairos`; }, [waiting.length, project?.name]);
  useNew(overview ? waiting : null, (a) => {
    if (!look.notify || !document.hidden) return;
    const n = new Notification(a.question, { body: a.advice.slice(0, 160), tag: a.id, icon: new URL('../mark.svg', import.meta.url).href });
    n.onclick = () => { focus(); go('/'); };
  });

  if (error && !overview) return html`<div class="door"><div class="empty broken"><h2>Kairos cannot be reached</h2><p>${error.message}</p><button class="btn" onClick=${again}>Try again</button></div></div>`;
  if (!overview) return null;
  const sessions = overview.sessions;
  const mine = project ? sessions.filter((s) => s.project === project.id) : [];
  const asks = project ? waiting.filter((a) => a.project === project.id) : [];
  const open = project ? overview.asks.filter((a) => a.project === project.id) : [];
  const off = overview.machines.some((m) => !m.on);
  const part = at.slice(3);
  const shared = { project, overview, part, sessions: mine, asks };
  const page = !inProject ? (at[0] === 'settings' ? html`<${Settings} overview=${overview} look=${look} setLook=${setLook} />` : html`<${Home} overview=${overview} />`)
    : !project ? html`<${Problem} error=${new Error(`There is no project ${id}.`)} />`
    : { board: html`<${Board} key=${id} ...${shared} />`, sessions: html`<${Sessions} ...${shared} asks=${open} />`, branches: html`<${Branches} ...${shared} />`, docs: html`<${Docs} key=${id} ...${shared} />`, decisions: html`<${Decisions} key=${id} project=${project} />`, activity: html`<${Activity} project=${project} />`, settings: mayRule(project) ? html`<${ProjectSettings} key=${id} project=${project} overview=${overview} refresh=${again} part=${part[0]} setUp=${setSettingUp} />` : html`<${Problem} error=${new Error('Only the owner changes the settings of a project.')} />`, screens: html`<${Screen} key=${part[0]} project=${project} id=${part[0]} />` }[at[2] || 'board'] || html`<${Problem} error=${new Error('There is no such page.')} />`;
  const plan = overview.machines.filter((m) => m.on).flatMap((m) => m.report.plan || []).sort((a, b) => b.percent - a.percent)[0];
  const working = sessions.filter(atWork).length;
  const key = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl ';
  const wanted = rules && leads.some((one) => leadNow(one, { sessions: mine, asks, me: overview.me.id, on: true }).state === 'waiting');

  return html`<div class="frame ${look.right ? 'right' : ''}">
    <header class="top"><div class="who"><a class="mark ${waiting.length ? 'wants' : off ? 'trouble' : ''}" href="/" aria-label="Kairos, all projects"><${Helmet} size=${25} /></a><${Picker} projects=${overview.projects} project=${inProject ? project : null} asks=${waiting} /></div>
      <button class="find wide-only" onClick=${() => setFinding(true)}><${Icon} name="search" size=${14} /><span class="grow cut">Search tickets, documents and pages</span><kbd>${key}K</kbd></button>
      <div class="row" style="gap:2px"><button class="tool phone-only" aria-label="Search" onClick=${() => setFinding(true)}><${Icon} name="search" size=${18} /></button>${rules && html`<button class="tool" style="position:relative" aria-pressed=${String(!!talking)} title=${`${talking ? 'Close' : 'Open'} the chat with the leads (${key}J)`} aria-label="Chat with the leads" onClick=${toggle}><${Icon} name="panel-right" size=${17} />${!talking && wanted && html`<span class="dot waiting" style="position:absolute;top:4px;right:3px"></span>`}</button>`}</div></header>
    <${Bar} project=${project} at=${at} screens=${brought} asks=${waiting} sessions=${mine} tip=${(text, el) => setTip(text && matchMedia('(min-width: 761px)').matches ? { text, box: el.getBoundingClientRect() } : null)} />
    <main class="main">${newer && html`<${Newer} />`}${inProject && project && html`<${Asks} key=${id} asks=${[...asks, ...(overview.on_its_way || []).filter((a) => a.project === project.id)]} />`}<div class="panel grow">${page}</div></main>
    ${talking && inProject && project && html`<${Sash} width=${width} set=${setWidth} right=${look.right} /><${Chat} key=${project.id} project=${project} overview=${overview} sessions=${mine} asks=${asks} leads=${leads} id=${talking} here=${here} width=${width} setUp=${setSettingUp} add=${() => setSettingUp('')} close=${stopTalking} />`}
    <footer class="status">${!live && html`<span class="c-trouble offline"><${Icon} name="wifi-off" size=${13} />Not connected, trying again</span>`}
      ${overview.machines.map((m) => html`<a key=${m.id} href="/settings" title=${m.on ? 'On' : 'Off'}><${Icon} name=${MACHINE[m.kind] || 'server'} size=${13} />${m.name}<span class="dot ${m.on ? 'on' : 'off'}"></span></a>`)}<span class="grow"></span>
      ${working > 0 && html`<span class="c-alive">${working} at work<i class="meander" style="width:36px"></i></span>`}${plan && html`<span class=${plan.percent >= 90 ? 'c-trouble' : plan.percent >= 75 ? 'c-bronze' : ''} title=${`${plan.title}${plan.resets ? `, starts again ${plan.resets}` : ''}`}><${Icon} name="gauge" size=${13} />Plan ${plan.percent}% used</span>`}</footer>
    ${settingUp !== null && rules && html`<${LeadSetUp} key=${settingUp} project=${project} id=${settingUp} machines=${overview.machines} sessions=${mine.filter((s) => s.lead_of === overview.me.id)} refresh=${again} talk=${talk} gone=${(id) => talking === id && stopTalking()} close=${() => setSettingUp(null)} />`}
    ${finding && html`<${Palette} project=${inProject ? project : null} projects=${overview.projects} screens=${inProject ? brought : []} close=${() => setFinding(false)} />`}
    ${tip && html`<div class="tip" style=${`top:${tip.box.top + tip.box.height / 2 - 13}px;${look.right ? `right:${innerWidth - tip.box.left + 4}px` : `left:${tip.box.right + 4}px`}`}>${tip.text}</div>`}
    <${Toast} /></div>`;
}

function Root() {
  const [inside, set] = useState(null);
  const [why, setWhy] = useState('');
  onSignedOut((said) => { setWhy(said); set(false); });
  useEffect(() => { call('GET', 'overview').then(() => set(true), (problem) => problem.status !== 401 && set(true)); }, []);
  return inside === null ? null : inside ? html`<${App} />` : html`<${Door} why=${why} enter=${() => set(true)} />`;
}
render(html`<${Root} />`, document.getElementById('app'));
