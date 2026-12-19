// The one place where a lead is set up: to add one, to change it and to take it out. What you do here is saved at once.
import { html, useState, useEffect, Icon, Helmet, Switch, Dialog, act, call, toast } from './lib.js';
import { Face } from './crew.js';
import { COLOURS } from './leads.js';

export const isLead = (one) => one.lead || one.id === 'orchestrator';
export const idOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^[^a-z]+/, '').slice(0, 30).replace(/-+$/, '');

// `id`: which lead; empty is a new one. `refresh` gets the project again, `talk` opens a conversation.
export function LeadSetUp({ project, id, machines, sessions, refresh, talk, gone, close }) {
  const was = project.settings.agents.find((one) => one.id === id);
  const now = project.team.find((one) => one.id === id);
  const used = [...project.team, ...project.missing_leads].map((one) => one.colour);
  const [it, set] = useState({ ...(was || { name: '', about: '', machine: '', at_once: 0, lead: true }), colour: now?.colour || COLOURS.find((one) => !used.includes(one)) || COLOURS[0] });
  const [role, setRole] = useState({ text: '', was: '', version: 0 });
  const [busy, setBusy] = useState(false);
  const put = (name) => (e) => set({ ...it, [name]: e.target.value });
  const to = id || idOf(it.name);
  const taken = !id && project.team.some((one) => one.id === to);
  useEffect(() => { if (id) call('GET', `projects/${project.id}/roles/${id}`).then((got) => setRole({ ...got, was: got.text }), (problem) => toast.say(problem.message, 'trouble')); }, []);
  const agents = (list) => act('PATCH', `projects/${project.id}`, { settings: { agents: list } });
  const during = (work) => async () => { setBusy(true); await work(); setBusy(false); };

  const save = during(async () => {
    const name = it.name.trim();
    if (role.text !== role.was) { // the text first: a lead without one cannot start
      const kept = await act('PUT', `projects/${project.id}/docs/roles/${to}`, { body: role.text, title: `What the ${name} is told`, version: role.version });
      if (!kept) return;
      setRole({ text: role.text, was: role.text, version: kept.version });
    }
    const one = { ...it, id: to, name };
    if (!(await agents(was ? project.settings.agents.map((x) => (x.id === id ? one : x)) : [...project.settings.agents, one]))) return;
    await refresh();
    close();
    if (was) toast.say('Saved'); else talk(to);
  });
  const add = (lead) => during(async () => { if (await act('POST', `projects/${project.id}/leads`, { lead })) { await refresh(); close(); talk(lead); } });
  const remove = during(async () => {
    if (!confirm(`Take ${was.name} out of ${project.name}? What you said to each other is kept, and is there again when you add it back.`)) return;
    const here = sessions.find((s) => s.role === id && !['ended', 'failed'].includes(s.state));
    if (!(await agents(project.settings.agents.filter((x) => x.id !== id)))) return;
    if (here) await act('POST', `sessions/${here.id}/stop`);
    gone(id);
    await refresh();
    close();
  });

  return html`<${Dialog} title=${was ? `Set up ${was.name}` : 'Add a lead'} close=${close} onSubmit=${save}>
    <p class="dim">A lead is an agent you talk to. It reads the code, the tickets and the documents, and advises. It changes no code and takes no ticket.</p>
    ${!was && project.missing_leads.length > 0 && html`<div>${project.missing_leads.map((one) => html`<div class="row" key=${one.id} style="padding:5px 0"><${Face} who=${one} size=${16} /><b>${one.name}</b><span class="dim cut grow">${one.about}</span><button type="button" class="btn" aria-label=${`Add ${one.name}`} disabled=${busy} onClick=${add(one.id)}>Add</button></div>`)}</div>`}
    ${!was && project.missing_leads.length > 0 && html`<p class="dim">Or make one of your own:</p>`}
    <div class="pair"><label class="lab"><span>Name</span><input class="field" maxlength="40" placeholder=${was ? '' : 'Writer'} value=${it.name} onInput=${put('name')} /></label>
      <label class="lab"><span>You go there for</span><input class="field" maxlength="80" placeholder=${now?.about || 'The words on our pages'} value=${it.about || ''} onInput=${put('about')} /></label></div>
    <div class="lab"><span class="dim" style="font-size:12px" id="colour">Colour, here and in the Claude app</span><div class="swatches" role="radiogroup" aria-labelledby="colour">${COLOURS.map((one) => html`<label key=${one} class="tint-${one}" title=${one}><input type="radio" name="colour" aria-label=${one} checked=${it.colour === one} onChange=${() => set({ ...it, colour: one })} /><${Helmet} size=${22} /></label>`)}</div></div>
    <div class="row"><span class="grow"><b>In the Claude app too</b><br /><span class="dim">${it.shown ?? true ? `${it.name.trim() ? `It is called ${project.name} - ${it.name.trim()} there. ` : ''}It is one conversation: you can go on in either.` : 'You speak to it only here.'}</span></span><${Switch} label="In the Claude app too" on=${it.shown ?? true} set=${(shown) => set({ ...it, shown })} /></div>
    ${taken && html`<p class="c-trouble" role="alert">There already is an agent called ${to}. Choose another name.</p>`}
    <label class="lab"><span>What it is told${was && !role.version && role.text ? ': the text Kairos brings. Changed here, it becomes this project\'s own' : ''}</span><textarea class="field code" rows=${was ? 10 : 6} placeholder="You are the writer of this project. You help with the words on its pages…" value=${role.text} onInput=${(e) => setRole({ ...role, text: e.target.value })}></textarea></label>
    <details class="more-set"><summary>Where it runs</summary><div class="pair">
      <label class="lab"><span>Machine</span><select class="field" value=${it.machine || ''} onChange=${put('machine')}><option value="">As the project</option>${machines.map((m) => html`<option value=${m.id}>${m.name}</option>`)}</select></label>
      <label class="lab"><span>Works with</span><select class="field" value=${it.runs || ''} onChange=${put('runs')}><option value="">As the project</option>${[...new Set([...machines.flatMap((m) => m.report.agents || []), it.runs].filter(Boolean))].map((x) => html`<option value=${x}>${x}</option>`)}</select></label>
      <label class="lab"><span>Model, such as sonnet or opus</span><input class="field mono" placeholder="What the machine uses" value=${it.model || ''} onInput=${put('model')} /></label></div></details>
    <div class="row">${was && id !== 'orchestrator' && html`<button type="button" class="btn quiet stop" disabled=${busy} onClick=${remove}>Take it out</button>`}<span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${busy || !to || taken || !it.name.trim() || !role.text.trim()}>${was ? 'Save' : html`<${Icon} name="plus" size=${14} />Add it`}</button></div><//>`;
}
