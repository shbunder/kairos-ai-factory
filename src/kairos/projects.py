"""Projects: what the factory works on. The codebase itself holds nothing about the factory."""

import re
from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any

from kairos import needs, shares
from kairos.address import TOOK, bare, had_sign_in, is_plain, repo_key
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, now
from kairos.who import Who

# What may be said about a project that is there.
NEW: Shape = {'id': str, 'name': str, 'about': str, 'repo': str, 'settings': dict}
CHANGE: Shape = {
    'name': str, 'about': str, 'repo': str, 'archived': bool, 'settings': dict,
}  # fmt: skip
COLUMNS = ('backlog', 'active', 'closed')
ORCHESTRATOR = 'orchestrator'  # the one agent that works for the whole project: it says what goes first

DEFAULTS: Row = {
    'prefix': '',
    'states': [
        {'id': 'idea', 'title': 'Idea', 'column': 'backlog'},
        {'id': 'ready', 'title': 'Ready', 'column': 'backlog'},
        {'id': 'building', 'title': 'Building', 'column': 'active'},
        {'id': 'built', 'title': 'Built', 'column': 'active'},
        {'id': 'done', 'title': 'Done', 'column': 'closed'},
        {'id': 'dropped', 'title': 'Dropped', 'column': 'closed'},
    ],
    'at_most': {'building': 4},
    # The most Kairos starts: builder starts on one ticket (a wake-up counts too; a review or a landing does
    # not), and sessions in any 24 hours.
    'builder_starts_per_ticket': 6,
    'sessions_per_day': 20,
    # The owner's reserve on each window of the Claude plan, in percent: while less is left than this, nothing
    # starts by itself or by the orchestrator. It shrinks to nothing at the reset. 0 is off.
    'reserve': 0,
    # The main branch: the proven one. What counts as finished is compared with it, a finished ticket's
    # branch is removed only once all of it is there (KAI-208), and what sessions are told (`.claude`, the
    # memory) is read from it, never from `start` (KAI-320).
    'branch': 'main',
    # The project's branches, when it has more than one, such as ['next', 'main'], and the one of them new
    # tickets start from. A project with one branch lists none, and its tickets start from `branch`.
    'branches': [],
    'start': '',
    'setup': '',
    'check': '',
    'land': '',
    # Which coding agent does the work. Each machine says which ones it has.
    'agent': 'claude-code',
    # Who works here. The id is the role: its text is the document roles/<id>, or the factory's own.
    # `at_once`: 0 is as many as there is room for. `model`: which model it thinks with; none is what the
    # machine uses. `effort`: how hard it thinks, one of EFFORTS; none is the coding agent's own default.
    # `runs`: the coding agent it works with, if not the project's. `cloud`: it may also work in a place
    # outside a machine, such as Claude's cloud, and goes there first, while there is a place. Kairos picks
    # the machine by itself (see floor/place.py). The orchestrator has no tickets; all others are workers.
    'agents': [
        {'id': ORCHESTRATOR, 'name': 'Orchestrator', 'at_once': 0},
        {'id': 'builder', 'name': 'Builder', 'at_once': 0},
        {'id': 'reviewer', 'name': 'Reviewer', 'at_once': 0},
    ],
    'permission_mode': 'auto',
    # Which role works on a ticket that stands here. A state with no agent is kept as ''; one that is missing
    # from an old project gets the default below, see `get`.
    'workers': {'ready': 'builder', 'building': 'builder', 'built': 'reviewer'},
    # A state in progress with steps, each an agent, a command, a person or a wait: they run in order, and
    # when all succeed the ticket goes on; a failure goes back (floor/phases.py). A state with one command and
    # no steps is one command step. Only the owner sets it. A project that is added without them gets those
    # that match its states and workers, see `_first_phases`.
    'phases': {},
    # Whether a ticket that is done must be on the main branch, as the machines see it. Off: its tickets need
    # not land. A project with a command in its phases never has to (see `must_land`).
    'lands': True,
    # Kairos hands out the work by itself, and tells the orchestrator what needs it.
    'coordinator': False,
    # What the orchestrator, and a session the owner opened, may put on the schedule: so many lines in all,
    # that together cost at most so many dollars a day. 0 lines: only the owner changes the schedule.
    'schedule_lines': 0,
    'schedule_dollars': 0,
    # The needs of each area of the project, by its name: its tickets take them over (see kairos/needs.py).
    'areas': {},
    # The files the owner names, by path in the repository. A branch that changes one of them waits for the
    # owner's yes before it lands, and the yes counts for that commit only (floor/phases.py). Only the owner
    # sets it.
    'owner_files': [],
}

CEILINGS = {
    'builder_starts_per_ticket': 'Most builder starts on one ticket',
    'sessions_per_day': 'Most sessions in 24 hours',
}


