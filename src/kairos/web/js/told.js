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
