// What a session's state means on the page, from the states it has and the machines it works on. No imports: the
// tests read this file alone.

// The machine a session works on, when that machine is off. Nothing when the session has no machine, or it is on.
export const offMachine = (s, machines = []) => { const m = machines.find((one) => one.id === s.machine); return m && !m.on ? m : null; };

// With a place on its machine. One that waits for an answer, or for a place, is not at work. Nor is one on a machine
// that is off: its last word is not the work now, and the page says that the machine is off (see `offMachine`).
export const atWork = (s, machines = []) => ['queued', 'starting', 'working'].includes(s.state) && !offMachine(s, machines);

// The dot that shows a session's state: red when it is still live on a machine that is off.
export const dotOf = (s, machines = []) => (!['ended', 'failed'].includes(s.state) && offMachine(s, machines) ? 'off' : s.state);
