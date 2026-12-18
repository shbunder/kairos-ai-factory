import { html } from './lib.js';

// Talos, the bronze guard who walked around Crete, as a bust: his eyes say how things are.
// His crest is the dial of a clock. The mark at the top is the right moment, and glows as his eyes do.
export const Talos = ({ mood, working }) => html`<svg class="talos ${mood} ${working ? 'working' : ''}" width="116" height="132" viewBox="0 0 116 132" role="img" aria-label="Talos, the bronze guard">
  <defs><linearGradient id="metal" x1="0" y1="0" x2="1" y2=".9"><stop offset="0" stop-color="oklch(84% .085 76)" /><stop offset=".45" stop-color="oklch(64% .095 62)" /><stop offset="1" stop-color="oklch(40% .065 50)" /></linearGradient>
    <linearGradient id="crest" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="oklch(64% .140 33)" /><stop offset="1" stop-color="oklch(44% .110 30)" /></linearGradient></defs>
  <path fill="url(#crest)" d="M20 34C22 13 38 3 58 3s36 10 38 31l-9-3C83 19 72 13.500 58 13.500S33 19 29 31z" /><g stroke="oklch(34% .080 30)" stroke-width="1.6" stroke-linecap="round" fill="none"><path d="M30.20 26.95L25.96 24.50M35.30 20.30L31.84 16.84M41.95 15.20L39.50 10.96M49.69 11.99L48.42 7.26M66.31 11.99L67.58 7.26M74.05 15.20L76.50 10.96M80.70 20.30L84.16 16.84M85.80 26.95L90.04 24.50" /></g>
  <path class="moment" d="M58 12L58 1.3" stroke-width="2.2" stroke-linecap="round" />
  <path fill="url(#metal)" d="M58 16c22 0 35 14 35 37v31c0 10-8 19-22 26l-6 2.500V70H51v42.500L45 110c-14-7-22-16-22-26V53c0-23 13-37 35-37z" />
  <path fill="oklch(13% .012 215)" d="M30 55c5-5.500 17-4.500 22.500 4.500V68C39 69 32 64 30 55zm56 0c-5-5.500-17-4.500-22.500 4.500V68C77 69 84 64 86 55zM52.500 71.500h11V113l-5.500 2-5.500-2z" />
  <path fill="oklch(92% .050 85 / .55)" d="M56.800 17h2.400l1.300 41-2.500 10-2.500-10z" /><path fill="none" stroke="oklch(32% .050 50 / .8)" stroke-width="1.400" d="M27 47.500c9-6 20-5.500 27 2M89 47.500c-9-6-20-5.500-27 2" />
  <path fill="none" stroke="oklch(30% .050 50 / .75)" stroke-width="1.500" d="M28 84h16v12h-9v-6h4.500M88 84H72v12h9v-6h-4.500" /><g fill="oklch(30% .050 50 / .8)"><circle cx="29" cy="74" r="1.300" /><circle cx="87" cy="74" r="1.300" /><circle cx="58" cy="22" r="1.300" /></g>
  <g class="eyes"><path d="M35.500 57.500c5-1.800 10.500.2 13.500 5-6.500.6-11.500-.8-13.500-5zm45 0c-5-1.800-10.500.2-13.500 5 6.500.6 11.500-.8 13.500-5z" /></g>
  <path fill="oklch(25% .010 215)" d="M33 118c8 5 16 7 25 7s17-2 25-7l7 14H26z" /></svg>`;
