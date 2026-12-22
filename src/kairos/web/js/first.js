// The first page of an empty factory: three steps, in order. Each one opens when the one before it is done, and is
// ticked by what the hub sees (a machine that joined, a project, a ticket), never by a press. Only the owner sees them.
import { html, useState, Icon, Copy, go } from './lib.js';
import { NewKey } from './connect.js';
import { AddProject } from './add.js';

// The three steps with whether each is done, from the overview the page has.
export function firstSteps(overview) {
  const { projects, machines } = overview;
  const joined = machines.find((m) => m.seen);
  const tickets = projects.some((p) => p.counts.backlog + p.counts.active + p.counts.closed > 0);
  return [
    { title: 'Connect this computer', done: !!joined, fact: joined && `${joined.name} has joined` },
    { title: 'Add a project', done: projects.length > 0, fact: projects.map((p) => p.name).join(', ') },
    { title: 'Start a first ticket', done: tickets, fact: 'A ticket is on its board' },
  ];
}

// `steps` from firstSteps. The step after the last done one is open; the rest wait and show only their title.
export function FirstSteps({ steps, project }) {
  const [dialog, setDialog] = useState(null); // 'connect' or 'by-hand'
  const open = steps.findIndex((s) => !s.done);
  return html`<div><ol class="first">${steps.map((s, i) => {
    const state = s.done ? 'done' : i === open ? 'open' : 'later';
    return html`<li class="step ${state}" key=${s.title}>
      <div class="row" style="gap:12px"><span class="tick" aria-hidden="true">${s.done ? html`<${Icon} name="check" size=${14} width=${2} />` : i + 1}</span>
        <div class="grow"><h3>${s.title}</h3>${s.done && html`<div class="dim cut" style="font-size:12px">${s.fact}</div>`}</div>
        ${s.done && html`<span class="c-alive" style="font-size:12px">Done</span>`}</div>
      ${state === 'open' && html`<div class="body">${BODY[i]({ project, press: setDialog })}</div>`}
    </li>`;
  })}</ol>
  ${dialog === 'connect' && html`<${NewKey} owner=${true} close=${() => setDialog(null)} />`}
  ${dialog === 'by-hand' && html`<${AddProject} start="hand" close=${() => setDialog(null)} />`}</div>`;
}

// What each open step shows. Each has one filled button at most, and only the open step has one.
const BODY = [
  ({ press }) => html`<p class="dim">Choose what this computer is for. Both choices are on: it can take tickets, and your own Claude sessions here can use Kairos.</p>
    <div><button class="btn main-act" onClick=${() => press('connect')}><${Icon} name="plus" size=${14} />Connect a computer</button></div>`,
  ({ press }) => html`<p class="dim">Open Claude Code in the project's own folder and ask:</p><${Copy} text="Onboard this project to Kairos" />
    <p class="dim">Claude looks at the repository, proposes how the project works, brings over its tickets and documents, and leaves the code as it is. It needs the Kairos plugin on this computer, which Connect a computer adds.</p>
    <div><button class="btn quiet" onClick=${() => press('by-hand')}>Add an empty one by hand</button></div>`,
  ({ project }) => html`<p class="dim">On the board of ${project.name}, press New ticket.</p>
    <div><button class="btn main-act" onClick=${() => go(`/p/${project.id}/board`)}>Open the board</button></div>`,
];
