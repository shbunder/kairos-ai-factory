// Addresses of pages that are part of another page now. They go on working, with all that stood behind them, such as
// the open chat. No imports: the tests read this file alone.
const NOW = { decisions: 'history/decisions', activity: 'history' };

// `rules`: whether they may see the settings of this project, where a branch without a ticket stands. For who may
// not, a branch stands with its ticket.
export function moved(address, rules) {
  const [, project, page, rest] = /^(\/p\/[^/?]+\/)([^/?]+)\/?(\?.*)?$/.exec(address) || [];
  if (page === 'branches') return project + (rules ? 'settings/branches' : 'board') + (rest || '');
  if (/^\/p\/[^/?]+\/settings\/schedule\/?(\?|$)/.test(address)) return address.replace('/settings/schedule', '/settings/jobs');
  return Object.hasOwn(NOW, page) ? project + NOW[page] + (rest || '') : null;
}
