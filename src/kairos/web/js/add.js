import { html, useState, act, go, Copy, Dialog } from './lib.js';

// Add a project: the words for Claude in its folder, or an empty one made by hand. `start` says which shows first.
export function AddProject({ close, start = 'claude' }) {
  const [by, setBy] = useState(start);
  const [p, set] = useState({ id: '', name: '', about: '', repo: '' });
  const put = (name) => (e) => set({ ...p, [name]: e.target.value, ...(name === 'name' ? { id: e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+|-+$/g, '') } : {}) });
  return html`<${Dialog} title="Add a project" close=${close} onSubmit=${async () => { const made = by === 'hand' && (await act('POST', 'projects', p)); if (made) { close(); go(`/p/${made.id}/board`); } }}>
    ${by === 'claude' ? html`<p class="dim">Open Claude Code in the project's own folder and ask:</p><${Copy} text="Onboard this project to Kairos" /><p class="dim">Claude looks at the repository, proposes how the project works, brings over its tickets and documents, and leaves the code as it is. It needs the Kairos plugin once per machine: see <a class="c-bronze" href="/settings/claude-code" onClick=${close}>Settings</a>.</p>
      <div class="row"><button type="button" class="btn quiet" onClick=${() => setBy('hand')}>Add an empty one by hand</button><span class="grow"></span><button type="button" class="btn" onClick=${close}>Close</button></div>`
    : html`<div class="pair"><label class="lab"><span>Name</span><input class="field" value=${p.name} onInput=${put('name')} /></label><label class="lab"><span>Short id</span><input class="field mono" value=${p.id} onInput=${put('id')} /></label></div>
      <label class="lab"><span>What it is, in one sentence</span><input class="field" value=${p.about} onInput=${put('about')} /></label><label class="lab"><span>Address of its repository</span><input class="field mono" placeholder="https://github.com/me/thing.git" value=${p.repo} onInput=${put('repo')} /></label>
      <div class="row"><button type="button" class="btn quiet" onClick=${() => setBy('claude')}>Let Claude do it</button><span class="grow"></span><button class="btn main-act" disabled=${!p.name || !p.id}>Add project</button></div>`}<//>`;
}
