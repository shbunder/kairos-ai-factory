// The branches of a project on every machine, with what is in them.
import { html, useState, useMemo, Icon, useData, act, ago, Problem, go } from './lib.js';
import { Where } from './sessions.js';

export function Branches({ project, part, overview }) {
  const { data, error } = useData(`projects/${project.id}/branches`, project.id, ['branches', 'tickets']);
  const open = part.join('/');
  const overlap = useMemo(() => overlaps(data || []), [data]);
  if (!data) return html`<${Problem} error=${error} />`;
  const base = project.settings.branch;
  const one = data.find((b) => b.name === open);
  if (open && one) return html`<${Changes} key=${open} branch=${one} project=${project} overlap=${overlap[one.name] || []} />`;
  return html`<div class="head"><h1>Branches</h1><span class="faint">next to ${base}</span></div><div class="scroll"><div class="page">
    ${!data.length ? html`<div class="empty"><h2>No branches besides ${base}</h2><p>They appear when a session starts building. A machine shows the branches of the repositories its own settings allow.</p></div>` : html`<div class="wide"><table class="table"><thead><tr><th>Branch</th><th>Ticket</th><th class="num">New</th><th class="num">Behind</th><th>Where</th><th>Last change</th></tr></thead><tbody>
      ${data.map((b) => html`<tr key=${b.name} class="link" onClick=${() => go(`/p/${project.id}/branches/${b.name}`)}>
        <td><a class="mono" href=${`/p/${project.id}/branches/${b.name}`}>${b.name}</a><div class="faint cut" style="max-width:380px">${b.subject}</div>
          ${overlap[b.name] && html`<div class="row c-bronze" style="gap:5px;font-size:12px"><${Icon} name="triangle-alert" size=${12} />Changes the same files as ${overlap[b.name].map((o) => o.name).join(', ')}</div>`}</td>
        <td>${b.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${b.ticket}`} onClick=${(e) => e.stopPropagation()}>${b.ticket}</a>`}</td>
        <td class="num">${b.ahead ? html`<span class="c-alive">${b.ahead}</span>` : html`<span class="faint">all on ${base}</span>`}</td><td class="num">${b.behind || html`<span class="faint">0</span>`}</td>
        <td><div style="display:grid;gap:2px">${b.places.map((p) => html`<div class="row" style="gap:6px">${p.folder ? html`<${Where} machines=${overview.machines} id=${p.machine} />` : html`<span class="faint">Repository only</span>`}${p.dirty && html`<span class="chip bronze">Not committed</span>`}${p.folder && !p.remote && html`<span class="chip">Not pushed</span>`}</div>`)}</div></td>
        <td class="dim" style="white-space:nowrap">${ago(b.at)}</td></tr>`)}
    </tbody></table></div>`}
  </div></div>`;
}

// Two branches that both have something new in the same file will meet when they land.
function overlaps(branches) {
  const out = {};
  const live = branches.filter((b) => b.ahead && b.files?.length);
  for (const a of live) for (const b of live) if (a !== b) { const same = a.files.filter((f) => b.files.includes(f)); if (same.length) (out[a.name] ||= []).push({ name: b.name, files: same }); }
  return out;
}