def check_states(states: Any) -> None:
    if not isinstance(states, list) or not all(
        isinstance(s, dict)
        and all(isinstance(s.get(name), str) and s[name].strip() for name in ('id', 'title'))
        and s.get('column') in COLUMNS
        for s in states
    ):
        raise Refused(
            'Each state needs an id, a title and a column: backlog, active or closed. The id and the title'
            ' are text.'
        )
    if len({s['id'] for s in states}) != len(states):
        raise Refused('Two states have the same id.')
    if {s['column'] for s in states} != set(COLUMNS):
        raise Refused('A project needs at least one state in each column: backlog, active and closed.')


def an_address(repo: str) -> str:
    """As Kairos keeps it: without a password or token, because a machine has its own sign-in."""
    if repo != repo.strip():
        raise Refused('Take the spaces off the start and the end of the repository address, then save again.')
    if not is_plain(repo):
        raise Refused(
            'Write the repository address plainly: https://host/path, git@host:path, ssh://git@host/path or a'
            ' folder. It has no .., ?, #, %, backslash or space, a port is a number, and no password or token'
            ' stands in it.'
        )
    return bare(repo)


def _note_sign_in(store: Store, id: str, given: str) -> None:
    """Beside the change itself, so the owner surely hears it: see asks.tell_sign_ins."""
    if had_sign_in(given):
        store.put('marks', ('project', 'name'), project=id, name=TOOK, value=now())


def allowed(repo: str, patterns: Iterable[str]) -> bool:
    """Whether a machine that may work on these, like github.com/me/*, may work on this repository. Its
    runner keeps to it, and the hub tells by it beforehand."""
    key = repo_key(repo)
    return bool(key) and is_plain(repo) and any(fnmatchcase(key, one.lower()) for one in patterns)


def repo_line(repo: str) -> str:
    """The line to put in a machine's `repos` for this repository, as the settings page shows it: the short
    form that `allowed` compares with. Empty when no line can allow it: a `*`, `?` or `[` would be read as a
    pattern, and an address that is not plain is not compared at all."""
    line = repo_key(repo)
    if not line or re.search(r'[*?\[]', line) or not allowed(repo, [line]):
        return ''
    return line


def _check_kinds(given: Row) -> None:
    for name, called in CEILINGS.items():
        if type(given.get(name, 1)) is not int or given.get(name, 1) < 1:
            raise Refused(f'{called} ({name}) must be a whole number of 1 or more.')
    for name, value in given.items():
        if type(value) is not type(DEFAULTS[name]):
            raise Refused(f'The setting {name} is like {DEFAULTS[name]!r}.')
    if not 0 <= given.get('reserve', 0) <= 100:
        raise Refused('The setting reserve is a percentage from 0 to 100. 0 is off.')
    if not all(0 <= given.get(name, 0) <= 1000 for name in ('schedule_lines', 'schedule_dollars')):
        raise Refused('The settings schedule_lines and schedule_dollars are whole numbers from 0 to 1000.')
    numbers = given.get('at_most', {}).values()
    if any(type(number) is not int or number < 0 for number in numbers):
        raise Refused('The setting at_most holds whole numbers.')
    if 'areas' in given:
        needs.check_areas(given['areas'])
    if not all(isinstance(value, str) for value in given.get('workers', {}).values()):
        raise Refused('The setting workers holds names.')


# Kairos's own words for how hard an agent thinks. Each coding agent says which of them it takes, and gives
# them to its program in its own way.
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')


def _check_how_it_works(one: Row) -> None:
    if not isinstance(one.get('model', ''), str) or not re.fullmatch(
        r'[\w.:\[\]-]{0,60}', one.get('model', '')
    ):
        raise Refused('The model of an agent is one word, or nothing for what the machine uses.')
    if one.get('effort', '') not in ('', *EFFORTS):
        raise Refused(
            f"The effort of an agent is {', '.join(EFFORTS)}, or nothing for the agent's own default."
        )
    if not isinstance(one.get('runs', ''), str) or not re.fullmatch(r'[a-z0-9-]{0,40}', one.get('runs', '')):
        raise Refused("What an agent runs is the name of a coding agent, or nothing for the project's.")


KNOWN = {'id', 'name', 'at_once', 'model', 'effort', 'runs', 'cloud'}
GONE = {'shown', 'lead', 'about', 'colour', 'machine'}  # what an earlier version kept with an agent


