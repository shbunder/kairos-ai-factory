// Which waiting questions are new since the page opened. It uses only the vendored Preact, so a test can run it.
import { useEffect, useRef } from '../vendor/preact-htm.js';

// `waiting` is null until the first answer of the hub. What is in that answer was there already, also when it is nothing.
export function useNew(waiting, tell) {
  const known = useRef(null);
  useEffect(() => {
    if (!waiting) return;
    if (known.current) waiting.filter((a) => !known.current.includes(a.id)).forEach(tell);
    known.current = waiting.map((a) => a.id);
  }, [waiting?.map((a) => a.id).join()]);
}

// Whether the page gives its own notice of a new question. Push gives it where it is on (push.js), so this is
// only for a device where push is off, and only while the page is in the background, where the question is
// not in view. Nothing is shown twice.
export const noticeHere = ({ pushing, hidden, permission }) => !pushing && hidden && permission === 'granted';
