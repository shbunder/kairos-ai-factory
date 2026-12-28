// Addresses of pages that are part of another page now. They go on working, with all that stood behind them, such as
// the open chat. No imports: the tests read this file alone.
const NOW = { decisions: 'history/decisions', activity: 'history' };

export function moved(address) {
  const [, project, page, rest] = /^(\/p\/[^/?]+\/)([^/?]+)\/?(\?.*)?$/.exec(address) || [];
  return Object.hasOwn(NOW, page) ? project + NOW[page] + (rest || '') : null;
}
