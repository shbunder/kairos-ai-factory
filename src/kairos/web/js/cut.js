// Where a long text stops for a first look: at the end of a sentence, so that it is not cut in the middle of a
// word. `null` when the whole of it is short enough to show at once. No imports: the tests read this file alone.
export const SHORT = 280;

export function cutAtSentence(text, limit = SHORT) {
  if (text.length <= limit) return null;
  const within = text.slice(0, limit);
  const ends = [...within.matchAll(/[.!?](?=\s)/g)];
  const at = ends.length ? ends.at(-1).index + 1 : within.lastIndexOf(' ');
  return text.slice(0, at > 0 ? at : limit).trimEnd();
}
