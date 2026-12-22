// What fits in the bar of pages: the first `places` of them. The one that is open always stands in the bar, in the
// last place there is, so the rest of the list goes under More and the open page never does.
export function fold(items, places) {
  const open = items.find((one) => one.on);
  const shown = items.slice(0, Math.max(0, places));
  if (open && shown.length && !shown.includes(open)) shown[shown.length - 1] = open;
  return [shown, items.filter((one) => !shown.includes(one))];
}