def _check_agents(agents: list[Row]) -> None:
    if not all(
        isinstance(one, dict) and all(isinstance(one.get(k, ''), str) for k in ('id', 'name'))
        for one in agents
    ):
        raise Refused('The setting agents is a list, each with an id and a name, which are text.')
    ids = [one.get('id', '') for one in agents]
    if len(set(ids)) != len(ids) or ORCHESTRATOR not in ids:
        raise Refused('Each agent has an id of its own, and one of them is the orchestrator.')
    for one in agents:
        if set(one) - KNOWN:
            raise Refused(
                'An agent has an id, a name, how many it does at_once, a model, an effort, runs and cloud.'
            )
        _check_how_it_works(one)
        if not re.fullmatch(r'[a-z][a-z0-9-]{0,29}', one.get('id', '')):
            raise Refused('The id of an agent is small letters, digits and dashes, and starts with a letter.')
        if not one.get('name', '').strip():
            raise Refused('An agent needs a name.')
        if type(one.get('at_once', 0)) is not int or one.get('at_once', 0) < 0:
            raise Refused('How many an agent does at_once is a whole number; 0 is any.')
        if type(one.get('cloud', False)) is not bool:
            raise Refused("Whether an agent may also work in Claude's cloud is yes or no.")


def _check_workers(settings: Row) -> None:
    for state, agent in settings['workers'].items():
        if agent == ORCHESTRATOR:
            raise Refused(f'The orchestrator takes no tickets. Choose another agent for {state}.')


PHASE_KEYS = {'command', 'minutes', 'where', 'branch', 'to', 'back', 'one_at_a_time', 'needs', 'together'}
COMMAND_KEYS = PHASE_KEYS - {'back'}  # what one command step says of itself; `back` is the phase's
OLD_FLOW, STEPS_FLOW = (
    'old',
    'steps',
)  # what `flow` says: the rules before phases of steps, and phases of steps (KAI-335)
STEPS = 'steps'  # a phase's ordered steps: an agent, a command, a person or a wait, run top to bottom
STEP_KINDS = ('agent', 'command', 'person', 'wait')
THE_OWNER = '@owner'  # as crew.OWNER: whoever a step asks when it names nobody else
MOST_STEPS = 10
TOGETHER = 5  # the tickets that a command in a fresh copy takes together, when its owner set no number
MOST_TOGETHER = 20
WHERE = ('ticket', 'fresh')  # in the ticket's branch, or in a fresh copy of the branch named
BRANCH = re.compile(r'[A-Za-z0-9._/-]{1,100}')
LONGEST_COMMAND = 2000


def start_of(settings: Row) -> str:
    """The branch new tickets start from: `start`, or the main branch of a project with one branch."""
    return settings.get('start') or settings['branch']


def _check_branches(merged: Row) -> None:
    """The branches a project lists: none, or the main branch and the others, each named once, with the one
    new tickets start from among them."""
    listed, start, main = merged['branches'], merged['start'], merged['branch']
    if not all(type(name) is str and BRANCH.fullmatch(name) and '..' not in name for name in listed):
        raise Refused('Each branch of the project is the name of a branch, such as next.')
    if len(set(listed)) != len(listed):
        raise Refused('A branch of the project is listed twice.')
    if not listed:
        if start not in ('', main):
            raise Refused(f'New tickets start from a branch the project lists. List {start} and {main}.')
        return
    if main not in listed:
        raise Refused(f'The branches of the project hold its main branch, {main}.')
    if start and start not in listed:
        raise Refused(f'New tickets start from a branch the project lists, and {start} is not one.')


def phase_of(settings: Row, state: str) -> Row | None:
    """The phase of a state in progress, when it has one: its steps, or a single command (KAI-321)."""
    return (settings.get('phases') or {}).get(state) or None


def steps_of(spec: Row) -> list[Row]:
    """The steps of a phase, in order. A phase with a command and no `steps` is one command step (KAI-321).
    A step is `{'kind': 'agent'}`, a command with the fields of a single command, or `{'kind': 'person',
    'who': '@owner', 'look': False}`: it waits for the yes of `who`; `look`: on how it looks (KAI-378)."""
    if STEPS in spec:
        return list(spec[STEPS])
    return [{'kind': 'command', **{k: v for k, v in spec.items() if k != 'back'}}]


def step_at(settings: Row, ticket: Row) -> tuple[int, Row | None]:
    """The step the ticket is at in its phase, as it is kept on the ticket, and its place. None: no phase."""
    spec = phase_of(settings, ticket['state'])
    if spec is None:
        return 0, None
    kept, steps = ticket['phase_steps'] or {}, steps_of(spec)
    at = min(int(kept.get('at', 0)), len(steps) - 1) if kept.get('state') == ticket['state'] else 0
    return at, steps[at]


def look_after(settings: Row, ticket: Row) -> Row | None:
    """The step that asks a person how it looks, right after the agent this ticket is at, or comes to next:
    no other agent works in between, so that one hands in the pictures. None when there is none."""
    ids = [state['id'] for state in settings['states']]
    if ticket['state'] not in ids:
        return None
    at, agent = step_at(settings, ticket)[0], False
    for state in ids[ids.index(ticket['state']) :]:
        spec = phase_of(settings, state)
        for step in steps_of(spec)[at if state == ticket['state'] else 0 :] if spec else []:
            if step['kind'] == 'agent':
                if agent:
                    return None
                agent = True
            elif agent and step['kind'] == 'person' and step['look']:
                return step
    return None


