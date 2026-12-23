// What one person changed, beside what others changed meanwhile. It imports nothing, so a test can run it.

export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const named = (x) => !!x && typeof x === 'object' && !Array.isArray(x);

// `mine` was made from `from`, and the hub now has `now`. What I changed stays mine; the rest is as it is now. This goes
// entry by entry, as deep as the names go. A list, or a text, counts as one.
export function newest(from, mine, now) {
  if (same(mine, from)) return now;
  if (![from, mine, now].every(named)) return mine;
  const all = Object.keys({ ...now, ...mine }).map((name) => [name, newest(from[name], mine[name], now[name])]);
  return Object.fromEntries(all.filter(([, value]) => value !== undefined));
}

// Only the entries that are not as they were.
export const changed = (from, mine) => Object.fromEntries(Object.entries(mine).filter(([name, value]) => !same(value, from[name])));

// The entries that both changed, each in another way: there the person chooses.
export const both = (from, mine, now) => Object.keys(changed(from, mine)).filter((name) => !same(now[name], from[name]) && !same(now[name], mine[name]));
