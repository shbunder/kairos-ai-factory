// At work: the last twelve hours on one time line, with now at the right (design/the-page, "At work"; how it
// looks: design/mock-up/at-work-drawn). The hub makes every number and time (timeline.py); this only draws them.
// On a phone the line shows the last six hours.
import { html, useData, useState, useEffect, Problem, remembered, split } from './lib.js';
import { Stone, Wave } from './marks.js';

const HOUR = 3600;
const PHONE = '(max-width: 960px)';

// How long, as the time line says it beside a row: "3 min", "1 h", "1 h 17".
export function span(seconds) {
  const { minutes, hours, rest } = split(seconds);
  if (!hours) return `${Math.max(1, minutes)} min`;
  return rest ? `${hours} h ${String(rest).padStart(2, '0')}` : `${hours} h`;
}
const clockOf = (at) => new Date(at * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });

function useNarrow() {
  const [narrow, set] = useState(() => matchMedia(PHONE).matches);
  useEffect(() => { const m = matchMedia(PHONE); const on = () => set(m.matches); m.addEventListener('change', on); return () => m.removeEventListener('change', on); }, []);
  return narrow;
}

// Where a moment stands on the line, in percent from its left end.
const placer = (lo, hi) => (t) => (Math.min(Math.max(t, lo), hi) - lo) * 100 / (hi - lo);

// The bars of one row: sessions in grey (a filled one builds, one with an edge reviews), the time it waited for
// you in bronze, a red mark where it came back, and the wave from the moment its holder is at work now.
function Line({ row, x, lo, hi, words }) {
  const wave = row.now ? Math.max(row.since, ...row.bars.filter((b) => b.kind === 'you').map((b) => b.end)) : null;
  const shown = row.bars.map((b) => ({ ...b, end: wave === null ? b.end : Math.min(b.end, wave) })).filter((b) => b.end > lo && b.end > b.start);
  return html`<span class="tl" role="img" aria-label=${words}><i class="wire"></i>
    ${shown.map((b) => html`<i key=${b.start} class="bar ${b.kind}" style=${`left:${x(b.start)}%;width:max(5px,${x(b.end) - x(b.start)}%)`}></i>`)}
    ${row.back.filter((t) => t >= lo).map((t) => html`<i key=${t} class="back" style=${`left:${x(t)}%`}></i>`)}
    ${wave !== null && html`<${Wave} style=${`left:min(${x(wave)}%,calc(100% - 36px));right:0`} />`}</span>`;
}

// What a row says to who cannot see the bars.
function rowWords(row, hi) {
  const worked = row.bars.filter((b) => b.kind !== 'you').reduce((n, b) => n + b.end - b.start, 0);
  const waited = row.bars.filter((b) => b.kind === 'you').reduce((n, b) => n + b.end - b.start, 0);
  return [`${row.bars.length ? `At work for ${span(worked)}` : 'Not at work yet'} in these hours`, waited && `waited ${span(waited)} for you`,
    row.back.length && `came back ${row.back.length === 1 ? 'once' : `${row.back.length} times`}`, row.now ? 'at work now' : row.waits ? `waits for you since ${span(hi - row.since)}` : ''].filter(Boolean).join(', ');
}

// A ticket at work: its title, its sessions on the time line, and who has it since when.
function Row({ row, x, lo, hi, project, narrow }) {
  const you = row.waits;
  const since = you ? Math.max(...row.bars.filter((b) => b.kind === 'you').map((b) => b.start), row.since) : row.since;
  const who = you ? 'Your answer' : row.who;
  const to = row.session ? `/p/${project.id}/sessions/${row.session}` : `/p/${project.id}/board/${row.ticket}`;
  const line = html`<${Line} row=${row} x=${x} lo=${lo} hi=${hi} words=${rowWords(row, hi)} />`;
  if (narrow) return html`<a class="li tl-row" href=${to}><span class="cut title">${row.title}</span><span class="under">${line}<span class=${you ? 'c-bronze' : 'dim'}>${you ? span(hi - since) : `${who}, ${span(hi - since)}`}</span></span></a>`;
  return html`<a class="li tl-row" href=${to}><span class="cut">${row.title}</span>${line}<span class="who ${you ? 'c-bronze' : ''}"><span class="grow cut">${who}</span><span class=${you ? '' : 'dim'}>${span(hi - since)}</span></span></a>`;
}

// The work of the other projects on a machine, as one grey row.
function Others({ row, x, lo, hi, narrow }) {
  const line = html`<span class="faded"><${Line} row=${{ ...row, back: [], now: false }} x=${x} lo=${lo} hi=${hi} words=${`Other projects, at work for ${span(row.bars.reduce((n, b) => n + b.end - b.start, 0))} in these hours`} /></span>`;
  if (narrow) return html`<div class="tl-row dim"><span class="cut title">${row.title}</span><span class="under">${line}<span>${row.who}, ${span(hi - row.since)}</span></span></div>`;
  return html`<div class="tl-row dim"><span class="cut">${row.title}</span>${line}<span class="who"><span class="grow cut">${row.who}</span><span>${span(hi - row.since)}</span></span></div>`;
}

