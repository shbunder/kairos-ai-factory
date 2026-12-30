// All settings in one place: a list at the left, and at the right the rows of what is open there. Those of no project
// are in you.js; of a project this file has Project and what saves them all, and phases.js, agents.js and jobs.js the rest.
import { html, useState, useRef, useEffect, useData, act, toast, mayRule } from './lib.js';
import { newest, changed } from './mine.js';
import { You, People, ClaudeCode } from './you.js';
import { Pages } from './screens.js';
import { Flow } from './phases.js';
import { Agents } from './agents.js';
import { Jobs } from './jobs.js';
import { BranchesWithout, Removed } from './branches.js';
import { Subpages } from './menu.js';
import { Row, Flat, Part, Unsaved, useOne } from './rows.js';
import { TITLES, namesOf } from './unsaved.js';

const PARTS = [['', 'Project'], ['flow', 'Flow'], ['agents', 'Agents'], ['jobs', 'Jobs']];
const makesKeys = ({ me, projects }) => me.owner || projects.some((p) => p.role === 'member');

// The list is the same on every one of these pages. `at`: the address of the one that is open.
function Frame({ overview, at, intro, children, after }) {
  const { me, projects } = overview;
  // Who may make no key sees the page of keys only when there is one from before.
  const old = useData(makesKeys(overview) ? null : 'keys', '', ['keys']).data;
  const item = (to, title) => ({ id: to, title, to, on: to === at });
  const groups = [
    { items: [item('/settings', 'You and your devices'), ...(me.owner ? [item('/settings/people', 'People')] : []), ...(makesKeys(overview) || old?.length ? [item('/settings/claude-code', 'Claude Code')] : [])] },
    ...projects.filter(mayRule).map((p) => ({ title: p.name, items: PARTS.map(([id, title]) => item(`/p/${p.id}/settings${id && `/${id}`}`, title)) })),
  ];
  const title = groups.flatMap((g) => g.items).find((one) => one.on)?.title;
  return html`<${Subpages} label="Settings" groups=${groups}><div class="scroll" key=${at}><div class="page sets"><h2 class="wide-only">${title}</h2>${intro && html`<p class="dim set-text">${intro}</p>`}${children}</div></div>${after}<//>`;
}

export function Settings({ overview, look, setLook, part = '' }) {
  if (part === 'people' && overview.me.owner) return html`<${Frame} overview=${overview} at="/settings/people" intro="A member writes tickets and documents, answers the questions a session marks for members and speaks to sessions, in the projects you add them to, and can make keys for their own Claude Code. A guest reads and comments. Limits, settings and machines stay yours, and only you start work."><${People} projects=${overview.projects} /><//>`;
  if (part === 'claude-code') return html`<${Frame} overview=${overview} at="/settings/claude-code"><${ClaudeCode} overview=${overview} makes=${makesKeys(overview)} /><//>`;
  return html`<${Frame} overview=${overview} at="/settings"><${You} overview=${overview} look=${look} setLook=${setLook} /><//>`;
}

// What is set up for this project on each machine, and what is missing, with what to do about it.
function Setup({ project, machines }) {
  const line = (m) => {
    const found = (m.report.setup || {})[project.id];
    if (!m.on) return [false, 'This machine is off.'];
    if (!found && (m.report.allows || []).includes(project.id)) return [false, 'Allowed, not fetched yet. The runner fetches it on its next round.'];
    if (!found && !project.repo_line) return [false, html`Not worked on here, and no line of <span class="mono">repos</span> can allow it: a runner cannot compare this address with one. Give the repository a plain address, such as <span class="mono">https://github.com/me/thing.git</span>.`];
    if (!found) return [false, html`Not worked on here. To allow it, add <span class="mono">${project.repo_line}</span> to <span class="mono">repos</span> in <span class="mono">~/.config/kairos/runner.toml</span> on this machine and start the runner again.`];
    if (found.fetch) return [true, html`Cannot get the repository: <span class="mono">${found.fetch}</span>`];
    if (found.push) return [true, html`Can read but not push, so work done here would stay here. Give this machine a key for the repository's server, or a <span class="mono">[rewrite]</span> in its runner.toml. Git said: <span class="mono">${found.push}</span>`];
    return [false, 'Ready: fetched, and it can push.'];
  };
  if (!project.repo) return html`<p class="dim set-text">Give the address of the repository; then this page shows which machines can work on it.</p>`;
  return html`<${Part} title="On each machine">${machines.length ? machines.map((m) => { const [bad, text] = line(m); return html`<${Flat} key=${m.id} title=${m.name} says=${html`<span class=${bad ? 'c-trouble' : ''}>${text}</span>`} />`; }) : html`<p class="dim">No machine has joined yet.</p>`}<//>`;
}

