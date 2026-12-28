// The frame: the bar with pages, the conversation, the palette, and which page shows.
import { hue } from './pillar.js';
import { html, render, useState, useEffect, useMemo, useRef, Icon, Helmet, MACHINE, useData, useAddress, call, go, listen, onSignedOut, remembered, toast, Ask, Problem, mayRule, atWork } from './lib.js';
import { Home, planOf } from './home.js';
import { Talos } from './talos.js';
import { Board, Happened } from './board.js';
import { Sessions } from './sessions.js';
import { Branches } from './branches.js';
import { Docs } from './docs.js';
import { Decisions } from './decisions.js';
import { Screen, KIND_ICON } from './screens.js';
import { Chat } from './chat.js';
import { orchestratorNow, withChat } from './orchestrator.js';
import { Settings, ProjectSettings } from './settings.js';
import { isNewer } from './version.js';
import { useNew, noticeHere } from './told.js';
import { pushOn, held } from './push.js';
import { Bar, PAGES } from './bar.js';
import { Yesterday } from './yesterday.js';
import { stays } from './stays.js';


function Door({ enter, why }) {
  const [key, set] = useState('');
  const [said, setSaid] = useState('');
  return html`<div class="door"><form onSubmit=${async (e) => { e.preventDefault(); try { await call('POST', 'sign-in', { key }); enter(); } catch (problem) { setSaid(problem.message); } }}>
    <${Talos} mood="calm" /><h1>ΚΑΙΡΟΣ</h1><p class="dim">The right moment to build. The owner signs in with a key: it is in the file owner.key, in the folder where the factory keeps its data.</p>
    ${why && why !== 'Sign in first.' && html`<p class="c-trouble" role="alert">${why}</p>`}
    <input class="field" type="password" autocomplete="current-password" aria-label="Your key" placeholder="kairos_owner_…" value=${key} onInput=${(e) => set(e.target.value)} />${said && html`<p class="c-trouble" role="alert">${said}</p>`}<button class="btn main-act" disabled=${!key}>Sign in</button></form></div>`;
}

function Picker({ projects, project, asks }) {
  const [open, set] = useState(false);
  useEffect(() => { if (!open) return; const shut = (e) => (e.type === 'keydown' ? e.key === 'Escape' : !e.target.closest('.picker')) && set(false); addEventListener('mousedown', shut); addEventListener('keydown', shut); return () => { removeEventListener('mousedown', shut); removeEventListener('keydown', shut); }; }, [open]);
  return html`<div class="picker" style="position:relative"><button class="pick" aria-haspopup="menu" aria-expanded=${String(open)} onClick=${() => set(!open)}>${project && html`<i class=${`hue ${hue(project)}`}></i>`}<span class="cut">${project?.name || 'All projects'}</span><${Icon} name="chevron-down" size=${14} cls="faint" /></button>
    ${open && html`<div class="menu" role="menu" style="top:32px;left:0"><button role="menuitem" onClick=${() => { set(false); go('/'); }}><${Icon} name="boxes" cls="dim" />All projects</button>${projects.map((p) => html`<button role="menuitem" onClick=${() => { set(false); go(`/p/${p.id}/board`); }}><i class=${`hue ${hue(p)}`}></i><span class="grow cut">${p.name}</span>${p.id === project?.id && html`<${Icon} name="check" cls="c-bronze" />`}${p.asks > 0 && html`<span class="chip bronze">${p.asks}</span>`}</button>`)}</div>`}</div>`;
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
  return html`<div class="head"><h1>What happened</h1></div><div class="scroll"><div class="page" style="max-width:820px">${mayRule(project) && html`<${Yesterday} project=${project} />`}${data ? html`<${Happened} list=${data} keys base=${`/p/${project.id}`} />` : html`<${Problem} error=${error} />`}</div></div>`;
}

