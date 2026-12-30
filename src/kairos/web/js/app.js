// The frame: the bar, the conversation, and which page shows.
import { html, render, useState, useEffect, useLayoutEffect, useRef, Icon, useData, useAddress, call, go, listen, onSignedOut, remembered, toast, Problem, mayRule } from './lib.js';
import { Home } from './home.js';
import { Talos } from './talos.js';
import { Board } from './board.js';
import { Sessions } from './sessions.js';
import { Docs } from './docs.js';
import { History } from './history.js';
import { moved } from './moved.js';
import { Screen } from './screens.js';
import { Chat } from './chat.js';
import { orchestratorNow, withChat } from './orchestrator.js';
import { Settings, ProjectSettings } from './settings.js';
import { isNewer } from './version.js';
import { useNew, noticeHere } from './told.js';
import { pushOn, held } from './push.js';
import { Bar } from './bar.js';
import { Field } from './field.js';
import { faceOf } from './face.js';
import { Cards, useDeck, focusOn } from './asks.js';
import { useOpen } from './opened.js';

// The look of the device, for who chose no other.
const DARK = matchMedia('(prefers-color-scheme: dark)');

function Door({ enter, why }) {
  const [key, set] = useState('');
  const [said, setSaid] = useState('');
  return html`<div class="door"><form onSubmit=${async (e) => { e.preventDefault(); try { await call('POST', 'sign-in', { key }); enter(); } catch (problem) { setSaid(problem.message); } }}>
    <${Talos} face="still" /><h1>ΚΑΙΡΟΣ</h1><p class="dim">The right moment to build. The owner signs in with a key: it is in the file owner.key, in the folder where the factory keeps its data.</p>
    ${why && why !== 'Sign in first.' && html`<p class="c-trouble" role="alert">${why}</p>`}
    <input class="field" type="password" autocomplete="current-password" aria-label="Your key" placeholder="kairos_owner_…" value=${key} onInput=${(e) => set(e.target.value)} />${said && html`<p class="c-trouble" role="alert">${said}</p>`}<button class="btn main-act" disabled=${!key}>Sign in</button></form></div>`;
}

function Toast() {
  const [it, set] = useState(null);
  toast.show = set;
  useEffect(() => { if (!it) return; const timer = setTimeout(() => set(null), it.kind ? 7000 : 2500); return () => clearTimeout(timer); }, [it]);
  return it && html`<div class="toast" role=${it.kind ? 'alert' : 'status'}><${Icon} name=${it.kind ? 'triangle-alert' : 'check'} cls=${it.kind ? 'c-trouble' : 'c-alive'} />${it.text}</div>`;
}