const MAY = { auto: 'Claude judges each step, and asks when unsure', acceptEdits: 'Change files; ask for the rest', manual: 'Ask for everything', dontAsk: 'Only what is allowed; never ask', plan: 'Plan only' };

function Project({ project, mine, change, set, overview, one: [open, press], part }) {
  const { about, repo, settings: s } = mine;
  const row = (id, value, field, more) => html`<${Row} title=${TITLES[id]} says=${value || 'Not set'} open=${open === id} press=${press(id)}>${field}${more && html`<p class="dim">${more}</p>`}<//>`;
  const text = (id, value, put, hint = '', cls = 'mono') => html`<input class="field ${cls}" aria-label=${TITLES[id]} placeholder=${hint} value=${value} onInput=${(e) => put(e.target.value)} />`;
  const setting = (id, hint) => text(id, s[id], (value) => set({ ...s, [id]: value }), hint);
  // The addresses of the pages Branches and Pages, which were pages of their own, lead here.
  const shown = (id) => (el) => { if (el && part === id && !el.dataset.seen) { el.dataset.seen = '1'; el.scrollIntoView({ block: 'start' }); } };
  return html`<${Part}>
      ${row('about', about, text('about', about, (value) => change({ about: value }), '', ''))}
      ${row('repo', repo, text('repo', repo, (value) => change({ repo: value }), 'https://github.com/me/thing.git'), 'The address of its repository. A sign-in that stands in it is not kept: each machine has its own.')}
      ${row('branch', s.branch, setting('branch'))}
      <${Branches} s=${s} set=${set} open=${open} press=${press} />
      ${row('setup', s.setup, setting('setup', 'make setup'), 'The command that makes a fresh copy ready to work in.')}
      ${row('check', s.check, setting('check', 'make check'), 'It runs before a ticket is called built.')}
      ${row('land', s.land, html`<textarea class="field" rows="4" aria-label=${TITLES.land} value=${s.land} onInput=${(e) => set({ ...s, land: e.target.value })}></textarea>`)}
      ${row('permission_mode', MAY[s.permission_mode] || s.permission_mode, html`<select class="field" aria-label=${TITLES.permission_mode} value=${s.permission_mode} onChange=${(e) => set({ ...s, permission_mode: e.target.value })}>${Object.entries(MAY).map(([id, word]) => html`<option value=${id}>${word}</option>`)}</select>`)}<//>
    <${Setup} project=${project} machines=${overview.machines} />
    <div ref=${shown('pages')}><${Pages} project=${project} /></div>
    <${BranchesWithout} project=${project} machines=${overview.machines} shown=${part === 'branches'} />
    <${Removed} project=${project} />`;
}

const names = (text) => (text || '').split(/[\s,]+/).filter(Boolean);

// The project's branches, and the one new tickets start from (KAI-320). One name, or none, is a project with one branch.
function Branches({ s, set, open, press }) {
  const [typed, setTyped] = useState((s.branches || []).join(' ') || s.branch || '');
  const listed = names(typed);
  const put = (text) => {
    setTyped(text);
    const next = names(text);
    set({ ...s, branches: next.length > 1 ? next : [], start: next.length > 1 && next.includes(s.start) ? s.start : '' });
  };
  const says = s.branches?.length ? `${s.branches.join(', ')}; new tickets start from ${s.start || s.branch}` : `Only ${s.branch}`;
  return html`<${Row} title=${TITLES.branches} says=${says} open=${open === 'branches'} press=${press('branches')}>
    <input class="field mono" aria-label=${TITLES.branches} placeholder="next main" value=${typed} onInput=${(e) => put(e.target.value)} />
    ${listed.length > 1 && html`<label class="lab"><span>${TITLES.start}</span><select class="field" aria-label=${TITLES.start} value=${s.start || s.branch} onChange=${(e) => set({ ...s, start: e.target.value })}>${listed.map((name) => html`<option value=${name}>${name}</option>`)}</select></label>`}
    ${listed.length > 1 && !listed.includes(s.branch) && html`<p class="c-trouble">List the main branch, ${s.branch}, among them.</p>`}
    <p class="dim">With spaces between them, such as next and main. What sessions are told, such as the memory and .claude, is always read from the main branch, ${s.branch}: a rule counts once it is there. A finished ticket's branch is removed once all of it is on ${s.branch}.</p><//>`;
}

