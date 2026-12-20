// The order of the questions on a page. A question the page has shown keeps its place: answered here or
// elsewhere, its card stays where it was, at the same height, showing its answer, until the page is opened
// anew (then an answered card goes to the end, as it always did). A new question goes to the end. So nothing
// moves under a finger that is about to tap the next card.
// `seen`: the list this page showed last; `open`: the questions that wait; `answered`: the answers on their way.
// An answer on its way does not say whether the owner may answer (`yours`), so what the page had of the question
// is kept under it: its answers stay in their space, at the same height.
export function stays(seen, open, answered) {
  const now = new Map([...open, ...answered].map((a) => [a.id, a]));
  const known = new Set(seen.map((a) => a.id));
  const kept = seen.flatMap((a) => {
    if (now.has(a.id)) return [{ ...a, ...now.get(a.id) }];
    // Answered, and no session is told of it any more: it is heard. An open question that is gone is dropped.
    return a.on_its_way ? [{ ...a, heard: true }] : [];
  });
  return [...kept, ...[...now.values()].filter((a) => !known.has(a.id))];
}