// `asked`: the question the address names, as a notice on a phone does (push.py). It is opened and brought into view.
function Asks({ asks, answered, asked }) {
  const [open, set] = useState(false);
  const shown = useRef([]); // a card answered here keeps its place until the project is left (see stays.js)
  const cards = stays(shown.current, asks, answered);
  shown.current = cards;
  const list = useRef(null);
  useEffect(() => { if (!asked) return; if (cards.some((a) => a.id === asked)) set(true); else toast.say('That question no longer waits for you.'); }, [asked]);
  useEffect(() => { const card = open && asked && [...list.current.children].find((one) => one.dataset.ask === asked); if (card) { card.scrollIntoView({ block: 'start' }); card.focus({ preventScroll: true }); } }, [open, asked]);
  if (!cards.length) return null;
  const line = asks.length === 0 ? 'Your answer is in' : asks.length === 1 ? asks[0].question : `${asks.length} things wait for you: ${asks[0].question}`;
  return html`<div class="panel wants"><button class="askbar" aria-expanded=${String(open)} onClick=${() => set(!open)}><${Icon} name="hand" size=${15} width=${1.9} /><span class="cut grow">${line}</span><${Icon} name=${open ? 'chevron-down' : 'chevron-right'} size=${15} /></button>
    ${open && html`<div class="asks" ref=${list} style="flex:none;max-height:56vh;overflow:auto;padding:12px 16px">${cards.map((a) => html`<${Ask} key=${a.id} ask=${a} />`)}</div>`}</div>`;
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
  const { at, here, talking, asked } = useAddress();
  const [live, setLive] = useState(true);
  const [newer, setNewer] = useState(false);
  const [look, setLook] = remembered('look', { theme: 'dark', right: false, notify: false });
  const [chat, setChat] = remembered('chat', innerWidth > 1180);
  const [last, setLast] = remembered('project', null);
  const [width, setWidth] = remembered('chat-width', 380);
  const [finding, setFinding] = useState(false);
  const [tip, setTip] = useState(null);
  const { data: overview, error, again } = useData('overview', '', ['projects', 'people', 'tickets', 'asks', 'machines', 'sessions', 'decisions', 'standstill']);
  const id = at[0] === 'p' ? at[1] : at.length ? last : null;
  const project = overview?.projects.find((p) => p.id === id);
  const inProject = at[0] === 'p';
  const rules = inProject && project && mayRule(project);
  const stopTalking = () => { setChat(false); go(withChat(here, false), false, true); };
  const toggle = () => { if (talking) stopTalking(); else if (rules) go(withChat(here, true)); };
  const brought = (useData(project ? `projects/${project.id}/screens` : null, project?.id, ['screens']).data || []).filter((one) => !one.standard);

  // The saved switch is only what the hub holds: a device that never turned on under this build, or that the hub
  // dropped, is switched off here, so the page gives its own notice instead. Asked at each look at the page. Only a
  // clear answer of the hub switches it off: a hub that cannot be asked (no network yet, as on a phone resuming the
  // page) leaves the saved switch as it is, since the hub may still send to this device. A member, who has no
  // switch, is switched off the same way.
  const lookNow = useRef(look);
  lookNow.current = look;
  useEffect(() => {
    const ask = () => { if (lookNow.current.notify) held().then((on) => { if (!on) setLook({ ...lookNow.current, notify: false }); }, () => {}); };
    ask();
    addEventListener('visibilitychange', ask);
    return () => removeEventListener('visibilitychange', ask);
  }, []);
  useEffect(() => listen(setLive, (version) => setNewer(isNewer(version))), []);
  document.documentElement.dataset.theme = look.theme; // before what is drawn below, which reads it
  useEffect(() => { if (at[0] === 'p' && at[1] !== last) setLast(at[1]); }, [at[1]]);
  useEffect(() => { const key = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'k') { e.preventDefault(); setFinding((on) => !on); } if ((e.metaKey || e.ctrlKey) && e.key === 'j') { e.preventDefault(); toggle(); } }; addEventListener('keydown', key); return () => removeEventListener('keydown', key); }, [here, rules]);
  // The address says that the chat is open. A wide page opens it again, in each project you come to.
  useEffect(() => { if (rules && chat && !talking && innerWidth > 1180) go(withChat(here, true), true); }, [rules && project.id]);
  useEffect(() => { if (rules && talking) setChat(true); }, [rules, talking]);
  const waiting = (overview?.asks || []).filter((a) => a.yours);
  useEffect(() => { document.title = `${waiting.length ? `(${waiting.length}) ` : ''}${project?.name ? `${project.name} · ` : ''}Kairos`; }, [waiting.length, project?.name]);
  useNew(overview ? waiting : null, (a) => {
    const permission = typeof Notification === 'undefined' ? 'none' : Notification.permission;
    if (!noticeHere({ pushing: pushOn(look), hidden: document.hidden, permission })) return;
    const n = new Notification(a.question, { body: a.advice.slice(0, 160), tag: a.id, icon: new URL('../mark.svg', import.meta.url).href });
    n.onclick = () => { focus(); go(`/p/${a.project}/board?ask=${a.id}`); };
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
    : { board: html`<${Board} key=${id} ...${shared} />`, sessions: html`<${Sessions} ...${shared} asks=${open} />`, branches: html`<${Branches} ...${shared} />`, docs: html`<${Docs} key=${id} ...${shared} />`, decisions: html`<${Decisions} key=${id} project=${project} />`, activity: html`<${Activity} project=${project} />`, settings: mayRule(project) ? html`<${ProjectSettings} key=${id} project=${project} overview=${overview} refresh=${again} part=${part[0]} />` : html`<${Problem} error=${new Error('Only the owner changes the settings of a project.')} />`, screens: html`<${Screen} key=${part[0]} project=${project} id=${part[0]} />` }[at[2] || 'board'] || html`<${Problem} error=${new Error('There is no such page.')} />`;
  const plan = planOf(overview.machines);
  const working = sessions.filter((s) => atWork(s, overview.machines)).length;
  const key = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl ';
  const wanted = rules && orchestratorNow({ sessions: mine, asks, on: true }).state === 'waiting';

  return html`<div class="frame ${look.right ? 'right' : ''}">
    <header class="top"><div class="who"><a class="mark ${waiting.length ? 'wants' : off ? 'trouble' : ''}" href="/" aria-label="Kairos, all projects"><${Helmet} size=${25} /></a><${Picker} projects=${overview.projects} project=${inProject ? project : null} asks=${waiting} /></div>
      <button class="find wide-only" onClick=${() => setFinding(true)}><${Icon} name="search" size=${14} /><span class="grow cut">Search tickets, documents and pages</span><kbd>${key}K</kbd></button>
      <div class="row" style="gap:2px"><button class="tool phone-only" aria-label="Search" onClick=${() => setFinding(true)}><${Icon} name="search" size=${18} /></button>${rules && html`<button class="tool" style="position:relative" aria-pressed=${String(!!talking)} title=${`${talking ? 'Close' : 'Open'} the chat with the orchestrator (${key}J)`} aria-label="Chat with the orchestrator" onClick=${toggle}><${Icon} name="panel-right" size=${17} />${!talking && wanted && html`<span class="dot waiting" style="position:absolute;top:4px;right:3px"></span>`}</button>`}</div></header>
    <${Bar} project=${project} at=${at} screens=${brought} asks=${waiting} sessions=${mine} machines=${overview.machines} tip=${(text, el) => setTip(text && matchMedia('(min-width: 761px)').matches ? { text, box: el.getBoundingClientRect() } : null)} />
    <main class="main">${newer && html`<${Newer} />`}${inProject && project && html`<${Asks} key=${id} asked=${asked} asks=${asks} answered=${(overview.on_its_way || []).filter((a) => a.project === project.id)} />`}<div class="panel grow">${page}</div></main>
    ${talking && rules && html`<${Sash} width=${width} set=${setWidth} right=${look.right} /><${Chat} key=${project.id} project=${project} overview=${overview} sessions=${mine} asks=${asks} width=${width} close=${stopTalking} />`}
    <footer class="status">${!live && html`<span class="c-trouble offline"><${Icon} name="wifi-off" size=${13} />Not connected, trying again</span>`}
      ${overview.machines.map((m) => html`<a key=${m.id} href="/settings" title=${m.on ? 'On' : 'Off'}><${Icon} name=${MACHINE[m.kind] || 'server'} size=${13} />${m.name}<span class="dot ${m.on ? 'on' : 'off'}"></span></a>`)}<span class="grow"></span>
      ${working > 0 && html`<span class="c-alive">${working} at work<i class="meander" style="width:36px"></i></span>`}${plan && html`<span class=${plan.percent >= 90 ? 'c-trouble' : plan.percent >= 75 ? 'c-bronze' : ''} title=${`${plan.title}${plan.resets ? `, starts again ${plan.resets}` : ''}`}><${Icon} name="gauge" size=${13} />Plan ${plan.percent}% used</span>`}</footer>
    ${finding && html`<${Palette} project=${inProject ? project : null} projects=${overview.projects} screens=${inProject ? brought : []} close=${() => setFinding(false)} />`}
    ${tip && html`<div class="tip" style=${`top:${tip.box.top + tip.box.height / 2 - 13}px;${look.right ? `right:${innerWidth - tip.box.left + 4}px` : `left:${tip.box.right + 4}px`}`}>${tip.text}</div>`}
    <${Toast} /></div>`;
}

function Root() {
  // The page is opened inside. Its first request, for the overview, is the one that says whether it may: a 401
  // sends it to the door, so the page asks once when it opens.
  const [inside, set] = useState(true);
  const [why, setWhy] = useState('');
  onSignedOut((said) => { setWhy(said); set(false); });
  return inside ? html`<${App} />` : html`<${Door} why=${why} enter=${() => set(true)} />`;
}
render(html`<${Root} />`, document.getElementById('app'));