def together_of(step: Row) -> int:
    """How many tickets one run of this command takes at the most (floor/phases.py). A command in the ticket's
    own branch is for that ticket only."""
    return step.get('together', TOGETHER) if step['where'] == 'fresh' else 1


def agent_phases(settings: Row) -> dict[str, Row]:
    """A phase for each state in progress that has an agent: that agent is its one step. A failure goes back
    to the state in progress with an agent before it; the first one goes back to itself, so its agent works it
    again."""
    out: dict[str, Row] = {}
    back = ''
    for state in settings['states']:
        id = state['id']
        if state['column'] == 'active' and settings['workers'].get(id):
            out[id] = {STEPS: [{'kind': 'agent'}], 'back': back or id}
            back = id
    return out


def _first_phases(settings: Row) -> dict[str, Row]:
    """The phases of a project whose owner has set none. A state whose ticket only the owner moves on or back
    has none: there the owner does it."""
    out = {}
    for state, spec in agent_phases(settings).items():
        try:
            _check_phases({**settings, 'phases': {state: spec}})
        except Refused:
            continue
        out[state] = spec
    return out


def _workers_now(workers: Row) -> Row:
    """A project with no agent for the state after building gets the reviewer, as a new one has. Nobody on
    purpose is '' and stays so."""
    return {'built': DEFAULTS['workers']['built'], **workers}


def must_land(settings: Row) -> bool:
    """Whether a done ticket must be on the main branch, as the machines see it. That is the rule of a project
    whose flow has no command of its own, unless its owner says its tickets need not land (KAI-321)."""
    return bool(settings['lands']) and not settings.get('phases')


def _check_phases(merged: Row) -> None:
    """A phase with a command is a state in progress with no agent. Where a command moves the ticket on, and
    where a failure sends it back, are states of this project; never one the owner alone moves tickets to."""
    states = merged['states']
    place = {s['id']: n for n, s in enumerate(states)}
    _check_looks(merged)
    for state, spec in (merged.get('phases') or {}).items():
        if state not in place or states[place[state]]['column'] != 'active':
            raise Refused(f'A command goes in a state in progress, and {state} is not one here.')
        _check_phase_spec(state, spec)
        _check_waits(merged, state, spec)
        kinds = {step['kind'] for step in steps_of(spec)}
        title = states[place[state]]['title']
        if 'agent' in kinds and not merged['workers'].get(state):
            raise Refused(f'A step of {title} is an agent, so {title} needs one: choose its agent.')
        if 'agent' not in kinds and merged['workers'].get(state):
            raise Refused(
                f'{title} has an agent: a phase has an agent or a command, not both.'
                ' Choose no agent for it first.'
            )
        ahead = place[state] + 1
        if ahead >= len(states) or states[ahead].get('owner'):
            raise Refused(f"After {state} a ticket goes to the next state, which must not be the owner's.")
        back = spec.get('back', '')
        # A phase of steps may send its ticket back to itself: its agent works it again, with the report.
        earlier = place[back] < place[state] or (STEPS in spec and back == state)
        if back not in place or not earlier or states[place[back]]['column'] != 'active':
            raise Refused(
                f'A command that fails sends the ticket back to a state in progress before {state}.'
            )
        if states[place[back]].get('owner'):
            title = states[place[back]]['title']
            raise Refused(f"A command that fails cannot send the ticket to {title}: it is the owner's.")


def _check_waits(merged: Row, state: str, spec: Row) -> None:
    """A step that waits until the ticket's work is on a branch names the main branch, or one the project
    lists."""
    known = {merged['branch'], *merged['branches']}
    for step in steps_of(spec):
        if step['kind'] == 'wait' and step['on'] not in known:
            raise Refused(
                f'A step of {state} waits until the work is on {step["on"]}, and the project does not list'
                ' that branch.'
            )


def _check_looks(merged: Row) -> None:
    """A question about a look shows pictures, and an agent makes them: one works before it in the flow."""
    agent = False
    for state in merged['states']:
        spec = (merged.get('phases') or {}).get(state['id'])
        for step in spec[STEPS] if isinstance(spec, dict) and type(spec.get(STEPS)) is list else []:
            kind = step.get('kind') if isinstance(step, dict) else ''
            agent = agent or kind == 'agent'
            if kind == 'person' and step.get('look') and not agent:
                raise Refused(
                    f'A step of {state["title"]} asks how it looks, and no agent works before it: that one'
                    ' hands in the pictures. Put an agent before it, or do not ask about the look.'
                )


def _check_wait(state: str, step: Row) -> None:
    if set(step) != {'kind', 'on'} or type(step['on']) is not str or not BRANCH.fullmatch(step['on']):
        raise Refused(f'A step of {state} that waits names one setting: the branch it waits for, on.')


