// Connect a computer: one window for a computer, with what it is for and its keys. Settings and the first page open
// it, so it lives here and not in either.
import { html, useState, Icon, Switch, call, Copy, Dialog } from './lib.js';

const KAIROS = 'git+https://github.com/shbunder/kairos-ai-factory';

const SLUG = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

// One computer: for work, for its person's own Claude sessions, or both. Each key is made once and shown once,
// in the order the command asks for them: the machine's first, then the one for Claude Code. `forWork`: whether the
// choice that Kairos may start work there begins as on.
export function NewKey({ owner, close, forWork = true }) {
  const [name, set] = useState('');
  const [work, setWork] = useState(forWork);
  const [own, setOwn] = useState(true);
  const [made, setMade] = useState(null); // { address, work, own, machine, agent }; a key that is not wanted stays ''
  const [trouble, setTrouble] = useState('');
  const [busy, setBusy] = useState(false);
  const id = SLUG(name);
  const job = owner && work; // a member's only choice is their own sessions: a machine is the owner's to let in
  const plugin = !owner || own;
  const one = async (kind) => {
    try { return await call('POST', 'keys', { kind, name: id }); } catch (problem) { setTrouble(problem.message); return null; }
  };
  const start = async () => {
    if (busy) return;
    setBusy(true); setTrouble('');
    try {
      let mine = made || { address: location.origin, work: job, own: plugin, machine: '', agent: '' };
      if (mine.work && !mine.machine) {
        const got = await one('machine');
        if (!got) return;
        mine = { ...mine, address: got.address || location.origin, machine: got.key };
      }
      if (mine.own && !mine.agent) {
        const got = await one('agent');
        if (!got) { if (mine.machine) setMade(mine); return; } // the machine's key stays, and is not made again
        mine = { ...mine, address: got.address || mine.address, agent: got.key };
      }
      setMade(mine);
    } finally { setBusy(false); }
  };
  const complete = made && (!made.work || made.machine) && (!made.own || made.agent);
  const both = made?.work && made?.own;
  return html`<${Dialog} title="Connect a computer" close=${close} onSubmit=${start}>
    ${!made ? html`<label class="lab"><span>Its name. Short letters, such as home-server; it is the name of its keys.</span><input class="field" placeholder="home-server" value=${name} onInput=${(e) => set(e.target.value)} /></label>
      ${owner ? html`<p class="dim">What it is for. Both can be on.</p>
      <div class="row"><span class="grow">Kairos may start work here<br /><small>The runner: this computer takes tickets and works on them, under its own Claude sign-in. Its key only takes work.</small></span><${Switch} label="Kairos may start work here" on=${work} set=${setWork} /></div>
      <div class="row"><span class="grow">My own Claude sessions here can use Kairos<br /><small>The Kairos plugin in Claude Code: each session you open here can read and change tickets and documents, as you. It has a key of its own.</small></span><${Switch} label="My own Claude sessions here can use Kairos" on=${own} set=${setOwn} /></div>`
      : html`<p class="dim">My own Claude sessions here can use Kairos: the Kairos plugin in Claude Code, with a key of its own, in the projects you are a member of.</p>`}
      ${trouble && html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>${trouble}</span></p>`}
      <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!id || !(job || plugin) || busy}>${job && plugin ? 'Make the keys' : 'Make the key'}</button></div>`
    : html`<${Made} made=${made} owner=${owner} complete=${complete} both=${both} trouble=${trouble} busy=${busy} close=${close} />`}<//>`;
}

// The keys of a computer, each shown once in the order the command asks for them, then the steps for what was chosen.
function Made({ made, owner, complete, both, trouble, busy, close }) {
  return html`<p class="dim">The keys are shown only now. Paste each one when the command asks for it, and never type one in a command.</p>
    ${made.machine && html`<p class="dim">${made.agent ? 'The machine\'s key. The command asks for it first:' : 'The machine\'s key:'}</p><${Copy} text=${made.machine} />`}
    ${made.agent && html`<p class="dim">${made.machine ? 'The key for Claude Code. The command asks for it second:' : 'The key for Claude Code:'}</p><${Copy} text=${made.agent} />`}
    ${!complete && trouble && html`<p class="c-trouble row" style="align-items:flex-start"><${Icon} name="triangle-alert" size=${14} /><span>The key for Claude Code could not be made: ${trouble}. The key above is kept, and is not made again: make only the one for Claude Code.</span></p>`}
    ${complete && html`<ol class="steps">${made.work && html`<li>Install Kairos.<${Copy} text=${`uv tool install ${KAIROS}`} /></li><li>Join, and say which repositories may be worked on there.<${Copy} text=${`kairos join ${made.address} --repo 'github.com/YOUR-NAME/*'${both ? ' --connect' : ''}`} />${both ? 'It asks for the machine\'s key, then for the key for Claude Code.' : 'It asks for the key.'}</li><li>Start working.<${Copy} text="kairos runner" /></li>`}
      ${made.own && !made.work && html`<li>On a computer that joined:<${Copy} text="kairos connect" />On any other, with uv:<${Copy} text=${`uvx --from ${KAIROS} kairos connect ${made.address}`} />It asks for the key, and adds the Kairos plugin.</li>`}
      ${made.own && html`<li>${owner ? 'In a project\'s folder, start Claude and ask: “Onboard this project to Kairos”.' : 'In the folder of one of your projects, start Claude and ask what is ready to work on.'}</li>`}</ol>`}
    <div class="row"><span class="grow"></span>${complete ? html`<button type="button" class="btn main-act" onClick=${close}>Done</button>` : html`<button type="button" class="btn quiet" onClick=${close}>Close</button><button class="btn main-act" disabled=${busy}>Make the key for Claude Code</button>`}</div>`;
}