// What was finished, a stone at the time of each, with the last one named.
function Finished({ finished, x, lo, hi, narrow }) {
  const last = finished.at(-1);
  const title = html`<span class="cut dim">Last: ${last.title}</span>`;
  const line = html`<span class="tl" role="img" aria-label=${`${finished.length} finished in these hours`}><i class="wire"></i>${finished.filter((f) => f.at >= lo).map((f) => html`<${Stone} key=${f.key} kind="can" title=${`${f.key} ${f.title}, ${clockOf(f.at)}`} style=${`left:calc(${x(f.at)}% - 6px)`} />`)}</span>`;
  const when = html`<span class="dim">${span(hi - last.at)} ago</span>`;
  return html`<div class="tl-row">${title}${narrow ? html`<span class="under">${line}${when}</span>` : html`${line}${when}`}</div>`;
}

// A machine as a small temple, a column for each place: teal for this project, grey for another, an edge when free.
export function Temple({ columns }) {
  const n = Math.max(columns.length, 1);
  const width = 9 * n + 7;
  const fill = { ours: 'var(--alive)', other: 'var(--faint)', free: 'none' };
  return html`<svg aria-hidden="true" width=${width} height="26" viewBox=${`0 0 ${width} 26`} class="temple">
    <path d=${`M2 8.5L${width / 2} 1.5L${width - 2} 8.5z M2 24.5h${width - 4}`} fill="none" stroke="var(--faint)" stroke-width="1.3" stroke-linejoin="round" />
    ${columns.map((c, i) => html`<rect key=${i} x=${5.5 + 9 * i} y="11" width="5" height="11" rx="1" fill=${fill[c]} stroke=${c === 'free' ? 'var(--line-strong)' : fill[c]} stroke-width="1.2" />`)}</svg>`;
}

// The most places there were in these hours: the top of the drawing.
const topOf = (places) => Math.max(1, places.all, ...places.line.map((p) => Math.max(p.all, p.ours + p.others)));

// How full the factory was: all that was in use in grey, this project's part of it in teal, all places dotted.
function Fill({ places, lo, hi, height, name }) {
  const points = places.line.length ? places.line : [{ at: lo, ours: places.ours, others: places.others, all: places.all }];
  const top = topOf(places);
  const x = (t) => ((Math.max(t, lo) - lo) * 1000 / (hi - lo)).toFixed(1);
  const y = (v) => (height - (v * (height - 1)) / top).toFixed(1);
  const steps = (value) => {
    const seen = points.filter((p, i) => i === points.length - 1 || points[i + 1].at > lo);
    let d = `M0 ${height}`;
    seen.forEach((p, i) => { const next = i + 1 < seen.length ? seen[i + 1].at : hi; d += `L${x(p.at)} ${y(value(p))}L${x(next)} ${y(value(p))}`; });
    return `${d}L1000 ${height}Z`;
  };
  const all = points.filter((p, i) => i === points.length - 1 || points[i + 1].at > lo).map((p, i, seen) => `${i ? 'L' : 'M'}${x(p.at)} ${(Number(y(p.all)) + 0.5).toFixed(1)}H${x(i + 1 < seen.length ? seen[i + 1].at : hi)}`).join('');
  const words = `Places in use since ${clockOf(lo)}. Now ${places.ours + places.others} of ${places.all}, ${places.ours} of them for ${name}.`;
  return html`<svg role="img" aria-label=${words} width="100%" height=${height} viewBox=${`0 0 1000 ${height}`} preserveAspectRatio="none" class="fill">
    <path d=${steps((p) => p.ours + p.others)} fill="var(--high)" /><path d=${steps((p) => p.ours)} fill="var(--alive)" fill-opacity=".62" />
    <path d=${all} stroke="var(--faint)" stroke-width="1" stroke-dasharray="2 4" fill="none" vector-effect="non-scaling-stroke" /></svg>`;
}

// The hours under the line, every two (on a phone every two of six), and now. On a phone the line begins at the edge
// of the screen, so the first hour stands no further left than half its own width; on a wide screen an hour just before now is only a
// line, or its word would run into the time of now (`near`: only where the line is short).
function hoursOf(lo, hi) {
  const marks = [];
  for (let t = Math.ceil(lo / (2 * HOUR)) * 2 * HOUR; t < hi - HOUR / 2; t += 2 * HOUR) marks.push(t);
  return marks;
}