// `asked`: the question the address names, as a notice on a phone does (push.py). It is opened and brought into view.
function Asks({ project, asks, news, answered, asked, owner }) {
  const [open, set, called] = useOpen(`asks ${project}`);
  const box = useRef(null);
  useEffect(() => { if (called) focusOn(box.current, 'article.ask'); }, [called]);
  const hold = useDeck(asks, answered, open);
  const known = [...asks, ...news, ...answered];
  useEffect(() => { if (!asked) return; if (known.some((a) => a.id === asked)) set(true); else toast.say('That question no longer waits for you.'); }, [asked]);
  if (!known.length && !hold.shown) return null;
  const line = asks.length > 1 ? `${asks.length} things wait for you: ${asks[0].question}` : asks[0]?.question || news[0]?.question || 'Your answer is in';
  return html`<div class="panel wants" ref=${box}><button class="askbar" aria-expanded=${String(open)} onClick=${() => set(!open)}><${Icon} name="hand" size=${15} width=${1.9} /><span class="cut grow">${line}</span><${Icon} name=${open ? 'chevron-down' : 'chevron-right'} size=${15} /></button>
    ${open && html`<div class="asks"><${Cards} hold=${hold} news=${news} answered=${answered} owner=${owner} asked=${asked} /></div>`}</div>`;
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
  const [look, setLook] = remembered('look', { theme: 'device', right: false, notify: false });
  const [chat, setChat] = remembered('chat', innerWidth > 1180);
  const [last, setLast] = remembered('project', null);
  const [width, setWidth] = remembered('chat-width', 380);
  const [finding, setFinding] = useState(false);
  // Going to another page closes it, Back too. This, and where the address goes on to by itself, is done as the page is
  // drawn: an effect comes a frame later, and would close a field that somebody opened in between.
  useLayoutEffect(() => setFinding(false), [here]);
  const { data: overview, error, again } = useData('overview', '', ['projects', 'people', 'tickets', 'asks', 'machines', 'sessions', 'decisions', 'standstill']);
  const id = at[0] === 'p' ? at[1] : at.length ? last : null;
  const project = overview?.projects.find((p) => p.id === id);
  const inProject = at[0] === 'p';
  const rules = inProject && project && mayRule(project);
  const stopTalking = () => { setChat(false); go(withChat(here, false), false, true); };
  const toggle = () => { if (talking) stopTalking(); else if (rules) go(withChat(here, true)); };
  const brought = (useData(project ? `projects/${project.id}/screens` : null, project?.id, ['screens', 'tickets']).data || []).filter((one) => !one.standard);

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
  const instead = overview && moved(here, rules); // an address of a page that is part of another one now
  useLayoutEffect(() => { if (instead) go(instead, true, true); }, [instead]);
  const [dark, setDark] = useState(DARK.matches);
  useEffect(() => { const turned = () => setDark(DARK.matches); DARK.addEventListener('change', turned); return () => DARK.removeEventListener('change', turned); }, []);
  document.documentElement.dataset.theme = look.theme !== 'device' ? look.theme : dark ? 'dark' : 'light'; // before what is drawn below, which reads it
  useEffect(() => { if (at[0] === 'p' && at[1] !== last) setLast(at[1]); }, [at[1]]);
  useEffect(() => { const key = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'k') { e.preventDefault(); setFinding((on) => !on); } if ((e.metaKey || e.ctrlKey) && e.key === 'j') { e.preventDefault(); toggle(); } }; addEventListener('keydown', key); return () => removeEventListener('keydown', key); }, [here, rules]);
  // The address says that the chat is open. A wide page opens it again, in each project you come to.
  useLayoutEffect(() => { if (rules && chat && !talking && innerWidth > 1180) go(withChat(here, true), true); }, [rules && project.id]);
  useEffect(() => { if (rules && talking) setChat(true); }, [rules, talking]);
  const yours = (overview?.asks || []).filter((a) => a.yours);
  const waiting = yours.filter((a) => !a.news); // news that is only to be seen is no question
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
  const news = project ? yours.filter((a) => a.news && a.project === project.id) : [];
  const open = project ? overview.asks.filter((a) => a.project === project.id) : [];
  const part = at.slice(3);
  const shared = { project, overview, part, sessions: mine, asks };
  const links = at[2] === 'screens' && part[0] === 'links'; // they stand at the end of the list of Documents
  const docs = project && html`<${Docs} key=${`docs ${id}`} ...${shared} part=${links ? [] : part} links=${links} />`;
  const page = !inProject ? (at[0] === 'settings' ? html`<${Settings} overview=${overview} look=${look} setLook=${setLook} part=${at[1]} />` : html`<${Home} overview=${overview} />`)
    : instead ? null : !project ? html`<${Problem} error=${new Error(`There is no project ${id}.`)} />`
    : { board: html`<${Board} key=${id} ...${shared} />`, sessions: html`<${Sessions} ...${shared} asks=${open} />`, docs, history: html`<${History} key=${`${id}/${part[0]}`} project=${project} part=${part[0]} />`, settings: mayRule(project) ? html`<${ProjectSettings} key=${id} project=${project} overview=${overview} refresh=${again} part=${part[0]} />` : html`<${Problem} error=${new Error('Only the owner changes the settings of a project.')} />`, screens: links ? docs : html`<${Screen} key=${part[0]} project=${project} id=${part[0]} />` }[at[2] || 'board'] || html`<${Problem} error=${new Error('There is no such page.')} />`;
  const key = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl ';
  const wanted = rules && orchestratorNow({ sessions: mine, asks, on: true }).state === 'waiting';

  const { face, line } = faceOf({ live, home: !at.length, asks: waiting, projects: overview.projects, machines: overview.machines });
  const field = html`<${Field} face=${face} line=${line} open=${finding} set=${setFinding} project=${inProject ? project : null} at=${at} overview=${overview} asks=${waiting} screens=${inProject ? brought : []} talking=${!!talking} talk=${toggle} />`;
  const talk = rules && html`<button type="button" class="word ${talking ? 'on' : ''}" aria-pressed=${String(!!talking)} title=${`${talking ? 'Close' : 'Open'} the talk with the orchestrator (${key}J)`} onClick=${toggle}>Talk${!talking && wanted && html`<span class="dot waiting"></span>`}</button>`;

  return html`<div class="frame ${look.right ? 'right' : ''}">
    <${Bar} project=${inProject ? project : null} projects=${overview.projects} at=${at} screens=${brought} asks=${waiting} field=${field} chat=${talk} />
    <main class="main">${newer && html`<${Newer} />`}${inProject && project && html`<${Asks} key=${id} project=${id} asked=${asked} asks=${asks} news=${news} owner=${rules} answered=${(overview.on_its_way || []).filter((a) => a.project === project.id)} />`}<div class="panel grow">${page}</div></main>
    ${talking && rules && html`<${Sash} width=${width} set=${setWidth} right=${look.right} /><${Chat} key=${project.id} project=${project} overview=${overview} sessions=${mine} asks=${[...asks, ...news]} width=${width} close=${stopTalking} />`}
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
