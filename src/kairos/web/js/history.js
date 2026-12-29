// History: what happened in a project and what was decided, day by day. The hub writes the sentence of each day and
// picks its first rows (history.py). A row opens in its place, and the owner overturns there what was decided
// without them.
import { html, useState, useData, act, ago, moment, toast, Dialog, Markdown, Problem, mayRule } from './lib.js';
import { Subpages } from './menu.js';
import { Days } from './marks.js';

// The choices: the end of the address, what the hub calls it, its name, and what it says with nothing in it.
const CHOICES = [
  ['', 'all', 'Everything', 'Nothing happened yet', 'What is finished, what is decided and what goes wrong stands here, day by day.'],
  ['decisions', 'decisions', 'Decisions', 'No decisions yet', 'When an agent faces a choice, it writes down here what it decided and why. What is the owner’s to decide goes to the owner as a question first.'],
  ['finished', 'finished', 'Finished', 'Nothing is finished yet', 'A ticket stands here on the day it is done.'],
  ['wrong', 'wrong', 'Went wrong', 'Nothing went wrong', 'A session, a check or a job that fails stands here, with what happens next.'],
];
const TOPICS = ['activity', 'decisions'];

// The hub's day, not this device's. The year only when it is another one.
const dated = (iso, today) => new Date(`${iso}T00:00`).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: iso.slice(0, 4) === today.slice(0, 4) ? undefined : 'numeric' }).replace(',', '');
function named(day, today) {
  const before = new Date(`${today}T12:00`);
  before.setDate(before.getDate() - 1);
  const yesterday = [before.getFullYear(), before.getMonth() + 1, before.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
  const name = (iso) => (iso === today ? 'Today' : iso === yesterday ? 'Yesterday' : dated(iso, today));
  return day.since === day.day ? name(day.day) : `${dated(day.since, today)} to ${dated(day.day, today)}`;
}

function Overturn({ d, close }) {
  const [instead, set] = useState('');
  const [busy, setBusy] = useState(false);
  const save = async () => { setBusy(true); const done = await act('POST', `decisions/${d.id}/overturn`, { instead }); setBusy(false); if (done) { toast.say('Overturned. The orchestrator hears it.'); close(); } };
  return html`<${Dialog} title="Overturn this decision" close=${close} onSubmit=${save}>
    <p>${d.what}</p><p class="dim">Decided by ${d.by.name}. ${d.by.kind === 'rule' ? 'The rule itself stays as it is: you change its number in the project settings.' : 'What was built on it stays until somebody changes it: the orchestrator hears this and sees to it.'}</p>
    <label class="lab"><span>What must hold instead</span><textarea class="field" rows="3" value=${instead} onInput=${(e) => set(e.target.value)}></textarea></label>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${busy || !instead.trim()}>Overturn</button></div><//>`;
}

// What a decision says once it is open. `you`: whether the owner reads it.
function Decided({ d, you }) {
  // An answer can have words behind the option that was picked: `Change something: the title is too small`.
  const others = d.options.filter((one) => one !== d.answer && !d.answer?.startsWith(`${one}: `));
  const chose = you ? 'You' : 'The owner';
  return html`${d.answer && html`<b>${d.answer}</b>`}
    <p class="dim">${d.why}</p>
    ${others.length > 0 && html`<p class="dim">${d.answer ? `${chose} did not choose` : 'What else there was'}: ${others.join('; ')}</p>`}
    ${d.state === 'overturned' && html`<p><b>${chose} overturned this ${ago(d.overturned)}. Instead:</b> ${d.instead}</p>`}
    ${d.ask && html`<p class="dim">Asked by ${d.by.name}</p>`}`;
}

function Row({ row, project, open, press, overturn }) {
  const you = mayRule(project);
  const d = row.decision;
  const free = you && d?.state === 'decided' && d.decided_by.kind !== 'person';
  const [whose, word] = { yours: [you ? 'You' : 'The owner', true], waits: [you ? 'Waits for you' : 'Waits for the owner', true], finished: ['Finished', true], wrong: ['Went wrong', true] }[row.kind] || [row.by, false];
  const wrong = row.kind === 'wrong';
  // Open, the whole text takes the place of its first line, so nothing stands twice.
  const whole = open && !d && row.kind !== 'finished' && row.text !== row.line;
  const key = row.ticket && row.kind !== 'finished' && !d && !open;
  return html`<article class="event ${open ? 'open' : ''}" data-kind=${row.kind}>
    <button class="over" aria-expanded=${String(open)} aria-label=${`${row.time}, ${row.line}`} onClick=${press}></button>
    <time class="dim" title=${moment(row.at)}>${row.time}</time>
    <div class="told">${whole
        ? html`<div class=${wrong ? 'c-trouble' : ''}><${Markdown} text=${row.text} /></div>`
        : html`<span class=${wrong ? 'c-trouble' : ''}>${key && html`<span class="mono">${row.ticket}</span> `}${open && d ? d.what : row.line}${!open && d?.answer && html` <b>${d.answer}</b>`}</span>`}
      ${wrong && html`<span class="dim">${row.next}</span>`}
      ${!open && d?.state === 'overturned' && html`<span class="dim">Overturned since</span>`}
      ${open && d && html`<${Decided} d=${d} you=${you} />`}
      ${open && row.kind === 'finished' && html`<div class="dim"><${Markdown} text=${row.text} /></div>`}
      ${open && (row.ticket || free) && html`<div class="does">${free && html`<button class="btn" onClick=${() => overturn(d)}>Overturn</button>`}${row.ticket && html`<a class="btn" href=${`/p/${project.id}/board/${row.ticket}`}>Open ${row.ticket}</a>`}</div>`}</div>
    <span class="whose dim ${word ? 'word' : ''} ${wrong ? 'wide-only' : ''}">${whose}</span></article>`;
}

function Day({ day, today, project, show, overturn }) {
  const [whole, setWhole] = useState(false);
  const [open, setOpen] = useState([]);
  const { data, error } = useData(whole ? `projects/${project.id}/history/${day.day}?show=${show}` : null, project.id, TOPICS);
  const { rows, n } = data || day;
  const press = (id) => setOpen(open.includes(id) ? open.filter((one) => one !== id) : [...open, id]);
  const left = n - rows.length;
  return html`<section class="past" data-day=${day.day} data-since=${day.since}><h2>${named(day, today)}: ${day.said}</h2>
    ${rows.map((row) => html`<${Row} key=${row.id} row=${row} project=${project} open=${open.includes(row.id)} press=${() => press(row.id)} overturn=${overturn} />`)}
    ${error && html`<p class="c-trouble" style="padding:8px 12px" role="alert">${error.message}</p>`}
    ${left > 0 && html`<button class="further" onClick=${() => setWhole(true)}>${rows.length ? `${left} more` : 'Show the day'}</button>`}
    ${data && whole && html`<button class="further" onClick=${() => setWhole(false)}>Show less</button>`}</section>`;
}

// Some days, and under them, one press away, the days before. Each stretch keeps itself fresh, so what somebody reads
// further down stays where it is when something new happens.
function Stretch({ project, show, before = '', empty, overturn }) {
  const [further, setFurther] = useState(false);
  const { data, error } = useData(`projects/${project.id}/history?show=${show}${before && `&before=${before}`}`, project.id, TOPICS);
  if (!data) return html`<${Problem} error=${error} />`;
  const { days, today, older } = data;
  return html`${days.map((day) => html`<${Day} key=${day.day} day=${day} today=${today} project=${project} show=${show} overturn=${overturn} />`)}
    ${!days.length && !older && !before && html`<div class="empty"><h2>${empty[0]}</h2><p>${empty[1]}</p></div>`}
    ${older && !further && html`<section class="past">${!days.length && html`<h2>None of these since ${dated(older, today)}</h2>`}<button class="further" onClick=${() => setFurther(true)}>Show earlier days</button></section>`}
    ${older && further && html`<${Stretch} project=${project} show=${show} before=${older} overturn=${overturn} />`}`;
}

// The wall of the last fourteen days above them, as the hub counts what was finished. A press goes to that day: where
// it stands on the page already, or else the page shows the days from it on.
const dayAfter = (iso) => { const d = new Date(`${iso}T12:00`); d.setDate(d.getDate() + 1); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-'); };
function Wall({ project, go }) {
  const { data } = useData(`projects/${project.id}/finished?days=14`, project.id, TOPICS);
  if (!data) return null;
  const press = (d) => {
    const there = [...document.querySelectorAll('.history .past[data-day]')].find((one) => one.dataset.since <= d.day && d.day <= one.dataset.day);
    if (there) there.scrollIntoView({ block: 'start' });
    else { go(dayAfter(d.day)); document.querySelector('.history')?.parentElement.scrollTo(0, 0); }
  };
  return html`<div class="wall-of-days"><${Days} days=${data.days} today=${data.today} choose=${press} /></div>`;
}

export function History({ project, part = '' }) {
  const [turning, setTurning] = useState(null);
  const [from, setFrom] = useState(''); // a day pressed on the wall that is not on the page yet: the days before it
  const base = `/p/${project.id}/history`;
  const choice = CHOICES.find(([end]) => end === part);
  if (!choice) return html`<${Problem} error=${new Error('There is no such page.')} />`;
  const [, show, , ...empty] = choice;
  const items = CHOICES.map(([end, , title]) => ({ id: end, title, on: end === part, to: end ? `${base}/${end}` : base }));
  return html`<${Subpages} label="History" groups=${[{ items }]}><div class="scroll"><div class="page history">
    <${Wall} project=${project} go=${setFrom} />
    ${from && html`<button class="further newest" onClick=${() => setFrom('')}>Back to the newest days</button>`}
    <${Stretch} key=${from} project=${project} show=${show} before=${from} empty=${empty} overturn=${setTurning} />
  </div></div><//>${turning && html`<${Overturn} d=${turning} close=${() => setTurning(null)} />`}`;
}