def _check_person(state: str, step: Row) -> None:
    if set(step) != {'kind', 'who', 'look'}:
        raise Refused(f'A step of {state} that is a person has two settings: who, and look.')
    if type(step['who']) is not str or not re.fullmatch(r'@[a-z0-9]{1,40}', step['who']):
        raise Refused(f'Who a step of {state} asks is {THE_OWNER}, or @ and the id of a member.')
    if type(step['look']) is not bool:
        raise Refused(f'Whether a step of {state} is about how it looks is yes or no.')


def _asked_people(settings: Row) -> set[str]:
    """Whom the steps of the phases name, beside the owner."""
    steps = [step for spec in settings['phases'].values() for step in steps_of(spec)]
    return {step['who'] for step in steps if step['kind'] == 'person'} - {THE_OWNER}


def _check_asked(store: Store, id: str, before: Row, after: Row) -> None:
    """Whoever a step newly names is a member here. One who left since stays named: the owner can answer."""
    for who in sorted(_asked_people(after) - _asked_people(before)):
        if not store.one(
            'SELECT 1 FROM members m JOIN people p ON p.id = m.person WHERE m.project = ? AND m.person = ?'
            " AND m.role = 'member' AND p.ended IS NULL",
            id,
            who[1:],
        ):
            raise Refused(f'{who} is no member of this project, so no step can ask them.')


def _check_phase_spec(state: str, spec: Any) -> None:
    """The settings of a phase, as the owner gave them: its steps, or one command."""
    if isinstance(spec, dict) and STEPS in spec:
        return _check_steps(state, spec)
    if not isinstance(spec, dict) or set(spec) - PHASE_KEYS:
        raise Refused(
            "A phase's command has these settings only: command, minutes, where, branch, to, back,"
            ' one_at_a_time, needs and together.'
        )
    _check_command(state, {k: v for k, v in spec.items() if k != 'back'})


def _check_steps(state: str, spec: Row) -> None:
    """A phase of steps: an ordered list of agents, commands and people, and where a failure goes back."""
    if set(spec) - {STEPS, 'back'}:
        raise Refused(f'The phase of {state} has these settings only: steps and back.')
    steps = spec[STEPS]
    if type(steps) is not list or not 1 <= len(steps) <= MOST_STEPS:
        raise Refused(f'The phase of {state} has from 1 to {MOST_STEPS} steps, in order.')
    for step in steps:
        if not isinstance(step, dict) or step.get('kind') not in STEP_KINDS:
            raise Refused(f'A step of {state} is an agent, a command, a person or a wait.')
        if step['kind'] == 'agent':
            if set(step) != {'kind'}:
                raise Refused(f'A step that is an agent of {state} has no settings of its own.')
        elif step['kind'] == 'person':
            _check_person(state, step)
        elif step['kind'] == 'wait':
            _check_wait(state, step)
        elif set(step) - {'kind', *COMMAND_KEYS}:
            raise Refused(
                f'A command step of {state} has these settings only: {", ".join(sorted(COMMAND_KEYS))}.'
            )
        else:
            _check_command(state, {k: v for k, v in step.items() if k != 'kind'})


OWNER_FILE = re.compile(r'[A-Za-z0-9._][A-Za-z0-9._/-]{0,199}')  # a path in the repository, from its top
MOST_OWNER_FILES = 50


def _check_owner_files(names: Any) -> None:
    """The files the owner names: a list of paths in the repository, none of them outside it."""
    if type(names) is not list or len(names) > MOST_OWNER_FILES:
        raise Refused(f'The files the owner names are a list of at most {MOST_OWNER_FILES} paths.')
    for name in names:
        if type(name) is not str or not OWNER_FILE.fullmatch(name) or '..' in name.split('/'):
            raise Refused(f'{name!r} is not a path in the repository: write it from its top, as main has it.')
        if name.endswith('/'):
            raise Refused(f'{name!r} is a file: write the path of the file itself.')


def _check_command(state: str, spec: Row) -> None:
    """The settings of one command, as the owner gave them."""
    text = spec.get('command')
    if type(text) is not str or not text.strip() or len(text) > LONGEST_COMMAND:
        raise Refused(f'The command of {state} is text of 1 to {LONGEST_COMMAND} characters.')
    minutes = spec.get('minutes')
    if type(minutes) is not int or not 1 <= minutes <= 720:
        raise Refused(f'The time limit of the command of {state} is whole minutes, from 1 to 720.')
    where, branch, to = spec.get('where'), spec.get('branch', ''), spec.get('to', '')
    if where not in WHERE:
        raise Refused(
            f"The command of {state} runs in the ticket's branch (ticket), or in a fresh copy (fresh)."
        )
    if where == 'fresh' and not (type(branch) is str and BRANCH.fullmatch(branch)):
        raise Refused(f'The command of {state} runs in a fresh copy of a branch: name the branch.')
    if where == 'ticket' and branch:
        raise Refused(f"The command of {state} runs in the ticket's branch: it names no branch to run in.")
    if to and not (type(to) is str and BRANCH.fullmatch(to)):
        raise Refused(f'The branch that the command of {state} moves is the name of a branch, or nothing.')
    if type(spec.get('one_at_a_time')) is not bool:
        raise Refused(f'Whether one {state} runs at a time is yes or no.')
    _check_together(state, spec)
    # the machine must have these, in place of the ticket's needs: the same words (see needs.py)
    if 'needs' in spec:
        needs.check(spec['needs'])