function Changes({ branch, project, overlap }) {
  const { data, error } = useData(`projects/${project.id}/changes/${branch.name}`, project.id, ['changes']);
  const [notes, setNotes] = useState([]);
  const session = useData(`projects/${project.id}/sessions`, project.id, ['sessions']).data?.find((s) => s.ours && s.branch === branch.name);
  const files = useMemo(() => split(data?.text || ''), [data?.text]);
  const send = async () => { const text = ['Please change this on your branch:', ...notes.map((n) => `- ${n.file}:${n.line} \`${n.code.trim().slice(0, 120)}\`\n  ${n.text}`)].join('\n'); if (await act('POST', `sessions/${session.id}/say`, { text })) { setNotes([]); go(`/p/${project.id}/sessions/${session.id}`); } };
  return html`<div class="head"><a class="tool" aria-label="All branches" href=${`/p/${project.id}/branches`}><${Icon} name="chevron-left" size=${17} /></a><h1 class="mono cut">${branch.name}</h1>
      ${branch.ticket && html`<a class="chip mono" href=${`/p/${project.id}/board/${branch.ticket}`}>${branch.ticket}</a>`}<span class="grow"></span>
      ${notes.length > 0 && html`<button class="btn main-act" disabled=${!session} title=${session ? '' : 'No session of this branch to send it to'} onClick=${send}>Send ${notes.length} ${notes.length === 1 ? 'remark' : 'remarks'} to the session</button>`}</div>
    <div class="scroll"><div class="page" style="max-width:1280px">
      <p class="dim" style="margin-bottom:16px">${branch.ahead} new ${branch.ahead === 1 ? 'commit' : 'commits'}, ${branch.behind} behind ${project.settings.branch}${files.length ? `, ${files.length} ${files.length === 1 ? 'file' : 'files'} changed` : ''}. ${session ? 'Click a line to write a remark for the session that built this.' : ''}</p>
      ${overlap.map((o) => html`<p class="row c-bronze" style="margin-bottom:8px"><${Icon} name="triangle-alert" size=${14} />${o.name} also changes ${o.files.slice(0, 4).join(', ')}${o.files.length > 4 ? ` and ${o.files.length - 4} more` : ''}</p>`)}
      ${error && html`<p class="c-trouble">${error.message}</p>`}
      ${!error && (!data || data.state === 'asked') && html`<div class="row dim">Asking the machine for the changes<div class="meander" style="width:72px"></div></div>`}
      ${data?.error && html`<p class="c-trouble">${data.error}</p>`}
      ${data?.state === 'there' && !files.length && html`<div class="empty"><h2>Nothing new here</h2><p>Everything on this branch is already on ${project.settings.branch}.</p></div>`}
      ${files.map((f) => html`<${File} key=${f.name} file=${f} notes=${notes.filter((n) => n.file === f.name)} add=${session && ((n) => setNotes([...notes.filter((x) => x.file !== n.file || x.line !== n.line), n].filter((x) => x.text)))} />`)}
    </div></div>`;
}

function split(text) {
  const files = [];
  let file = null, line = 0;
  for (const raw of text.split('\n')) {
    if (raw.startsWith('diff --git ')) { file = { name: raw.split(' b/').at(-1), rows: [], plus: 0, minus: 0 }; files.push(file); continue; }
    if (!file || /^(index|---|\+\+\+|new file|deleted file|similarity|rename|old mode|new mode)/.test(raw)) continue;
    const hunk = raw.match(/^@@ -\d+(?:,\d+)? \+(\d+)/);
    if (hunk) { line = Number(hunk[1]); file.rows.push({ kind: 'hunk', text: raw.replace(/^@@.*@@ ?/, '') }); continue; }
    if (raw[0] === '+') { file.plus++; file.rows.push({ kind: 'plus', line: line++, text: raw.slice(1) }); }
    else if (raw[0] === '-') { file.minus++; file.rows.push({ kind: 'minus', line, text: raw.slice(1) }); }
    else if (raw[0] === ' ') file.rows.push({ kind: 'same', line: line++, text: raw.slice(1) });
    else if (raw) file.rows.push({ kind: 'hunk', text: raw });
  }
  return files;
}

function File({ file, notes, add }) {
  const [at, setAt] = useState(null);
  const [text, set] = useState('');
  const large = file.rows.length > 600;
  return html`<details class="diff" open=${!large}><summary class="row"><${Icon} name="chevron-down" size=${14} /><span class="mono grow cut">${file.name}</span><span class="mono c-alive">+${file.plus}</span><span class="mono c-trouble">−${file.minus}</span></summary>
    <div class="wide"><div class="rows">${file.rows.map((r, i) => html`<div class="dr ${r.kind} ${add && r.line ? 'can' : ''}" key=${i} onClick=${() => { if (add && r.line && !String(getSelection())) { setAt(i); set(notes.find((n) => n.row === i)?.text || ''); } }}><i>${r.kind === 'minus' ? '' : r.line}</i><code>${r.text || ' '}</code></div>
      ${at === i ? html`<form class="note row" onSubmit=${(e) => { e.preventDefault(); add({ file: file.name, line: r.line, code: r.text, text: text.trim(), row: i }); setAt(null); }}><input class="field grow" ref=${(el) => el && !el.value && el.focus()} placeholder="What should change here?" aria-label="Remark" value=${text} onInput=${(e) => set(e.target.value)} /><button class="btn main-act">Keep</button><button type="button" class="btn quiet" onClick=${() => setAt(null)}>Cancel</button></form>` : notes.find((n) => n.row === i) && html`<div class="note c-bronze">${notes.find((n) => n.row === i).text}</div>`}`)}</div></div></details>`;
}