const legendParts = [['bar full', 'builder'], ['bar edge', 'reviewer'], ['wave', 'at work now'], ['bar you', 'waited for you'], ['back', 'came back'], ['stone can', 'finished']];
function Legend() {
  const [away, setAway] = remembered('legend.at-work', false);
  if (away) return null;
  return html`<p class="legend dim">${legendParts.map(([cls, word]) => html`<span key=${word}>${cls === 'wave' ? html`<${Wave} />` : cls.startsWith('stone') ? html`<${Stone} kind="can" />` : html`<i class=${cls}></i>`}${word}</span>`)}<button type="button" class="dim put-away" onClick=${() => setAway(true)}>Put away</button></p>`;
}

const lead = (title, count) => html`<h2 class="tl-head"><span class="tl-what"><span><span class="b">${title}</span>${" "}<span class="dim count">${count}</span></span></span></h2>`;

export function AtWork({ project, stuck }) {
  const narrow = useNarrow();
  const { data, error, again } = useData(`projects/${project.id}/at-work`, project.id, ['sessions', 'tickets', 'machines', 'jobs', 'asks']);
  useEffect(() => { const each = setInterval(again, 60_000); return () => clearInterval(each); }, []); // now moves on
  if (!data?.places) return html`${stuck}<${Problem} error=${error} />`;
  const hi = data.now;
  const lo = narrow ? hi - 6 * HOUR : data.since;
  const x = placer(lo, hi);
  const { places } = data;
  const used = places.ours + places.others;
  const hours = hoursOf(lo, hi);
  const rows = (list) => list.map((row) => html`<${Row} key=${row.ticket} row=${row} x=${x} lo=${lo} hi=${hi} project=${project} narrow=${narrow} />`);
  const waitsFirst = data.waits.length > 0 && html`${lead('Waits for you', data.waits.length)}${rows(data.waits)}`;
  return html`<div class="at-work ${narrow ? 'narrow' : ''}"><h1 class="only-sr">At work</h1>${stuck}
    <div class="tl-grid">
      ${!narrow && html`<div class="tl-lines" aria-hidden="true"><span></span><span class="on">${hours.map((t) => html`<i key=${t} style=${`left:${x(t)}%`}></i>`)}<i class="tl-now"></i></span><span></span></div>`}
      <div class="tl-places"><span><span class="b big">${used} of ${places.all} places in use</span><br /><span class="dim">${places.ours} for ${project.name}, ${places.others} for others</span></span>
        <span class="chart"><${Fill} places=${places} lo=${lo} hi=${hi} height=${narrow ? 40 : 54} name=${project.name} /></span>${!narrow && html`<span class="dim all" style=${`margin-top:${Math.round(54 * (1 - places.all / topOf(places))) - 8}px`}>${places.all} places</span>`}</div>
      <div class="tl-hours dim"><span></span><span class="on">${hours.filter((t) => narrow || hi - t >= 0.75 * HOUR).map((t) => html`<span key=${t} class=${hi - t < 1.1 * HOUR ? 'near' : ''} style=${`left:${narrow ? `max(18px,${x(t)}%)` : `${x(t)}%`}`}>${clockOf(t)}</span>`)}</span>${!narrow && html`<span class="b tl-now">${clockOf(hi)}</span>`}</div>
      ${data.quiet && html`<p class="tl-quiet">${data.quiet}</p>`}
      ${waitsFirst}
      ${data.machines.map((m) => html`<h2 class="tl-head" key=${m.id}><span class="tl-what"><${Temple} columns=${m.columns} /><span><span class="b">${m.name}</span>${" "}<span class="dim count">${m.on ? `${m.ours + m.others} of ${m.room}` : 'off'}</span></span></span></h2>
        ${rows(m.rows)}${m.others_row && html`<${Others} row=${m.others_row} x=${x} lo=${lo} hi=${hi} narrow=${narrow} />`}`)}
      ${data.finished.length > 0 && html`${lead('Finished', data.finished.length)}<${Finished} finished=${data.finished} x=${x} lo=${lo} hi=${hi} narrow=${narrow} />`}
    </div>
    <div class="tl-row tl-tonight"><span class="b">${tonightWord(data.tonight)}</span><span class="items">${data.tonight.length ? data.tonight.slice(0, 4).map((t) => html`<a key=${t.id} href=${`/p/${project.id}/settings/schedule`}><span class="dim">${clockOf(t.at)}</span> ${t.name}</a>`) : html`<span class="dim">Nothing on the schedule</span>`}</span>
      ${data.log ? html`<a class="dim" href=${`/p/${project.id}/sessions/${data.log}`}>Orchestrator’s log</a>` : html`<span></span>`}</div>
    <${Legend} /></div>`;
}

// "Tonight" when all that comes does so in the evening or the night; otherwise what it is.
function tonightWord(coming) {
  const night = coming.every((t) => { const h = new Date(t.at * 1000).getHours(); return h >= 18 || h < 8; });
  return night ? 'Tonight' : 'Coming';
}
