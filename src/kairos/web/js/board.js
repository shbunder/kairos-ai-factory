// The board: what comes next, what is on its way, and what is done (design/the-page, "Board"). What holds a ticket
// that waits, and where one in progress is on its way, the hub says (floor/way.py); the page draws it. Drag a ticket
// to change its state or its place, or move it with Alt and the arrows.
import { html, useState, useRef, useEffect, Icon, useData, act, go, moment, remembered, Problem, mayChange, mayRule, useTyped } from './lib.js';
import { Stone, Stones, Wave, Way, StepNames, Days, stepsOfWay } from './marks.js';
import { Ticket, TYPE } from './ticket.js';
import { Does } from './acts.js';
import { useOpen } from './opened.js';

const MORE = 25; // rows of a long list that show before "more"

// The groups of Next, by the kind of what holds their tickets (floor/way.py HELD), in this order: its title, its
// stones, and how many titles stand under it before "more". What stands still is red, and says its reasons.
const GROUPS = [
  ['start', () => 'Can start now', 'can', 5],
  ['you', (owner) => (owner ? 'Wait for your answer' : 'Wait for the owner’s answer'), 'yes', 3],
  ['machine', () => 'Wait for a machine', 'held', 1],
  ['plan', () => 'Wait for room on the Claude plan', 'held', 1],
  ['full', () => 'Wait for a free place', 'held', 1],
  ['person', () => 'Given to a person', 'held', 1],
  ['ticket', () => 'Wait for another ticket', 'held', 0],
  ['still', () => 'Stand still until the owner or the orchestrator starts them', 'bad', 3],
];
const KNOWN = new Set(GROUPS.map(([kind]) => kind));

