// The flow of a project (KAI-317): the phases a ticket goes through, with each step and every round of it, and the names
// of the steps, for the board. Its setup in the settings is phases.js.
import { html, useState, Icon, ago, Dialog, Markdown } from './lib.js';
import { spent } from './time.js';

// What a round or a step came to, in words, with its colour and icon: green is alive, red is trouble, bronze waits.
export const OUTCOME = { success: ['Success', 'check', 'c-alive'], failed: ['Failed', 'x', 'c-trouble'], 'could not run': ['Could not run', 'triangle-alert', 'c-trouble'] };
const SAID = { success: ['Yes', ...OUTCOME.success.slice(1)], failed: ['No', ...OUTCOME.failed.slice(1)] }; // a round of a person
const cameTo = (r) => (r.role === 'person' && SAID[r.outcome]) || OUTCOME[r.outcome] || [r.outcome, 'circle-dot', 'faint'];
const STEP = { done: ['Done', 'check', 'c-alive'], now: ['Now', 'circle-dot', 'c-alive'], next: ['Next', 'circle', 'faint'], failed: ['Failed', 'triangle-alert', 'c-trouble'] };
const WHERE = { now: 'Now', passed: 'Passed', later: 'Later' };
const KIND = { agent: ['bot', 'An agent'], command: ['terminal', 'A command'], person: ['user', 'A person'], wait: ['clock', 'A wait'] };

// The sentence of the ticket, the phases with their steps; the rounds of each step, one button each.
export function TicketFlow({ flow }) {
  const [report, setReport] = useState(null);
  if (!flow?.phases?.length) return null;
  return html`<section class="flow" aria-label="Phases of this ticket">
    <p class="flow-now">${flow.sentence}</p>
    <div class="phases">${flow.phases.map((phase) => html`<section class="phase ${phase.at}" key=${phase.state} aria-label=${phase.title}>
      <header><h3>${phase.title}</h3><span class="faint">${WHERE[phase.at]}</span></header>
      ${phase.steps.map((step) => html`<div class="step" key=${step.index}>
        <div class="row" style="min-width:0"><${Icon} name=${KIND[step.kind][0]} size=${13} cls="faint" /><span class=${step.kind === 'command' ? 'mono cut grow' : 'cut grow'} title=${step.label}>${step.label}</span>
          <span class="row ${STEP[step.status][2]}" style="gap:4px;"><${Icon} name=${STEP[step.status][1]} size=${12} />${STEP[step.status][0]}</span></div>
        ${step.with?.length > 0 && html`<span class="dim round-none">Together with ${step.with.join(', ')}</span>`}
        ${step.rounds.length === 0 && html`<span class="faint round-none">${step.kind === 'person' ? 'Not answered yet' : 'Not run yet'}</span>`}
        ${step.rounds.map((r, n) => html`<button class="round" key=${n} onClick=${() => setReport({ r, n: n + 1, step, phase })} aria-label=${`Round ${n + 1} of ${step.label}: ${cameTo(r)[0]}. Open the report`}>
          <span class="faint">Round ${n + 1}</span><span class="row ${cameTo(r)[2]}" style="gap:4px"><${Icon} name=${cameTo(r)[1]} size=${12} />${cameTo(r)[0]}</span>
          <span class="faint">${spent(Math.round(r.seconds))}, ${ago(r.at)}${r.with?.length ? `, with ${r.with.join(', ')}` : ''}</span></button>`)}
      </div>`)}
    </section>`)}</div>
    ${report && html`<${Report} ...${report} close=${() => setReport(null)} />`}
  </section>`;
}

// One round in full: its sentence, its report or output, and where and when it came.
function Report({ r, n, step, phase, close }) {
  const [word, , colour] = cameTo(r);
  return html`<${Dialog} title=${`${phase.title}: ${step.label}, round ${n}`} close=${close} onSubmit=${close}>
    <p class="row" style="gap:6px"><strong class=${colour}>${word}</strong><span class="faint">${spent(Math.round(r.seconds))} long, ${ago(r.at)}${r.machine ? `, on ${r.machine}` : ''}${r.with?.length ? `, together with ${r.with.join(', ')}` : ''}</span></p>
    <p style="overflow-wrap:anywhere">${r.summary}</p>
    ${r.commit && html`<p class="faint mono">Commit ${r.commit.slice(0, 7)}</p>`}
    ${r.report && (r.role === 'command' ? html`<pre class="mono report" style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:50vh;overflow:auto">${r.report}</pre>` : html`<${Markdown} text=${r.report} />`)}
    <div class="row"><span class="grow"></span><button class="btn main-act">Close</button></div><//>`;
}

// The steps of a state's phase, each with its kind and its name: its agent, or the first line of its command. None
// without a phase.
export function stepsOf({ settings, team }, state) {
  const spec = settings.phases?.[state];
  if (!spec) return [];
  const agent = (settings.agents || []).find((one) => one.id === settings.workers?.[state])?.name || 'An agent';
  return steps(spec).map(({ kind, command, who, on }) => ({ kind, name: kind === 'agent' ? agent : kind === 'person' ? nameOf(team, who) : kind === 'wait' ? `Until it is on ${on}` : command.split('\n')[0] }));
}
export const OWNER = '@owner'; // as the hub names the owner (crew.OWNER)
export const nameOf = (team, who) => (team || []).find((one) => one.id === who)?.name || (who === OWNER ? 'The owner' : 'Somebody who left');
export const steps = (spec) => spec.steps || [{ kind: 'command', ...spec, back: undefined }];
