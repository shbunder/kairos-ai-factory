// Which of a project's own pages stand in the bar, from how wide each is and how much room there is. They keep their
// order. The one that is open always stands there: when it is one of the others, it takes the last place. `more`: how
// wide the word is under which the rest goes. With no room for any, none stands there and all go under one word.
const GAP = 2; // pixels between two of them, as in app.css

export function fold(items, widths, room, more) {
  const long = (some) => some.reduce((sum, i) => sum + widths[i] + GAP, 0);
  const all = items.map((_, i) => i);
  if (long(all) - GAP <= room) return [items, []];
  const left = room - more;
  let count = 0;
  while (count < all.length && long(all.slice(0, count + 1)) <= left) count++;
  const open = items.findIndex((one) => one.on);
  let shown = all.slice(0, count);
  if (open >= count) {
    while (shown.length && long([...shown, open]) > left) shown.pop();
    shown = long([...shown, open]) <= left ? [...shown, open] : [];
  }
  return [shown.map((i) => items[i]), items.filter((_, i) => !shown.includes(i))];
}