def _check_together(state: str, spec: Row) -> None:
    """How many tickets one run of the command takes: only one that runs in a fresh copy takes more."""
    together = spec.get('together', 1)
    if type(together) is not int or not 1 <= together <= MOST_TOGETHER:
        raise Refused(
            f'How many tickets the command of {state} takes together is a whole number from 1 to'
            f' {MOST_TOGETHER}.'
        )
    if spec['where'] == 'ticket' and together > 1:
        raise Refused(
            f"The command of {state} runs in the ticket's branch, so it takes no tickets together: that needs"
            ' a fresh copy.'
        )


def _owners_rules(who: Who, before: Row, after: Row, new: bool = False) -> None:
    """How free sessions are is the owner's to say: no other key widens it."""
    rules = (
        'coordinator', 'permission_mode', 'builder_starts_per_ticket', 'sessions_per_day',
        'agents', 'agent', 'reserve', 'schedule_lines', 'schedule_dollars', 'phases', 'lands',
        'owner_files', 'branches', 'start',
    )  # fmt: skip
    for rule in rules:
        if before[rule] != after[rule]:
            who.only_owner(f'change {rule}')
    if new:  # a project that is added has no work at a limit yet: it may start stricter than the standard
        for state, most in before['at_most'].items():
            if after['at_most'].get(state, most + 1) > most:
                who.only_owner(f'set {state} above the standard at_most')
    elif before['at_most'] != after['at_most']:
        who.only_owner('change at_most')
    if {s['id'] for s in before['states'] if s.get('owner')} != {
        s['id'] for s in after['states'] if s.get('owner')
    }:
        who.only_owner('say which states only the owner moves tickets to')


def _settings(who: Who, given: Row, before: Row, new: bool = False, follow: bool = False) -> Row:
    """The settings as they are after this. `follow`: its phases are those that match its states and workers,
    and stay so; nobody set them, so it is no change of the owner's."""
    unknown = set(given) - set(DEFAULTS)
    if unknown:
        raise Refused(f'Unknown settings: {", ".join(sorted(unknown))}. Known: {", ".join(DEFAULTS)}.')
    _check_kinds(given)
    if 'owner_files' in given:
        _check_owner_files(given['owner_files'])
    merged = {**before, **given}
    check_states(merged['states'])
    _check_agents(merged['agents'])
    _check_branches(merged)
    _check_workers(merged)
    if follow:
        merged['workers'] = _workers_now(merged['workers'])
        merged['phases'] = _first_phases(merged)
    _check_phases(merged)
    if merged['permission_mode'] not in ('auto', 'acceptEdits', 'manual', 'plan', 'dontAsk'):
        raise Refused(
            'permission_mode is auto, acceptEdits, manual, plan or dontAsk. Kairos never skips them all.'
        )
    _owners_rules(who, before, {**merged, 'phases': before['phases']} if follow else merged, new)
    return merged


def create(
    store: Store, who: Who, id: str, name: str, about: str = '', repo: str = '', settings: Row | None = None
) -> Row:
    if who.bound:
        who.only_owner('add a project')
    if who.kind == 'machine' or who.project is not None:
        raise Refused('This key cannot add projects.', 403)
    if not re.fullmatch(r'[a-z][a-z0-9-]{1,39}', id):
        raise Refused('A project id is 2 to 40 small letters, digits and dashes, and starts with a letter.')
    if store.one('SELECT id FROM projects WHERE id = ?', id):
        raise Refused(f'There already is a project {id}.', 409)
    given, repo = repo, an_address(repo)
    if repo and (other := by_repo(store, repo)):
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    prefix = re.sub(r'[^A-Z]', '', name.upper())[:4] or id[:3].upper()
    given_settings = settings or {}
    chosen = _settings(
        who,
        given_settings,
        {**DEFAULTS, 'prefix': prefix},
        new=True,
        follow='phases' not in given_settings,
    )
    _check_asked(store, id, DEFAULTS, chosen)
    with store.change():
        # A project that is added starts on phases of steps; only one that was there before is changed over.
        store.add(
            'projects', id=id, name=name, about=about, repo=repo, settings=chosen, created=now(), flow='steps'
        )
        shares.give(store, id, shares.TOTAL / len(shares.of(store)))  # an equal part of the pie
        _note_sign_in(store, id, given)
        store.add(
            'activity', project=id, kind='project', text=f'{name} joined the factory', by=who.name, at=now()
        )
    store.tell('', 'projects')
    return get(store, id)