const many = (n, one, more = `${one}s`) => `${n} ${n === 1 ? one : more}`;
// How long a ticket is where it is, as short as the board has room for.
export function since(at) {
  const m = Math.max(0, Math.round((Date.now() / 1000 - at) / 60));
  return m < 1 ? 'now' : m < 60 ? `${m} min` : m < 2880 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} d`;
}

// The parts of the board, and the state a ticket dropped in each goes to.
function partsOf(states) {
  const backlog = states.filter((s) => s.column === 'backlog');
  const next = backlog.at(-1);
  return {
    ideas: backlog.slice(0, -1).map((s) => s.id),
    next: next ? [next.id] : [],
    way: states.filter((s) => s.column === 'active').map((s) => s.id),
    done: states.filter((s) => s.column === 'closed').map((s) => s.id),
  };
}

// The words of the filter that is on, or ''.
const filterWords = ({ words, type, area, milestone }) => [words && `“${words}”`, type && TYPE[type][1], area, milestone].filter(Boolean).join(', ');

export function Board({ project, part, sessions, asks, overview }) {
  const base = `/p/${project.id}/board`;
  const { data: tickets, error, again } = useData(`projects/${project.id}/tickets`, project.id, ['tickets', 'projects', 'machines']);
  const { data: wall } = useData(`projects/${project.id}/finished?days=7`, project.id, ['tickets']);
  const [filter, setFilter] = remembered(`filter.${project.id}`, { words: '', type: '', area: '', milestone: '' });
  const [adding, setAdding] = useOpen(`ticket ${project.id}`);
  const [dragging, setDragging] = useState({ key: null, over: null, before: null });
  const writes = mayChange(project);
  const moving = useRef(null); // the ticket moved with the keys: it keeps the focus once the board is read again

  useEffect(() => {
    const key = (e) => { if (e.key === 'c' && writes && !e.metaKey && !e.ctrlKey && !e.altKey && !e.target.closest('input, textarea, select, [role=dialog], .new-ticket')) { e.preventDefault(); setAdding(true); } };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, []);
  useEffect(() => {
    if (moving.current) [...document.querySelectorAll('.tiers [data-key]')].find((row) => row.dataset.key === moving.current)?.focus();
  }, [tickets]);

  if (error && !tickets) return html`<${Problem} error=${error} />`;
  if (!tickets) return null;
  const open = part[0];
  const { states } = project.settings;
  const parts = partsOf(states);
  const on = filterWords(filter);
  const find = filter.words.toLowerCase();
  const seen = tickets.filter((t) => (!find || `${t.key} ${t.title} ${t.area} ${t.milestone}`.toLowerCase().includes(find)) && (!filter.type || t.type === filter.type) && (!filter.area || t.area === filter.area) && (!filter.milestone || t.milestone === filter.milestone));
  const moveTo = async (key, state, before) => { const one = tickets.find((t) => t.key === key); if (await act('POST', `projects/${project.id}/tickets/${key}/move`, { ...(state !== one?.state && { state }), before })) again(); };
  const drag = {
    ...dragging, able: writes,
    begin: (key) => setDragging({ key, over: null, before: null }),
    end: () => setDragging({ key: null, over: null, before: null }),
    move: (over, before) => (over !== dragging.over || before !== dragging.before) && setDragging({ ...dragging, over, before }),
    drop: (state) => { const { key, before } = dragging; setDragging({ key: null, over: null, before: null }); if (writes && key && state) moveTo(key, state, before); },
  };
  // Alt and an arrow: up and down change its place among those it stands with, left and right its state.
  const keys = (list) => (e) => {
    if (!writes || !e.altKey || !e.key.startsWith('Arrow')) return;
    const at = list.findIndex((t) => t.key === e.currentTarget.dataset.key);
    if (at < 0) return;
    e.preventDefault();
    const one = list[at];
    moving.current = one.key;
    const n = states.findIndex((s) => s.id === one.state);
    if (e.key === 'ArrowUp' && at > 0) moveTo(one.key, one.state, list[at - 1].key);
    if (e.key === 'ArrowDown' && at < list.length - 1) moveTo(one.key, one.state, list[at + 2]?.key ?? null);
    if (e.key === 'ArrowLeft' && n > 0) moveTo(one.key, states[n - 1].id, null);
    if (e.key === 'ArrowRight' && n < states.length - 1) moveTo(one.key, states[n + 1].id, null);
  };
  const shared = { base, drag, keys };

  if (adding && !open) return html`<${NewTicket} project=${project} me=${overview.me?.id} close=${() => setAdding(false)} />`;
  return html`${!open && html`<div class="scroll board-scroll"><div class="tiers ${tickets.length ? '' : 'none-yet'}">
      <h1 class="only-sr">Board</h1>
      <div class="board-tools">
        ${tickets.length > 0 && html`<${Filter} filter=${filter} set=${setFilter} on=${on} tickets=${tickets} />`}
        <${Does} id="ticket" on=${{ project, at: { project } }} class="btn line add-one" title="New ticket (C)" />
      </div>
      ${project.reserve_gap && html`<p class="c-bronze reserve-gap">${project.reserve_gap}</p>`}
      ${tickets.length === 0 ? html`<div class="empty"><h2>No tickets yet</h2><p>${mayRule(project) ? 'Add the first one, or tell the orchestrator what you want and let it write them.' : writes ? 'Add the first one.' : 'The owner and the members add them.'}</p></div>`
        : html`<${OnItsWay} project=${project} tickets=${seen} every=${tickets} states=${parts.way} ...${shared} />
          <${Next} project=${project} tickets=${seen} every=${tickets} parts=${parts} ...${shared} />
          <${Done} tickets=${seen} wall=${wall} states=${parts.done} ...${shared} />
          <${Legend} project=${project} writes=${writes} />`}
    </div></div>`}
    ${open && html`<${Ticket} key=${open} project=${project} id=${open} close=${() => go(base)} sessions=${sessions} tickets=${tickets} asks=${asks} machines=${overview.machines} me=${overview.me?.id} />`}`;
}

// How many open tickets wait for each one.
const waitersOf = (every) => {
  const out = {};
  for (const t of every) for (const key of t.waits_for || []) out[key] = (out[key] || 0) + 1;
  return out;
};

// One ticket as a row. It is a link to the ticket, and can be dragged or moved with the keys.
function Row({ t, base, drag, keys, list, cls = '', children }) {
  return html`<a class="li ${cls} ${drag.key === t.key ? 'drag' : ''} ${drag.before === t.key ? 'above' : ''}" href=${`${base}/${t.key}`} data-key=${t.key}
    draggable=${drag.able ? 'true' : 'false'} onKeyDown=${keys(list)}
    onDragStart=${(e) => { e.dataTransfer.setData('text/plain', t.key); e.dataTransfer.effectAllowed = 'move'; drag.begin(t.key); }} onDragEnd=${drag.end}>${children}</a>`;
}

// A part of the board that a ticket can be dropped in: it goes to `state`, before the row it is dropped on.
function Drop({ drag, state, cls, label, children, of = (row) => state }) {
  return html`<section class="tier ${cls} ${drag.over === cls ? 'over' : ''}" aria-label=${label}
    onDragOver=${(e) => { if (!drag.key) return; e.preventDefault(); const row = e.target.closest('[data-key]'); drag.move(cls, row && row.dataset.key !== drag.key ? row.dataset.key : null); }}
    onDragLeave=${(e) => { if (!e.currentTarget.contains(e.relatedTarget)) drag.move(null, null); }}
    onDrop=${(e) => { e.preventDefault(); const row = e.target.closest('[data-key]'); drag.drop(of(row)); }}>${children}</section>`;
}

const Heading = ({ title, n, children }) => html`<h2 class="tier-head"><span>${title}<span class="count">${n}</span></span><span class="grow"></span>${children}</h2>`;

// On its way: a row for each ticket in progress, the nearest to the end on top, with its way through the steps.
function OnItsWay({ project, tickets, every, states, base, drag, keys }) {
  const owner = mayRule(project);
  const steps = stepsOfWay(project, owner);
  const first = (state) => Math.max(0, steps.findIndex((s) => s.state === state));
  const waiters = waitersOf(every);
  const rows = tickets.filter((t) => states.includes(t.state))
    .map((t) => ({ t, way: t.way || { at: first(t.state) + (t.step || 0), mark: 'waits', back: [], since: t.updated } }))
    .sort((a, b) => b.way.at - a.way.at || a.way.since - b.way.since);
  const list = rows.map((r) => r.t);
  const byKey = Object.fromEntries(every.map((t) => [t.key, t]));
  return html`<${Drop} drag=${drag} cls="on-its-way" label="On its way" state=${states[0]} of=${(row) => byKey[row?.dataset.key]?.state || states[0]}>
    <${Heading} title="On its way" n=${rows.length} />
    ${rows.length === 0 ? html`<p class="dim quiet-line">Nothing is on its way.</p>` : html`<div class="ways" style=${`--steps:${Math.max(steps.length, 1)}`}>
      <div class="grid-lines" aria-hidden="true"><span></span><span class="lines">${Array.from({ length: steps.length + 1 }, (_, i) => html`<i key=${i} style=${`left:${(i * 100) / steps.length}%`}></i>`)}</span><span></span></div>
      <div class="way-row step-head" aria-hidden="true"><span></span><${StepNames} steps=${steps} /><span></span></div>
      <div class="way-row step-head phone" aria-hidden="true"><${StepNames} steps=${steps} short /><span></span></div>
      ${rows.map(({ t, way }) => html`<${Row} key=${t.key} t=${t} base=${base} drag=${drag} keys=${keys} list=${list} cls="way-row">
        <span class="way-what"><span class="title">${t.title}</span><span class="key dim">${t.key}${waiters[t.key] > 0 && html`<span title=${`${many(waiters[t.key], 'ticket waits', 'tickets wait')} for this one`}><${Stones} n=${waiters[t.key]} kind="held" line words=${`${many(waiters[t.key], 'ticket waits', 'tickets wait')} for it`} /></span>`}</span></span>
        <${Way} steps=${steps} way=${way} reason=${t.why?.text || ''} />
        <span class="long ${way.mark === 'you' ? 'c-bronze' : way.mark === 'still' ? 'c-trouble' : 'dim'}" title=${`There since ${moment(way.since)}`}>${since(way.since)}</span>
      <//>`)}</div>`}
  <//>`;
}

