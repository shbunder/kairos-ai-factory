// What stands open on a page because somebody asked for it: a form, a dialog, the cards of the questions. It is kept
// outside the page it stands on, so that a button there and Kairos's field, from any page, open the same one.
import { useState, useEffect, go } from './lib.js';

const open = new Map(); // by name: how often it was opened from elsewhere, which then takes the keyboard there
const tells = new Set();
const tell = () => tells.forEach((one) => one());

// Whether `name` stands open, what opens and closes it, and how often `opens` opened it. It closes with its page.
export function useOpen(name) {
  const [, draw] = useState(0);
  useEffect(() => {
    const again = () => draw((n) => n + 1);
    tells.add(again);
    return () => { tells.delete(again); open.delete(name); };
  }, [name]);
  // It draws its own page too: a tap can come before the effect above has run, when `tells` does not hold it yet.
  const set = (on) => { if (on) open.set(name, open.get(name) || 0); else open.delete(name); draw((n) => n + 1); tell(); };
  return [open.has(name), set, open.get(name) || 0];
}

// Opens `name` on the page at `path`, or on this one. A page with something not saved may ask first whether it is
// left: then it opens once that page is there.
export function opens(name, path = location.pathname) {
  const there = () => location.pathname === path;
  const show = () => { open.set(name, (open.get(name) || 0) + 1); tell(); };
  if (!there()) go(path);
  if (there()) show();
  else addEventListener('popstate', () => { if (there()) show(); }, { once: true });
}