def set_area(store: Store, who: Who, id: str, area: str, words: list[str]) -> Row:
    """What the tickets of one area need, such as ['xcodebuild']; each ticket takes it over unless it has
    needs of its own. The owner sets it, and the orchestrator too, since it keeps the needs up to date.
    Nothing else of the settings changes here."""
    who.may_use(id)
    lead = store.one('SELECT role FROM sessions WHERE id = ?', who.session) if who.session else None
    if who.bound or not (who.owner or (lead and lead['role'] == ORCHESTRATOR)):
        raise Refused('Only the owner and the orchestrator set what an area needs.', 403)
    if type(area) is not str or not area.strip():
        raise Refused('An area is a name, such as ios.')
    needs.check_areas({area: words})
    settings = get(store, id)['settings']
    areas = {**(settings.get('areas') or {}), area: list(words)}
    with store.change():
        store.set('projects', {'id': id}, settings={**settings, 'areas': areas})
        one_machine_per_group(store, id, {**settings, 'areas': areas})
    store.tell('', 'projects')
    return get(store, id)


def one_machine_per_group(store: Store, id: str, settings: Row) -> None:
    """Refuses what leaves the tickets of one group needing different machines: one session builds a group, on
    one machine (KAI-319). A ticket's needs, its area and the needs of areas all change what it needs, so each
    of those changes asks here, with the settings as they would be. A closed group holds
    nothing: it is built."""
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    groups: dict[str, list[Row]] = {}
    for row in store.all("SELECT * FROM tickets WHERE project = ? AND group_of != ''", id):
        if row['state'] not in closed:
            groups.setdefault(row['group_of'], []).append(row)
    for lead, rows in groups.items():
        first = sorted(needs.of(settings, next((r for r in rows if r['key'] == lead), rows[0])))
        if differ := sorted(row['key'] for row in rows if sorted(needs.of(settings, row)) != first):
            raise Refused(
                f'{", ".join(differ)} would need other machines than {lead}, and one session builds their'
                f' group on one machine. Take {differ[0]} out of the group first, or give the whole group the'
                ' same needs.',
                409,
            )


def update(store: Store, who: Who, id: str, **changes: Any) -> Row:
    who.may_use(id)
    if who.bound:  # limits, commands, where work runs: all of it is the owner's
        who.only_owner("change a project's settings")
    if who.session is not None:
        raise Refused('A session does not change the rules it works under. The owner does.', 403)
    if changes.get('settings'):  # also not a session the owner opened by hand: it works under them too
        who.only_owner("change a project's settings")
    project = get(store, id)
    fields = {
        k: v for k, v in changes.items() if k in ('name', 'about', 'repo', 'archived') and v is not None
    }
    if changes.get('settings'):
        fields['settings'] = _settings(
            who, changes['settings'], project['settings'], follow=_follows(project, changes['settings'])
        )
        _states_in_use(store, id, fields['settings']['states'])
        _agents_in_use(store, id, fields['settings'])
        _check_asked(store, id, project['settings'], fields['settings'])
        one_machine_per_group(store, id, fields['settings'])
    if 'repo' in fields:
        who.only_owner('move a project to another repository')
        fields['repo'] = an_address(fields['repo'])
    if 'archived' in fields:
        who.only_owner('archive a project')
    if fields.get('repo') and (other := by_repo(store, fields['repo'])) and other['id'] != id:
        raise Refused(f'That repository already belongs to the project {other["id"]}.', 409)
    if fields:
        with store.change():
            _move_share(store, id, project, fields)
            store.set('projects', {'id': id}, **fields)
            _note_sign_in(store, id, changes.get('repo') or '')
            _note_main(store, who, id, project['settings'], fields.get('settings', project['settings']))
        store.tell('', 'projects')
    return get(store, id)


def _follows(project: Row, given: Row) -> bool:
    """Whether the phases of this project go along with a change of its states or workers: it is on phases of
    steps, they are still those that matched, and the change says no others. The page sends them all."""
    settings = project['settings']
    phases = settings['phases']
    if project['flow'] != STEPS_FLOW or given.get('phases', phases) != phases:
        return False
    return phases == _first_phases(settings)


def _move_share(store: Store, id: str, project: Row, fields: Row) -> None:
    """Archiving gives the project's part back to the others. Unarchiving gives it an equal part,
    as a new one has."""
    if 'archived' not in fields or fields['archived'] == bool(project['archived']):
        return
    if fields['archived']:
        shares.give(store, id, 0.0)
    else:
        shares.give(store, id, shares.TOTAL / (len(shares.of(store)) + 1))


def _note_main(store: Store, who: Who, id: str, before: Row, after: Row) -> None:
    """What counts as finished is measured against the main branch, so a change of it is in the history."""
    if before['branch'] != after['branch']:
        text = f'The main branch is now {after["branch"]}. It was {before["branch"]}'
        store.add('activity', project=id, kind='project', text=text, by=who.name, speaker=who.kind, at=now())
        store.tell(id, 'activity')