// Next: what waits to start, grouped by what holds it. Each reason stands once, with its stones. Ideas are one word.
function Next({ project, tickets, every, parts, base, drag, keys }) {
  const [ideas, setIdeas] = useState(false);
  const owner = mayRule(project);
  const next = tickets.filter((t) => parts.next.includes(t.state));
  const idea = tickets.filter((t) => parts.ideas.includes(t.state));
  const kindOf = (t) => (KNOWN.has(t.held) ? t.held : t.held === undefined && !t.why ? 'start' : 'still');
  return html`<${Drop} drag=${drag} cls="next" label="Next" state=${parts.next[0]}>
    <${Heading} title="Next" n=${next.length}>${parts.ideas.length > 0 && html`<button type="button" class="ideas-word dim" aria-expanded=${String(ideas)} onClick=${() => setIdeas(!ideas)}>${many(idea.length, 'idea')}</button>`}<//>
    ${next.length === 0 && !ideas && html`<p class="dim quiet-line">Nothing waits to start.</p>`}
    ${GROUPS.map(([kind, title, stone, shown]) => { const mine = next.filter((t) => kindOf(t) === kind); return mine.length > 0 && html`<${Held} key=${kind} kind=${kind} title=${title(owner)} stone=${stone} shown=${shown} tickets=${mine} base=${base} drag=${drag} keys=${keys} />`; })}
    ${ideas && html`<${Drop} drag=${drag} cls="ideas" label="Ideas" state=${parts.ideas.at(-1)}><${Listed} title="Ideas" tickets=${idea} shown=${MORE} base=${base} drag=${drag} keys=${keys} /><//>`}
  <//>`;
}

