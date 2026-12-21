// Where a coding agent runs: on a machine, or in a place outside it that the machine's runner names. This file
// names no coding agent. What is outside a machine, and what that place is called, is what each machine reports
// in `report.where`: `{ agent: { far, place } }`. A runner that reports none has only places on the machine.

const among = (machines, machine) => (machine ? machines.filter((m) => m.id === machine) : machines);
const farAt = (machines, machine, agent) => !!agent && among(machines, machine).some((m) => m.report?.where?.[agent]?.far);

// The place outside the machine where this agent works: on that machine, or on any when the machine is ''.
export const placeOf = (machines, machine, agent) =>
  farAt(machines, machine, agent) ? among(machines, machine).map((m) => m.report?.where?.[agent]).find((w) => w?.far).place : '';

// The words for a machine: its name, and that it is off. One that is not offered now stays visible by its id.
export const machineName = (machines, machine) => {
  if (!machine) return 'Any that is on';
  const found = machines.find((m) => m.id === machine);
  return found ? `${found.name}${found.on ? '' : ' (off)'}` : `${machine} (not offered now)`;
};

// The programs that work on the machine itself: where there is a real choice between them, the page shows them.
export const worksWith = (machines, machine) => [
  ...new Set(among(machines, machine).flatMap((m) => (m.report?.agents || []).filter((a) => !farAt(machines, m.id, a)))),
];

// What a choice of "Runs on" says: the place when the agent works outside the machine, else the machine's name.
// A saved program that the machine does not offer now is said so, and is not lost.
export const labelOf = (machines, machine, agent, asProject) => {
  const place = placeOf(machines, machine, agent);
  if (place) return `${place}, through ${machine ? machineName(machines, machine) : 'any that is on'}`;
  const words = machine ? machineName(machines, machine) : asProject ? 'Any that is on' : 'As the project';
  const gone = !!agent && !worksWith(machines, machine).includes(agent);
  return gone ? `${words}, with a program that is not offered now` : words;
};

// The value of the select of "Runs on": the machine, or both when the agent works outside it, or is a saved
// program that the machine does not offer now.
export const valueOf = (machines, machine, agent) => {
  const outside = !!agent && (placeOf(machines, machine, agent) !== '' || !worksWith(machines, machine).includes(agent));
  return outside ? `${machine}|${agent}` : machine || '';
};

// What an empty choice of a session on the Horae comes to: the machine of its agent, else the project's, else the
// first that is on. A session on the Horae offers machines only: it needs the factory's tools (see floor.py).
export const horaeDefault = (machines, settings, role) => {
  const agent = (settings.agents || []).find((a) => a.id === role);
  if (agent?.machine) return `As its agent's: ${machineName(machines, agent.machine)}`;
  if (settings.machine) return `As the project's: ${machineName(machines, settings.machine)}`;
  return 'The first that is on, and takes the project';
};

// The choices of "Runs on". A place outside a machine is offered to a worker only: the orchestrator needs the
// factory's tools, which such a place does not have, so `lead` gets the machines alone. The empty choice says what
// it comes to: `projectWords` (the project's own choice) for an agent, else the words of the whole project.
export function runsOn(machines, { project, lead, projectWords = '' }) {
  const empty = project ? labelOf(machines, '', '', true) : projectWords ? `As the project: ${projectWords}` : 'As the project';
  const out = [{ value: '', machine: '', agent: null, label: empty }];
  for (const m of machines) {
    out.push({ value: m.id, machine: m.id, agent: null, label: machineName(machines, m.id) });
    if (lead) continue;
    for (const [agent, w] of Object.entries(m.report?.where || {})) {
      if (w.far) out.push({ value: `${m.id}|${agent}`, machine: m.id, agent, label: labelOf(machines, m.id, agent, project) });
    }
  }
  if (project && !lead) {
    const agents = new Set(machines.flatMap((m) => Object.keys(m.report?.where || {})));
    for (const agent of agents) {
      if (placeOf(machines, '', agent)) out.push({ value: `|${agent}`, machine: '', agent, label: labelOf(machines, '', agent, project) });
    }
  }
  return out;
}

// The fields a choice sets: the machine, and the agent when the choice is a place outside a machine. A choice of
// a machine alone keeps the agent, unless the agent works outside the machine it was on: then an agent takes none
// (the project's own), and the project takes a program of the new machine that works on it.
export function chosen(machines, option, current, project) {
  if (option.agent !== null) return { machine: option.machine, agent: option.agent };
  if (!placeOf(machines, current.machine, current.agent)) return { machine: option.machine, agent: current.agent };
  if (!project) return { machine: option.machine, agent: '' };
  return { machine: option.machine, agent: worksWith(machines, option.machine)[0] || current.agent };
}

// A place outside the machine is said in one sentence, wherever it is chosen.
export const farNote = (machines, machine, agent) => {
  const place = placeOf(machines, machine, agent);
  if (!place) return '';
  const on = machine ? machineName(machines, machine).replace(' (off)', '') : 'a machine that is on';
  return `${place} takes a place on ${on} and has none of the factory's tools.`;
};
