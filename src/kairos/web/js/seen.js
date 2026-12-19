// Where a session is seen: in plain words, why one has no link to the Claude app. It uses nothing else, so a test can run it.

// How it was last started counts, not what the settings say now: they can change while it runs.
const HIDDEN = {
  agent: (s) => `Not in the Claude app, but followed here: the project settings said so for ${s.who.name} when this session last started. They can be changed; that counts from the next time a session starts or is woken up.`,
  machine: () => 'Not in the Claude app, but followed here: its machine had show = false in runner.toml when this session last started.',
  window: () => 'Not in the Claude app, but followed here: its machine had no tmux when this session last started.',
};

export function whyNoLink(s, machines) {
  const m = machines.find((x) => x.id === s.machine);
  if (!s.ours) return `Opened by hand, so Kairos does not know its address. With Remote Control on, the Claude app lists it${s.name ? ` as ${s.name}` : ' by its folder'}.`;
  if (s.schedule) return 'Not in the Claude app, but followed here: a session on a schedule always runs hidden, because only then does Claude Code keep to an amount.';
  if (HIDDEN[s.hidden]) return HIDDEN[s.hidden](s);
  if (m?.report.shows === false) return 'Not in the Claude app: this machine has no tmux, so its sessions run hidden.';
  return ['ended', 'failed'].includes(s.state) ? 'It never said where the Claude app shows it.' : 'It has not said yet where the Claude app shows it.';
}

// A lead whose program was closed: to spare memory, or it ended. Nothing said in the app wakes it. Empty for any other.
export function putAway(s, machines) {
  const m = machines.find((x) => x.id === s.machine);
  if (s.lead_of === null || !s.address || s.state !== 'idle' || !m?.on || !m.report.open || m.report.open.includes(s.id)) return '';
  return 'Its program is closed for now, so the Claude app does not reach it. Write to it here and it wakes up, with all it knew.';
}

// What a machine does with the sessions started on it.
export function whatShows(report) {
  if (report.hides) return 'Sessions started here do not show in the Claude app: runner.toml on this machine says show = false.';
  if (!report.shows) return 'Sessions started here do not show in the Claude app. For that, install tmux on this machine.';
  const stay = report.bears ? ` Of the leads, ${report.bears === 1 ? 'one stays' : `up to ${report.bears} stay`} open here to answer there.` : '';
  return `Sessions started here show in the Claude app, but only of agents that are set to it in the project settings.${stay}`;
}