// One group of Next: its reason once, its stones, and the first titles.
function Held({ kind, title, stone, shown, tickets, base, drag, keys }) {
  const [all, setAll] = useState(false);
  const texts = [...new Set(tickets.map((t) => t.why?.text).filter(Boolean))];
  const still = kind === 'still';
  const list = all ? tickets : tickets.slice(0, shown);
  const left = tickets.length - list.length;
  return html`<section class="held ${still ? 'still' : ''}" data-held=${kind} aria-label=${`${title}: ${tickets.length}`}>
    <h3><span>${title}<span class="count">${tickets.length}</span></span>
      <${Stones} n=${tickets.length} kind=${stone} words=${many(tickets.length, 'ticket')} /></h3>
    ${texts.length === 1 && html`<p class="reason ${still ? 'c-trouble' : 'dim'}">${texts[0]}</p>`}
    ${list.map((t) => html`<${Row} key=${t.key} t=${t} base=${base} drag=${drag} keys=${keys} list=${tickets} cls="next-row"><span class="title cut">${t.title}</span><span class="dim key">${t.key}</span>${still && texts.length > 1 && t.why && html`<span class="reason c-trouble">${t.why.text}</span>`}<//>`)}
    ${left > 0 && html`<button type="button" class="li more dim" onClick=${() => setAll(true)}>${list.length ? `${left} more` : 'Show them'}</button>`}
    ${all && tickets.length > shown && html`<button type="button" class="li more dim" onClick=${() => setAll(false)}>Show less</button>`}
  </section>`;
}

// A plain list of titles, the first `shown` of them, and the rest one press away.
function Listed({ title, tickets, shown, base, drag, keys, cls = '' }) {
  const [all, setAll] = useState(false);
  const list = all ? tickets : tickets.slice(0, shown);
  return html`<section class="listed ${cls}" aria-label=${title}>${title && html`<h3><span>${title}<span class="count">${tickets.length}</span></span></h3>`}
    ${list.map((t) => html`<${Row} key=${t.key} t=${t} base=${base} drag=${drag} keys=${keys} list=${tickets} cls="next-row"><span class="title cut">${t.title}</span><span class="dim key">${t.key}</span><//>`)}
    ${tickets.length > list.length && html`<button type="button" class="li more dim" onClick=${() => setAll(true)}>${list.length ? `${tickets.length - list.length} more` : 'Show them'}</button>`}</section>`;
}

// Done: a wall of stones for the last seven days, as the hub counts them, the titles of the day you choose, and the
// rest behind "Earlier".
function Done({ tickets, wall, states, base, drag, keys }) {
  const [chosen, choose] = useState(null);
  const [earlier, setEarlier] = useState(false);
  const [all, setAll] = useState(false);
  const days = wall?.days || [];
  const day = days.find((d) => d.day === chosen) || days.at(-1);
  const closed = tickets.filter((t) => states.includes(t.state));
  const recent = new Set(days.flatMap((d) => d.tickets.map((one) => one.key)));
  const older = closed.filter((t) => !recent.has(t.key)).sort((a, b) => b.updated - a.updated);
  const byKey = Object.fromEntries(closed.map((t) => [t.key, t]));
  const titles = (day?.tickets || []).filter((one) => byKey[one.key]).map((one) => byKey[one.key]);
  const list = all ? titles : titles.slice(0, 5);
  const week = days.reduce((n, d) => n + d.n, 0);
  return html`<${Drop} drag=${drag} cls="done" label="Done" state=${states[0]}>
    <${Heading} title="Done" n=${week}>${days.length > 0 && html`<span class="dim">in ${days.length} days</span>`}<//>
    ${days.length > 0 && html`<${Days} days=${days} today=${wall.today} chosen=${day?.day} choose=${(d) => { choose(d.day); setAll(false); }} />`}
    <div class="titles">
      ${day && titles.length === 0 && html`<p class="dim quiet-line">${day.day === wall.today ? 'Nothing finished yet today.' : 'Nothing finished that day.'}</p>`}
      ${list.map((t) => html`<${Row} key=${t.key} t=${t} base=${base} drag=${drag} keys=${keys} list=${titles} cls="done-row"><span class="title cut" style="display:block">${t.title}</span><//>`)}
      ${titles.length > list.length && html`<button type="button" class="li more dim" onClick=${() => setAll(true)}>${titles.length - list.length} more</button>`}
      ${older.length > 0 && html`<button type="button" class="li more dim" aria-expanded=${String(earlier)} onClick=${() => setEarlier(!earlier)}>Earlier<span class="count">${older.length}</span></button>`}
      ${earlier && html`<${Listed} title="" tickets=${older} shown=${MORE} base=${base} drag=${drag} keys=${keys} cls="earlier" />`}
    </div>
  <//>`;
}

