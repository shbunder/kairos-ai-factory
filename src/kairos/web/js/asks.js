// The questions to the owner: one card at a time, with a list of all; what is only news, and the answers on their
// way, stand apart under it. Which card is shown, and that it stays, is in stays.js.
import { html, useState, useEffect, useRef, Icon, act, ago, moment, useTyped } from './lib.js';
import { deck, keeps } from './stays.js';

const later = new Set(); // put off on this device, until the page is loaded again: the question stays open
const CALM = 400; // milliseconds after a card changed in which a tap was still meant for what stood there before

const waits = (n) => (n === 1 ? '1 ticket waits for it' : `${n} tickets wait for it`);
const from = (a, where) => `${where ? `${where} · ` : ''}${a.number ? `Question ${a.number} · ` : ''}${a.by}`;

// What became of an answer, in one sentence.
const became = (a) => (a.away ? 'It was put away.' : a.heard ? 'A session heard it.' : a.nobody ? 'No session waits for this answer any more.' : a.on_its_way ? `On its way: ${a.waits || 'it waits for its session to take it'}.` : '');

// The pictures of a question, small, each with its name. A tap opens them large. Whether they are old is said
// only when it is known; until then its line is empty, so that nothing moves when it comes.
function Pictures({ ask }) {
  const [open, setOpen] = useState(-1);
  const tapped = useRef(null); // the picture that was tapped: the keyboard goes back to it
  return html`<div class="shots">${ask.pictures.map((one, i) => html`<button type="button" key=${one.file} class="shot" onClick=${(e) => { tapped.current = e.currentTarget; setOpen(i); }}><img src=${`/api/files/${one.file}`} alt=${one.words} /><span>${one.name}</span></button>`)}</div>
    ${ask.pictures_of && ask.ticket && html`<p class="of dim" role="status"><span class=${ask.pictures_old === false ? '' : 'off'}>These show the work as it is now.</span><span class=${ask.pictures_old ? 'c-trouble' : 'off'}><${Icon} name="triangle-alert" size=${14} />These pictures are old: the work went on after they were made.</span></p>`}
    ${open >= 0 && html`<${Large} pictures=${ask.pictures} start=${open} close=${() => { setOpen(-1); tapped.current?.focus({ preventScroll: true }); }} />`}`;
}

// The pictures lie on top of each other at one size, so that what differs between now and new is seen by going
// from one to the other. Their sentences share a place too, so nothing moves.
function Large({ pictures, start, close }) {
  const [at, setAt] = useState(start);
  const box = useRef(null);
  useEffect(() => { box.current.showModal(); }, []);
  const step = (n) => setAt((i) => (i + n + pictures.length) % pictures.length);
  const key = (e) => {
    if (e.key === 'ArrowRight') step(1);
    if (e.key === 'ArrowLeft') step(-1);
    e.stopPropagation(); // Escape closes this, and not the ticket under it
  };
  return html`<dialog class="large" ref=${box} aria-label="Pictures" onKeyDown=${key} onClose=${close}>
    <div class="row bar-of"><div class="row names" role="group" aria-label="Which picture">${pictures.map((one, i) => html`<button type="button" key=${one.file} class=${`btn ${i === at ? '' : 'quiet'}`} aria-pressed=${String(i === at)} onClick=${() => setAt(i)}>${one.name}</button>`)}</div><span class="grow"></span><button type="button" class="tool" aria-label="Close" onClick=${() => box.current.close()}><${Icon} name="x" size=${18} /></button></div>
    <div class="stage" onClick=${() => step(1)}>${pictures.map((one, i) => html`<img key=${one.file} class=${i === at ? '' : 'off'} src=${`/api/files/${one.file}`} alt=${one.words} />`)}</div>
    <div class="row said-of"><div class="stack grow">${pictures.map((one, i) => html`<p key=${one.file} class=${i === at ? '' : 'off'}>${one.words}</p>`)}</div><a class="btn quiet" href=${`/api/files/${pictures[at].file}`} target="_blank" rel="noreferrer">Full size</a></div>
  </dialog>`;
}

