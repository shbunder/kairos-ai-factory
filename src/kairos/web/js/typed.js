// Words typed and not sent yet, or a form that is not saved yet. They stay with the conversation, the ticket or the
// document they were typed in, until the page is loaded again.
// It imports nothing, so a test can run it.

const kept = new Map();
const boxes = new Set();

export const typed = (where) => kept.get(where) || '';
export function type(where, words) {
  if (words) kept.set(where, words); else kept.delete(where);
  boxes.forEach((tell) => tell());
}
// Takes the words out of their box and sends them. What did not arrive comes back, before what was typed since.
export async function send(where, say) {
  const words = typed(where);
  if (!words.trim()) return;
  type(where, '');
  let ok = false;
  try { ok = await say(words.trim()); } finally { if (!ok) type(where, [words, typed(where)].filter(Boolean).join('\n')); }
}
// Calls `tell` when something was typed, sent or came back. Gives what stops that.
export function onTyped(tell) {
  boxes.add(tell);
  return () => { boxes.delete(tell); };
}