// The ceilings stay as they were typed until Save, also empty or halfway a number. The hub says what they must be.
const number = (typed) => (typed === '' ? '' : Number(typed));
const asSent = (s) => ({ ...s, builder_starts_per_ticket: number(s.builder_starts_per_ticket), sessions_per_day: number(s.sessions_per_day), reserve: number(s.reserve) || 0, schedule_lines: number(s.schedule_lines) || 0, schedule_dollars: number(s.schedule_dollars) || 0 });

// Its four pages share one draft and one Save, so going from one to the other loses nothing and asks nothing.
export function ProjectSettings({ project, overview, refresh, part = '' }) {
  // `from`: as the hub has it. `mine`: the same with what was changed on this page and not saved yet.
  const theirs = { about: project.about, repo: project.repo, settings: project.settings };
  const [{ from, mine }, keep] = useState({ from: theirs, mine: theirs });
  // What is not a setting of the project and is saved by itself: jobs, and what agents are told. By id, each
  // { name, value, cannot, save }; `save` gives what makes a value typed meanwhile fit what was saved.
  const [loose, setLoose] = useState({});
  const [busy, setBusy] = useState(false);
  const change = (fields) => keep((old) => ({ ...old, mine: { ...old.mine, ...fields } }));
  const set = (settings) => change({ settings });
  const hold = (id, entry) => setLoose((old) => { const { [id]: _, ...rest } = old; return entry ? { ...rest, [id]: entry } : rest; });
  // What was changed elsewhere shows here too, and is never sent back as it was before.
  useEffect(() => keep((old) => ({ from: theirs, mine: newest(old.from, old.mine, theirs) })), [JSON.stringify(theirs)]);
  const now = { ...mine, settings: asSent(mine.settings) };
  const at = PARTS.some(([id]) => id === part) ? part : '';
  const one = useOne();
  const was = useRef(at); // the row that is open closes when another page opens, and not because the first one drew
  useEffect(() => { if (was.current !== at) { was.current = at; one[2](''); } }, [at]);

  const saveProject = async () => {
    const settings = changed(from.settings, now.settings);
    const body = { ...changed({ about: from.about, repo: from.repo }, { about: mine.about, repo: mine.repo }), ...(Object.keys(settings).length ? { settings } : {}) };
    if (!Object.keys(body).length) return true;
    const kept = await act('PATCH', `projects/${project.id}`, body);
    if (!kept) return false;
    const saved = { about: kept.about, repo: kept.repo, settings: kept.settings };
    keep((old) => ({ from: saved, mine: newest(mine, old.mine, saved) })); // what was typed while it was saved stays
    if (kept.repo !== mine.repo) toast.say('Saved, without the sign-in that stood in an address. End it at the repository\'s server.', 'trouble');
    else toast.say('Saved');
    return true;
  };
  const save = async () => {
    setBusy(true);
    let ok = await saveProject();
    for (const [id, entry] of ok ? Object.entries(loose) : []) {
      try {
        const after = await entry.save(entry.value);
        setLoose((old) => { const { [id]: is, ...rest } = old; return !is || is === entry ? rest : { ...rest, [id]: { ...is, value: after(is.value) } }; });
        toast.say('Saved');
      } catch (problem) { toast.say(`${entry.name}: ${problem.message}`, 'trouble'); ok = false; break; }
    }
    refresh(); setBusy(false);
    return ok;
  };
  const names = [...namesOf(from, now), ...Object.values(loose).map((entry) => entry.name)];
  const base = `/p/${project.id}/settings`;
  const unsaved = html`<${Unsaved} names=${names} cannot=${Object.values(loose).map((entry) => entry.cannot).find(Boolean)} busy=${busy} save=${save} back=${() => { keep(({ from: is }) => ({ from: is, mine: is })); setLoose({}); }} within=${(to) => new RegExp(`^${base}([/?]|$)`).test(to)} />`;
  const shared = { project, s: mine.settings, set, one, loose, keep: hold };
  return html`<${Frame} overview=${overview} at=${at ? `${base}/${at}` : base} after=${unsaved}>
    ${at === '' && html`<${Project} project=${project} mine=${mine} change=${change} set=${set} overview=${overview} one=${one} part=${part} />`}
    ${at === 'flow' && html`<${Flow} ...${shared} />`}
    ${at === 'agents' && html`<p class="dim set-text">Open one to change its model, how many may work at once, or what it is told. A change counts for the next session that starts.</p><${Agents} ...${shared} machines=${overview.machines} />`}
    ${at === 'jobs' && html`<${Jobs} ...${shared} />`}<//>`;
}