// One question, with its answers for whoever may give one. Once it ended it keeps its height: its answers stay in
// their space but cannot be pressed, and what became of it lies over them.
// `next`: goes on to the next card, when it stands in a deck; `came`: whether a tap brought it up.
export function Ask({ ask, where, next, came, more, owner }) {
  const [words, setWords] = useTyped(`ask ${ask.id}`);
  const [saying, setSaying] = useState(false); // the option that needs words was picked
  const [busy, setBusy] = useState(false);
  const [mine, setMine] = useState(''); // what was answered here: the card says so before the hub's news comes
  const card = useRef(null), box = useRef(null);
  const reopened = !ask.ended && !ask.on_its_way && !!ask.refused;
  const over = !!(ask.ended || ask.on_its_way || (mine && !reopened));
  const was = useRef({ over, at: came ? Date.now() : 0 });
  if (was.current.over !== over) was.current = { over, at: Date.now() };
  const calm = () => Date.now() - was.current.at > CALM;
  // The keyboard goes to the card, as the buttons it had can no longer be used.
  useEffect(() => { if (mine && over) card.current?.focus({ preventScroll: true }); }, [mine, over]);
  useEffect(() => { if (saying) box.current?.focus(); }, [saying]);
  const answer = async (text) => {
    if (!text.trim() || busy || !calm()) return;
    setBusy(true);
    const done = await act('POST', `asks/${ask.id}`, { answer: text });
    setBusy(false);
    if (done) { setMine(text); setWords(''); }
  };
  const permission = ask.kind === 'permission';
  const said = ask.answer || mine;
  const pick = (one) => (one === ask.worded ? setSaying(!saying) : answer(one));
  return html`<article class="ask" data-ask=${ask.id} tabIndex=${-1} ref=${card}>
    <div class="row"><${Icon} name=${permission ? 'lock' : 'hand'} cls="c-bronze" /><span class="dim cut" title=${moment(ask.at)}>${from(ask, where)} · ${ago(ask.at)}</span></div>
    ${ask.ticket && html`<p class="of-ticket"><a class="chip mono" href=${`/p/${ask.project}/board/${ask.ticket}`}>${ask.ticket}</a>${ask.ticket_title && html`<span>${ask.ticket_title}</span>`}${ask.holds > 0 && html`<span class="dim">${waits(ask.holds)}</span>`}</p>`}
    <h3>${ask.question}</h3>
    ${ask.pictures?.length > 0 && html`<${Pictures} ask=${ask} />`}
    ${ask.advice && (permission ? html`<pre>${ask.advice}</pre>` : html`<p class="advice">${ask.advice}</p>`)}
    <div class="lap">
      <div class=${over ? 'answers said' : 'answers'}>
        ${!ask.yours && html`<p class="faint">${ask.named ? `This one is for ${ask.named}.` : ask.owners ? 'This one is for the owner.' : 'This waits for the owner or a member.'}</p>`}
        ${ask.yours && ask.options.map((one, i) => html`<button class="opt" key=${one} disabled=${busy} aria-expanded=${one === ask.worded ? String(saying) : undefined} onClick=${() => pick(one)}><span class="num">${i + 1}</span><span><b>${one}</b>${one === ask.advised && html`<span class="advised">Advised</span>`}${ask.explains?.[i] && html`<small>${ask.explains[i]}</small>`}</span></button>${ask.steps?.[i] && html`<div class="steps"><small>What you do when you pick this</small><pre>${ask.steps[i]}</pre></div>`}`)}
        ${ask.yours && ask.worded && saying && html`<form class="why" onSubmit=${(e) => { e.preventDefault(); if (words.trim()) answer(`${ask.worded}: ${words.trim()}`); }}><textarea class="field" rows="3" ref=${box} aria-label="What has to change" placeholder="What has to change?" value=${words} onInput=${(e) => setWords(e.target.value)}></textarea><button class="btn" disabled=${busy || !words.trim()}>Send</button></form>`}
        ${ask.yours && !permission && !ask.worded && html`<form class="opt" onSubmit=${(e) => { e.preventDefault(); answer(words); }}><span class="num">${ask.options.length + 1}</span><input aria-label="Your own answer" placeholder="Something else" value=${words} onInput=${(e) => setWords(e.target.value)} />${words.trim() && html`<button class="btn" disabled=${busy}>Send</button>`}</form>`}
        ${ask.chat && ask.number > 0 && !permission && !over && html`<a class="about" href=${`/p/${ask.project}/board?chat=1&about=${ask.id}`}><${Icon} name="message-square" size=${14} />Ask about this</a>`}
      </div>
      ${over && html`<div class="after"><p class="onway" role="status"><${Icon} name="clock" cls="c-bronze" /> ${said ? `Answered: ${said}. ${became(ask)}` : 'This question has ended: it no longer waits for you.'}</p>
        <div class="row">${next && html`<button class="btn" onClick=${() => calm() && next()}>${more ? 'Next question' : 'Close'}</button>`}${ask.nobody && owner && html`<${PutAway} a=${ask} then=${next} />`}</div></div>`}
    </div>
    ${ask.refused && !over && html`<p class="refused" role="alert"><${Icon} name="triangle-alert" cls="c-trouble" /> Not sent: ${ask.refused}</p>`}
  </article>`;
}

