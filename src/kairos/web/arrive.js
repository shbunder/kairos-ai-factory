// Watches that the page's scripts arrive (KAI-399). A script lost on the way, as when the network changes under
// a load, is not asked for again by the browser, and the page would stay blank. So the page loads itself again
// once; when that does not help either, it says so, with a button. It never loads again by itself a second time.
// A plain script that imports nothing, and runs before the others: it must not depend on what can be lost.
(() => {
  const TRIED = 'kairos.lost';
  // The look the page will have, so that the sentence has it too: app.js, which sets it later, may never come.
  let look = 'device';
  try { look = JSON.parse(localStorage.getItem('kairos.look')).theme || look; } catch { /* nobody chose one here */ }
  document.documentElement.dataset.theme = look !== 'device' ? look : matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  const ours = (el) => el instanceof HTMLScriptElement && el.type === 'module';
  let said = false;
  const say = () => {
    if (said) return;
    said = true;
    const box = document.createElement('div');
    box.className = 'lost';
    box.setAttribute('role', 'alert');
    const words = document.createElement('p');
    words.textContent = 'A part of this page did not arrive, so it cannot be shown.';
    const again = document.createElement('button');
    again.className = 'btn main-act';
    again.textContent = 'Load the page again';
    again.addEventListener('click', () => location.reload());
    box.append(words, again);
    document.body.append(box);
  };
  const lost = () => {
    let first = false;
    try { first = !sessionStorage.getItem(TRIED); if (first) sessionStorage.setItem(TRIED, '1'); } catch { first = false; } // without a memory of the try, no try: else it could go on
    if (first) location.reload();
    else if (document.body) say();
    else addEventListener('DOMContentLoaded', say);
  };
  // A module whose own file or any file it imports does not arrive fires `error` on its script; one that ran
  // whole fires `load`. Neither goes up from the script, so they are caught on the way down.
  addEventListener('error', (e) => { if (ours(e.target)) lost(); }, true);
  addEventListener('load', (e) => { if (ours(e.target)) try { sessionStorage.removeItem(TRIED); } catch { /* nothing to forget */ } }, true);
})();
