// Where a session runs: on a machine, or in a place outside it that the machine's runner names. Kairos picks the
// machine by itself and says why on each ticket, so the page names no choice of a place. What is outside a
// machine, and what that place is called, is what each machine reports in `report.where`: `{ agent: { far, place } }`.
// A runner that reports none has only places on the machine.

// The coding agents that some machine offers: the programs a project or a worker may name.
export const programs = (machines) => [...new Set(machines.flatMap((m) => m.report?.agents || []))];

// What the machines say this coding agent offers to choose: its models, as [id, name], and its efforts.
export const offersOf = (machines, agent) => {
  const told = machines.map((m) => m.report?.offers?.[agent]).filter(Boolean);
  return { models: [...new Map(told.flatMap((o) => o.models.map((m) => [m.id, m.name])))], efforts: [...new Set(told.flatMap((o) => o.efforts))] };
};

// The places outside a machine whose coding agent takes no effort, by the name the machines give them.
export const noEffortIn = (machines) => [...new Set(machines.flatMap((m) => Object.entries(m.report?.where || {})
  .filter(([agent, w]) => w.far && m.report.offers?.[agent]?.efforts.length === 0).map(([, w]) => w.place)))];

// The place outside the machine where this agent works, on that machine, or on any when the machine is ''.
const placeOf = (machines, machine, agent) => {
  const among = machine ? machines.filter((m) => m.id === machine) : machines;
  return among.map((m) => m.report?.where?.[agent]).find((w) => w?.far)?.place || '';
};

// The words for a machine: its name, and that it is off. One that is not offered now stays visible by its id.
export const machineName = (machines, machine) => {
  const found = machines.find((m) => m.id === machine);
  return found ? `${found.name}${found.on ? '' : ' (off)'}` : `${machine} (not offered now)`;
};

// Where a session runs, in words: the place when the agent works outside the machine, else the machine's name.
export const labelOf = (machines, machine, agent) => {
  const place = placeOf(machines, machine, agent);
  if (place) return `${place}, through ${machine ? machineName(machines, machine) : 'any that is on'}`;
  return machine ? machineName(machines, machine) : 'Any that is on';
};

// What an empty choice of a session on the Horae comes to. A session on the Horae offers machines only: it needs
// the factory's tools, so it never runs in a place outside its machine.
export const HORAE_DEFAULT = 'Kairos picks one that is on and takes the project';

// The first page's words for the sessions at work in a place outside their machine, now: '' when none is. Each
// place is named once, as the session shows it, without the machine it goes through. `room`: how many the owner
// lets work there at once, said beside the count when it is known.
export const outsideWords = (sessions, room) => {
  const outside = sessions.filter((s) => s.place);
  if (!outside.length) return '';
  const where = [...new Set(outside.map((s) => s.place.replace(/, through .*$/, '')))].join(', ');
  const most = Number.isInteger(room) ? `, of ${room} at once` : '';
  return `${outside.length} ${outside.length === 1 ? 'session is' : 'sessions are'} in ${where}${most}. `;
};

// The places outside the machines that some machine that is on offers, each named once.
export const outsidePlaces = (machines) => [...new Set(machines.filter((m) => m.on).flatMap((m) => Object.values(m.report?.where || {}).filter((w) => w.far).map((w) => w.place)))];