// The question that is shown and what can be done with the others. `looking`: false while nobody sees the cards:
// then none is held, and the first of the moment comes up when they are opened.
export function useDeck(asks, answered, looking = true) {
  const held = useRef(null), came = useRef(false);
  const [, draw] = useState(0);
  if (!looking) { held.current = null; came.current = false; }
  const now = deck(held.current, asks, answered, later);
  if (looking) held.current = now.shown;
  const show = (one) => { held.current = one; came.current = true; draw((n) => n + 1); };
  return {
    ...now, came: came.current,
    choose: (one) => { later.delete(one.id); show(one); },
    next: () => show(null),
    putOff: () => { later.add(now.shown.id); show(null); },
  };
}

// One question at a time, and all of them in a list. `names`: of the projects, where the page shows more than one.
// `news`: what is only to be seen. `answered`: the answers on their way. `asked`: the one the address names.
// `children`: what else waits, between the question and the news.
export function Cards({ hold, news, answered, names = {}, owner, asked, children }) {
  const [all, setAll] = useState(false);
  const box = useRef(null);
  const { list, at, shown, came } = hold;
  const waiting = list.filter((a) => !later.has(a.id));
  const [taps, setTaps] = useState(0);
  // A card that a tap brought up is seen from its top, and the keyboard goes along. It hangs on the tap's own
  // draw: an effect of the draw before may run only now, while the card is not there yet.
  useEffect(() => { if (taps) focusOn(box.current, 'article.ask'); }, [taps]);
  // The question of the address comes up once. After that the arrows and Later go on from it: the address still
  // names it, and would pull them back.
  const opened = useRef(null);
  useEffect(() => {
    if (!asked || opened.current === asked) return;
    const one = list.find((a) => a.id === asked);
    if (shown?.id !== asked) { if (one) hold.choose(one); return; }
    opened.current = asked;
    focusOn(box.current, `[data-ask="${CSS.escape(asked)}"]`);
  }, [asked, shown?.id === asked]);
  const by = (then) => (...given) => { setTaps((n) => n + 1); setAll(false); then(...given); };
  const ways = answered.filter((a) => a.id !== shown?.id);
  return html`<div class="deck" ref=${box}>
    ${(shown || list.length > 0) && html`<div class="row deckbar">
      ${list.length > 1 && html`<button class="tool" aria-label="The question before" disabled=${at < 1} onClick=${by(() => hold.choose(list[at - 1]))}><${Icon} name="chevron-left" /></button>
        <span class="dim count">${at >= 0 ? `${at + 1} of ${list.length}` : `${list.length} wait`}</span>
        <button class="tool" aria-label="The question after" disabled=${at >= list.length - 1} onClick=${by(() => hold.choose(list[at + 1]))}><${Icon} name="chevron-right" /></button>`}
      ${(list.length > 1 || !shown) && html`<button class="btn quiet" aria-expanded=${String(all)} onClick=${() => setAll(!all)}>${all ? 'Back to the question' : 'Show all'}</button>`}
      <span class="grow"></span>
      ${shown && at >= 0 && !all && html`<button class="btn quiet" title="It stays open, and comes after the others" onClick=${by(hold.putOff)}>Later</button>`}
    </div>`}
    ${!shown && !all && list.length > 0 && html`<p class="dim put-off">${list.length === 1 ? 'You put one question off' : `You put ${list.length} questions off`} for later. ${list.length === 1 ? 'It still waits' : 'They still wait'} for you.</p>`}
    ${all && html`<div class="every">${list.map((a) => html`<button key=${a.id} class="ask-line" aria-current=${a.id === shown?.id ? 'true' : undefined} onClick=${by(() => hold.choose(a))}><${Icon} name=${a.kind === 'permission' ? 'lock' : 'hand'} cls="c-bronze" /><span><b>${a.question}</b><small>${[names[a.project], a.ticket, a.holds > 0 && waits(a.holds), ago(a.at), later.has(a.id) && 'put off for later'].filter(Boolean).join(' · ')}</small></span></button>`)}</div>`}
    ${shown && !all && html`<${Ask} key=${shown.id} ask=${shown} where=${names[shown.project]} next=${by(hold.next)} came=${came} more=${waiting.length > 0} owner=${owner} />`}
    ${children}
    <${News} news=${news} names=${names} />
    ${ways.length > 0 && html`<section class="apart"><h2>Your answers</h2>${ways.map((a) => html`<${Way} key=${a.id} a=${a} where=${names[a.project]} owner=${owner} />`)}</section>`}
  </div>`;
}