// One quiet line that says what the marks mean. It can be put away.
function Legend({ project, writes }) {
  const [away, setAway] = remembered('legend.board', false);
  if (away) return null;
  return html`<p class="legend dim"><span><${Wave} />at work now</span><span><${Stone} kind="held" />waits, or waits behind it</span><span><${Stone} kind="you" />waits for ${mayRule(project) ? 'you' : 'the owner'}</span><span><i class="back"></i>came back from there</span>${writes && html`<span>Alt and an arrow move the ticket you are on</span>`}<button type="button" class="btn quiet" onClick=${() => setAway(true)}>Put this away</button></p>`;
}

// Filter by words, type, area and milestone, behind one word that says when one is on.
function Filter({ filter, set, on, tickets }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return;
    box.current.querySelector('input')?.focus();
    const shut = (e) => { if (e.type === 'keydown' ? e.key === 'Escape' : !box.current.contains(e.target)) setOpen(false); };
    addEventListener('mousedown', shut);
    addEventListener('keydown', shut);
    return () => { removeEventListener('mousedown', shut); removeEventListener('keydown', shut); };
  }, [open]);
  const named = (field) => [...new Set(tickets.map((t) => t[field]).filter(Boolean))].sort();
  const put = (name) => (e) => set({ ...filter, [name]: e.target.value });
  const pick = (label, name, options) => html`<label class="lab"><span>${label}</span><select class="field" value=${filter[name]} onChange=${put(name)}><option value="">All</option>${options.map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select></label>`;
  return html`<div class="opens filter" ref=${box}>
    <button type="button" class="btn quiet filter-word ${on ? 'on' : ''}" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>${on ? html`<span class="cut">Filter: ${on}</span>` : 'Filter'}</button>
    ${on && html`<button type="button" class="tool clear" title="Show all" aria-label="Show all: take the filter off" onClick=${() => set({ words: '', type: '', area: '', milestone: '' })}><${Icon} name="x" size=${14} /></button>`}
    ${open && html`<div class="float filter-box" role="dialog" aria-label="Filter the tickets">
      <label class="lab"><span>Words</span><input class="field" aria-label="Filter the tickets" placeholder="In the title or the key" value=${filter.words} onInput=${put('words')} /></label>
      ${pick('Type', 'type', Object.entries(TYPE).map(([id, [, word]]) => [id, word]))}
      ${named('area').length > 0 && pick('Area', 'area', named('area').map((a) => [a, a]))}
      ${named('milestone').length > 0 && pick('Milestone', 'milestone', named('milestone').map((m) => [m, m]))}
    </div>`}</div>`;
}