def _states_in_use(store: Store, id: str, states: list[Row]) -> None:
    used = {row['state'] for row in store.all('SELECT DISTINCT state FROM tickets WHERE project = ?', id)}
    if lost := used - {s['id'] for s in states}:
        raise Refused(f'Tickets still stand in: {", ".join(sorted(lost))}. Move them first.', 409)


def _agents_in_use(store: Store, id: str, settings: Row) -> None:
    """An agent that still has tickets stays, and stays a worker. `@`: people are not in this list."""
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    there = {one['id'] for one in settings['agents'] if one['id'] != ORCHESTRATOR}
    there |= {*settings['workers'].values()}
    for row in store.all('SELECT key, state, assignee FROM tickets WHERE project = ?', id):
        given = row['assignee']
        if given and not given.startswith('@') and given not in there and row['state'] not in closed:
            raise Refused(f'{row["key"]} is still for {given}. Give it to somebody else first.', 409)


def get(store: Store, id: str) -> Row:
    row = store.one('SELECT * FROM projects WHERE id = ?', id)
    if row is None:
        raise missing(f'The project {id}')
    # A setting that Kairos no longer has may still be kept with a project: it is left out. So are the places
    # the owner chose before Kairos picked them itself: `machine`, of the project and of each agent.
    kept = {k: v for k, v in dict(row['settings']).items() if k != 'machine'}
    # The name before builder starts: the number a project has stays as it is.
    if 'sessions_per_ticket' in kept:
        kept.setdefault('builder_starts_per_ticket', kept['sessions_per_ticket'])
    workers = _workers_now(kept.get('workers', DEFAULTS['workers']))
    settings = {**DEFAULTS, **kept, 'workers': workers}
    settings['agents'] = _agents_now(settings['agents'])
    return {**row, 'settings': {name: settings[name] for name in DEFAULTS}}


def _agents_now(agents: list[Any]) -> list[Any]:
    """The agents as Kairos has them today. An earlier version had more agents to talk to beside the
    orchestrator, marked `lead`: those are left out, with what it kept about them."""
    return [
        {k: v for k, v in one.items() if k not in GONE} if isinstance(one, dict) else one
        for one in agents
        if not (isinstance(one, dict) and one.get('lead') and one.get('id') != ORCHESTRATOR)
    ]


def by_repo(store: Store, url: str) -> Row | None:
    """The project this repository belongs to. What stands before an @ in the address (a password or a token)
    is taken off first, so nothing after this line sees it."""
    wanted = repo_key(bare(url))
    rows = store.all("SELECT id, repo FROM projects WHERE repo != ''") if wanted else []
    found = next((row['id'] for row in rows if repo_key(row['repo']) == wanted), None)
    return get(store, found) if found else None


def counted(n: int, what: str) -> str:
    """A number of things as people say it: 1 session, 2 sessions."""
    return f'{n} {what}{"" if n == 1 else "s"}'


def overview(store: Store, who: Who) -> list[Row]:
    """Every project this key may see, with how many tickets stand where and how many questions wait."""
    out = []
    # The place of each project in the order they were made, from 0: the page gives it a colour by that, and
    # keeps it, whatever is archived or renamed.
    made = {
        row['id']: n for n, row in enumerate(store.all('SELECT id FROM projects ORDER BY created, rowid'))
    }
    for row in store.all('SELECT * FROM projects WHERE archived = 0 ORDER BY name'):
        if not who.sees(row['id']):
            continue
        project = get(store, row['id'])
        column = {s['id']: s['column'] for s in project['settings']['states']}
        counts = dict.fromkeys(COLUMNS, 0)
        stands = {}
        for line in store.all(
            'SELECT state, COUNT(*) AS n FROM tickets WHERE project = ? GROUP BY state', row['id']
        ):
            counts[column.get(line['state'], 'backlog')] += line['n']
            stands[line['state']] = line['n']
        active = [
            {'id': s['id'], 'title': s['title'], 'n': stands[s['id']]}
            for s in project['settings']['states']
            if s['column'] == 'active' and stands.get(s['id'])
        ]
        waiting = store.one(
            # News that is only to be seen is no question.
            'SELECT COUNT(*) AS n FROM asks WHERE project = ? AND answered IS NULL AND options != ?',
            row['id'],
            '["Seen"]',
        )
        busy = store.one(
            'SELECT COUNT(*) AS n FROM sessions WHERE project = ?'
            " AND state IN ('queued', 'starting', 'working')",
            row['id'],
        )
        out.append(
            {
                **project,
                'number': made[row['id']],
                'counts': counts,
                'active': active,
                'asks': (waiting or {})['n'],
                'busy': (busy or {})['n'],
                'repo_line': repo_line(project['repo']),
            }
        )
    return out
