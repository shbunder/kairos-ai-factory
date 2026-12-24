// Somebody else changed what you are changing: what it says now. Your own words stay in their box, under it.
import { html, Icon } from './lib.js';

export const MINE = 'Save mine instead';
export const LATE = 'It changed just now, so it is not saved yet. Your words are kept: look at it, then save again.';
// `now`: the parts that changed, each with its name and its new text. `gone`: it was removed.
export const Changed = ({ what, now = [], gone }) => html`<div class="changed" role="status">
  <p class="row"><${Icon} name="triangle-alert" size=${14} cls="c-bronze" /><span>${what} ${gone ? 'was removed' : 'changed'} while you were editing it. Your words are kept. <b>${MINE}</b> puts them in its place; <b>Cancel</b> drops them.</span></p>
  ${now.map(([name, text]) => html`<small>${name} is now</small><pre>${text || 'Empty'}</pre>`)}</div>`;