const EMPTY = { title: '', body: '', done_when: '', type: 'story', area: '', milestone: '', priority: 3 };

// A new ticket takes the place of the board. What was typed stays when it is left, and comes back the next time;
// adding it, or throwing it away, empties it.
function NewTicket({ project, me, close }) {
  const [typed, set] = useTyped(`${me} ${project.id} new ticket`);
  const t = typed || EMPTY;
  const put = (name) => (e) => set({ ...t, [name]: e.target.value });
  const add = async (e) => { e.preventDefault(); const made = await act('POST', `projects/${project.id}/tickets`, t); if (made) { set(null); close(); go(`/p/${project.id}/board/${made.key}`); } };
  useEffect(() => {
    const key = (e) => { if (e.key === 'Escape') close(); };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, []);
  const some = t.title || t.body || t.done_when;
  const first = useRef(null);
  useEffect(() => { first.current.focus(); }, []); // also when it was opened from Kairos's field, which had the keyboard
  return html`<div class="scroll"><form class="new-ticket" onSubmit=${add}>
    <button type="button" class="back-to dim" onClick=${close}>‹ Board</button>
    <h1>New ticket</h1>
    <label class="lab"><span>What can somebody do when it is there?</span><input class="field" ref=${first} value=${t.title} onInput=${put('title')} /></label>
    <label class="lab"><span>What it is</span><textarea class="field" rows="6" value=${t.body} onInput=${put('body')}></textarea></label>
    <label class="lab"><span>Done when</span><textarea class="field" rows="3" placeholder="How will you see that it works?" value=${t.done_when} onInput=${put('done_when')}></textarea></label>
    <div class="row"><button class="btn main-act" disabled=${!t.title.trim()}>Add it</button><button type="button" class="btn quiet" onClick=${close}>Leave it</button><span class="grow"></span>${some && html`<button type="button" class="btn quiet" onClick=${() => { set(null); close(); }}>Throw it away</button>`}</div>
    <p class="dim">Leave it, and what you typed is here the next time. Its type, area, priority and what it needs are changed on the ticket.</p>
  </form></div>`;
}