// Brings a card into view, from its top when it is a tall one, with the keyboard on it.
export function focusOn(box, what) {
  const card = box?.querySelector(what);
  if (!card) return;
  card.focus({ preventScroll: true });
  card.scrollIntoView({ block: 'nearest' });
  if (card.getBoundingClientRect().top < 0 || card.offsetHeight > innerHeight / 2) card.scrollIntoView({ block: 'start' });
}

// What Kairos only wants to be seen. One that was seen keeps its place until the page is left.
function News({ news, names }) {
  const seen = useRef([]);
  const rows = (seen.current = keeps(seen.current, news));
  if (!rows.length) return null;
  return html`<section class="apart"><h2>News</h2>${rows.map((a) => html`<article key=${a.id} class="ask" data-ask=${a.id} tabIndex=${-1}>
    <div class="row"><span class="dim cut">${from(a, names[a.project])} · ${ago(a.at)}</span></div><h3>${a.question}</h3>${a.advice && html`<p class="advice">${a.advice}</p>`}
    <div class="row">${a.gone ? html`<span class="dim seen" role="status"><${Icon} name="check" size=${14} />Seen</span>` : a.yours && html`<button class="btn" onClick=${() => act('POST', `asks/${a.id}`, { answer: a.options[0] })}>${a.options[0]}</button>`}
      ${a.chat && a.number > 0 && html`<a class="about" href=${`/p/${a.project}/board?chat=1&about=${a.id}`}><${Icon} name="message-square" size=${14} />Ask about this</a>`}</div></article>`)}</section>`;
}

// Takes away the card of an answer that no session will hear. Only the owner does; it never goes by itself.
function PutAway({ a, then }) {
  const [busy, setBusy] = useState(false);
  const away = async () => { setBusy(true); const done = await act('POST', `asks/${a.id}/away`); setBusy(false); if (done) then?.(); };
  return html`<button class="btn" disabled=${busy} onClick=${away}>Put away</button>`;
}

// An answer that no session heard yet.
function Way({ a, where, owner }) {
  return html`<article class="ask way" data-ask=${a.id} tabIndex=${-1}>
    <div class="row"><span class="dim cut">${from(a, where)} · ${ago(a.answered || a.at)}</span></div><h3>${a.question}</h3>
    <div class="row"><p class="onway grow"><${Icon} name="clock" cls="c-bronze" /> Answered: ${a.answer}. ${became(a)}</p>${a.nobody && owner && html`<${PutAway} a=${a} />`}</div></article>`;
}
