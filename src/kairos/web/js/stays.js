// Which question the page shows. One at a time, and it never changes while somebody looks at it: a tap may be
// on its way to it. What is new, or goes before it, only changes the list around it. When it ended meanwhile
// the card says so and stays, until somebody taps (KAI-219, KAI-373). It imports nothing, so a test can run it.

// `held`: the card as this page showed it last, or null. `open`: the questions that wait, in the hub's order.
// `answered`: the answers on their way to a session. `later`: the ids put off on this page; they come last, and
// none of them comes up by itself. Gives the `list`, the place of the card in it (`at`, -1 when it ended), and
// the card that is `shown`: as it was when it came up, with only what has a place of its own on it kept fresh.
export function deck(held, open, answered, later) {
  const list = [...open.filter((a) => !later.has(a.id)), ...open.filter((a) => later.has(a.id))];
  if (!held) {
    const first = list.findIndex((a) => !later.has(a.id));
    return { list, at: first, shown: list[first] || null };
  }
  const at = list.findIndex((a) => a.id === held.id);
  if (at >= 0) {
    const { ended, on_its_way, heard, nobody, away, ...card } = held; // an answer that was taken back opens it again
    return { list, at, shown: { ...card, pictures_old: list[at].pictures_old, refused: list[at].refused } };
  }
  const way = answered.find((a) => a.id === held.id);
  // Its answer is no longer on its way. One that no session waited for was put away, here or on another device;
  // any other was heard.
  const away = !!(held.away || held.nobody);
  if (!way) return { list, at, shown: { ...held, ended: true, away, nobody: false, heard: !away && !!held.on_its_way } };
  return { list, at, shown: { ...held, ended: true, heard: false, away: false, on_its_way: true, answer: way.answer, waits: way.waits, nobody: way.nobody } };
}

// A list of cards that each go by a tap, such as news. One that is gone keeps its place, marked `gone`, until
// the page is left, so that the next one does not come under the finger that took this one away.
export function keeps(seen, open) {
  const now = new Map(open.map((a) => [a.id, a]));
  const known = new Set(seen.map((a) => a.id));
  return [...seen.map((a) => now.get(a.id) || { ...a, gone: true }), ...open.filter((a) => !known.has(a.id))];
}
