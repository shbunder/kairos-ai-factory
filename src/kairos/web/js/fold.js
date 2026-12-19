// What fits in the bar of pages, and what goes under More: nothing as long as all of it fits. The one that is open
// always stands in the bar, in the last place there is.
export function fold(items, places) {
  if (items.length <= places) return [items, []];
  const shown = items.slice(0, Math.max(0, places - 1)); // one place is for More itself
  const open = items.find((one) => one.on);
  if (open && shown.length && !shown.includes(open)) shown[shown.length - 1] = open;
  return [shown, items.filter((one) => !shown.includes(one))];
}
