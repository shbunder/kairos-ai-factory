// The screens of a project: its links, and those it brought, which are panels of the kairos-sdk.
import { Panels } from './panels.js';
import { Order } from './order.js';
import { html, useState, Icon, useData, act, go, day, Dialog, Problem, mayChange, mayRule } from './lib.js';

export const KIND_ICON = { panels: 'layout-dashboard', links: 'link' };

export function Screen({ project, id }) {
  const [adding, setAdding] = useState(false);
  const { data: screen, error } = useData(`projects/${project.id}/screens/${id}`, project.id, ['screens']);
  if (!screen) return html`<${Problem} error=${error} />`;
  const api = `projects/${project.id}/screens/${id}`;
  const keeper = project.team.find((one) => one.id === screen.settings.kept_by);
  const remove = async () => { if (confirm(`Remove the page ${screen.title}? You can bring it back in the project settings.`) && await act('DELETE', api)) go(`/p/${project.id}/board`); };
  const tools = html`${keeper && html`<span class="faint wide-only" title=${screen.settings.changes || ''}>Kept by ${keeper.name}</span>`}
      ${screen.settings.link && html`<a class="btn quiet" href=${safe(screen.settings.link)} target="_blank" rel="noreferrer">${screen.settings.link_title || 'Open'}<${Icon} name="external-link" size=${13} /></a>`}
      ${screen.standard && mayChange(project) && html`<button class="btn" onClick=${() => setAdding(true)}><${Icon} name="plus" size=${14} />Add a link</button>`}
      ${!screen.standard && mayRule(project) && html`<button class="btn quiet stop" onClick=${remove}>Remove</button>`}`;
  if (!screen.standard) return html`<${Panels} screen=${screen} project=${project} tools=${tools} />`;
  return html`<div class="head"><a class="tool phone-only" aria-label="All documents" href=${`/p/${project.id}/docs`}><${Icon} name="chevron-left" size=${18} /></a><h1>${screen.title}</h1><span class="faint cut grow">${screen.settings.about}</span>${tools}</div>
    <div class="scroll"><div class="page">${!screen.entries.length ? html`<div class="empty"><h2>Nothing here yet</h2><p>Claude artifacts, designs, dashboards: what belongs to this project and is kept elsewhere. You add links here, and sessions do with the tool post_to_screen.</p></div>` : html`<${Links} screen=${screen} project=${project} />`}</div></div>
    ${adding && html`<${NewLink} api=${api} close=${() => setAdding(false)} />`}`;
}

function NewLink({ api, close }) {
  const [it, set] = useState({ link: '', title: '', text: '' });
  const put = (name) => (e) => set({ ...it, [name]: e.target.value });
  const add = async () => { if (await act('POST', `${api}/entries`, { link: it.link.trim(), title: it.title.trim(), text: it.text.trim() })) close(); };
  return html`<${Dialog} title="Add a link" close=${close} onSubmit=${add}>
    <label class="lab"><span>Address</span><input class="field" type="url" placeholder="https://claude.ai/artifact/…" value=${it.link} onInput=${put('link')} /></label>
    <label class="lab"><span>Name</span><input class="field" value=${it.title} onInput=${put('title')} /></label>
    <label class="lab"><span>What it is</span><textarea class="field" rows="2" value=${it.text} onInput=${put('text')}></textarea></label>
    <div class="row"><span class="grow"></span><button type="button" class="btn quiet" onClick=${close}>Cancel</button><button class="btn main-act" disabled=${!it.link.trim() || !it.title.trim()}>Add</button></div><//>`;
}
const safe = (url) => (/^https?:\/\//.test(url || '') ? url : undefined);

const Links = ({ screen, project }) => html`<div style="display:grid;gap:8px;max-width:760px">${[...screen.entries].sort((a, b) => (a.data.order ?? 0) - (b.data.order ?? 0)).map(({ id, data, at }) => {
  const name = data.title || data.link;
  const remove = () => { if (confirm(`Remove the link ${name}? The page it goes to stays.`)) act('DELETE', `projects/${project.id}/screens/${screen.id}/entries/${encodeURIComponent(id)}`); };
  return html`<div class="row" key=${id}><a class="item grow" href=${safe(data.link)} target="_blank" rel="noreferrer"><div class="row"><${Icon} name=${data.icon || 'external-link'} size=${14} cls="dim" /><span class="name grow">${name}</span><small>${day(at)}</small></div>${data.text && html`<div class="dim">${data.text}</div>`}</a>
    ${mayRule(project) && html`<button class="tool" title="Remove this link" aria-label=${`Remove the link ${name}`} onClick=${remove}><${Icon} name="x" size=${14} /></button>`}</div>`;
})}</div>`;

// The pages of a project, in its settings: which agent looks after which, and those that were removed.
export function Pages({ project }) {
  const here = (useData(`projects/${project.id}/screens`, project.id, ['screens']).data || []).filter((one) => !one.standard);
  const gone = useData(`projects/${project.id}/removed-screens`, project.id, ['screens']).data || [];
  const keeper = (one) => project.team.find((who) => who.id === one.settings.kept_by)?.name;
  const [ordering, setOrdering] = useState(false);
  const pages = here.filter((one) => !one.finished), done = here.filter((one) => one.finished);
  return html`<section><h2 style="margin-bottom:6px">Pages</h2><p class="dim" style="margin-bottom:6px">The agents make these, keep them true and remove them. Tell the orchestrator what you want to see, and which agent keeps it. A page that was removed can come back.</p>
    ${here.length > 1 && html`<div class="row" style="margin-bottom:6px"><button type="button" class="btn quiet" aria-expanded=${String(ordering)} onClick=${() => setOrdering(!ordering)}>${ordering ? 'Done' : 'Change the order'}</button></div>`}
    ${ordering ? html`<${Order} project=${project} pages=${pages} done=${done} />` : here.map((one) => html`<a class="row" key=${one.id} style="padding:5px 0" href=${`/p/${project.id}/screens/${one.id}`}><${Icon} name=${one.settings.icon || KIND_ICON[one.kind]} size=${15} cls="dim" /><b>${one.title}</b><span class="dim cut grow">${keeper(one) ? `Kept by ${keeper(one)}${one.settings.changes ? `: ${one.settings.changes}` : ''}` : 'No agent keeps this one'}</span></a>`)}
    ${gone.map((one) => html`<div class="row" key=${one.id} style="padding:5px 0"><${Icon} name="x" size=${15} cls="faint" /><span class="faint cut grow">${one.title}, removed ${day(one.removed)}</span><button type="button" class="btn quiet" aria-label=${`Bring back ${one.title}`} onClick=${() => act('POST', `projects/${project.id}/removed-screens/${one.id}`)}>Bring back</button></div>`)}</section>`;
}
