// What was decided in a project, why, and by whom. The owner overturns here what was decided without them.
import { html, useState, useEffect, Icon, whoIcon, useData, call, act, ago, moment, toast, Dialog, Problem, mayRule } from './lib.js';

const PAGE = 200; // as many as the hub gives at once
const SHOW = (owner) => [['all', 'All', () => true], ['alone', owner ? 'Decided without you' : 'Decided without the owner', (d) => !d.sent && d.by.kind !== 'person'], ['sent', owner ? 'Sent to you' : 'Sent to the owner', (d) => d.sent]];
const makerIcon = (who) => (who.kind === 'rule' ? 'shield' : whoIcon(who));

function Overturn({ d, close, again }) {
  const [instead, set] = useState('');
  const [busy, setBusy] = useState(false);
  const save = async () => { setBusy(true); const done = await act('POST', `decisions/${d.id}/overturn`, { instead }); setBusy(false); if (done) { toast.say('Overturned. The orchestrator hears it.'); again(); close(); } };
  return html`<${Dialog} title="Overturn this decision" close=${close} onSubmit=${save}>
    <p>${d.what}</p><p class="dim">Decided by ${d.by.name}. ${d.by.kind === 'rule' ? 'The rule itself stays as it is: you change its number in the project settings.' : 'What was built on it stays until somebody changes it: the orchestrator hears this and sees to it.'}</p>
    <label class="lab"><span>What must hold instead</span><textarea class="field" rows="3" value=${instead} onInput=${(e) => set(e.target.value)}></textarea></label>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${busy || !instead.trim()}>Overturn</button></div><//>`;
}

function Decision({ d, project, overturn }) {
  const owner = mayRule(project);
  const free = owner && d.state === 'decided' && d.decided_by.kind !== 'person';
  return html`<article class="decision">
    <div class="row"><h3 class="grow">${d.what}</h3>${free && html`<button class="btn quiet" onClick=${() => overturn(d)}>Overturn</button>`}</div>
    <p class="dim">${d.why}</p>
    ${d.options.length > 0 && html`<p class="faint">Other options: ${d.options.join('; ')}</p>`}
    ${d.answer && html`<p><b>${owner ? 'Your answer' : 'The owner answered'}:</b> ${d.answer}</p>`}
    ${d.state === 'overturned' && html`<p><b>${owner ? 'You' : 'The owner'} overturned this ${ago(d.overturned)}. Instead:</b> ${d.instead}</p>`}
    <div class="row meta">${d.decided_by ? html`<span class="row"><${Icon} name=${makerIcon(d.decided_by)} size=${14} />Decided by <b>${d.decided_by.name}</b></span>` : html`<span class="chip bronze">Waits for ${owner ? 'your answer' : 'the owner'}</span>`}
      ${(!d.decided_by || d.decided_by.name !== d.by.name) && html`<span>${d.state === 'overturned' ? 'First decided' : 'Brought'} by ${d.by.name}</span>`}
      ${d.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${d.ticket}`}>${d.ticket}</a>`}${d.kind && html`<span>${d.kind}</span>`}<span title=${moment(d.at)}>${ago(d.at)}</span></div>
    ${d.sent && html`<p class="faint">Why it came to ${owner ? 'you' : 'the owner'}. ${d.sent}</p>`}</article>`;
}

export function Decisions({ project }) {
  const owner = mayRule(project);
  const lists = SHOW(owner);
  const path = `projects/${project.id}/decisions`;
  const { data, error, again } = useData(path, project.id, ['decisions', 'asks']);
  const [older, setOlder] = useState([]);
  const [more, setMore] = useState(true);
  const [show, setShow] = useState('all');
  const [open, setOpen] = useState(null);
  // What is older was fetched once: fetch it again when something changed.
  useEffect(() => { setOlder([]); setMore(true); }, [data]);
  if (!data) return html`<${Problem} error=${error} />`;
  const rows = [...data, ...older];
  const next = async () => { try { const found = await call('GET', `${path}?before=${rows.at(-1).at}`); setOlder([...older, ...found]); setMore(found.length === PAGE); } catch (problem) { toast.say(problem.message, 'trouble'); } };
  const shown = rows.filter(lists.find(([id]) => id === show)[2]);
  return html`<div class="head"><h1>Decisions</h1><span class="grow"></span>${owner && html`<a class="btn quiet" href=${`/p/${project.id}/settings/flow`}><${Icon} name="sliders-horizontal" size=${14} />Change which are yours</a>`}</div><div class="scroll"><div class="page" style="max-width:820px">
    <p class="dim">In the last seven days: ${project.week.sent} sent to ${owner ? 'you' : 'the owner'}, ${project.week.alone} decided without ${owner ? 'you' : 'the owner'}.</p>
    ${rows.length > 0 && html`<div class="row" role="group" aria-label="Which decisions" style="margin:14px 0 4px;flex-wrap:wrap">${lists.map(([id, title]) => html`<button class="btn ${show === id ? '' : 'quiet'}" aria-pressed=${String(show === id)} onClick=${() => setShow(id)}>${title}</button>`)}</div>`}
    ${shown.map((d) => html`<${Decision} key=${d.id} d=${d} project=${project} overturn=${setOpen} />`)}
    ${!shown.length && html`<div class="empty"><h2>${rows.length ? 'None of these' : 'No decisions yet'}</h2><p>${rows.length ? 'Choose another list above.' : 'When an agent faces a choice, it writes down here what it decided and why. What is the owner\'s to decide goes to the owner as a question first.'}</p></div>`}
    ${data.length === PAGE && more && html`<button class="btn" style="margin-top:14px" onClick=${next}>Show older ones</button>`}
  </div></div>${open && html`<${Overturn} d=${open} close=${() => setOpen(null)} again=${again} />`}`;
}
