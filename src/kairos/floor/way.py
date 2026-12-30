"""Where a ticket is on its way, and what holds one that waits to start, for the board (KAI-391).

The way runs through every step of the project's flow, in the order of its states: each step of a state's
phase, and one step for a state in progress that has no phase. A ticket in progress stands at one of them,
with a mark that says what it does there; a step ahead of it that it came back from, and has not passed since,
stands as such. A ticket that waits to start has the kind of what holds it, so that the board says each kind
once, above the tickets it holds. All of it is read, as the strip of a ticket is (floor/flow.py): nothing
here moves a ticket.
"""

from kairos import crew, hearing, projects
from kairos.floor import flow, groups, phases, results
from kairos.floor.machines import machines
from kairos.floor.rules import FREE
from kairos.store import Row, Store
from kairos.who import Who

# What a ticket does at its step. WORK: an agent or a command is at work on it now. YOU: it waits for the one
# who looks, the owner. STILL: it stands until the owner or the orchestrator starts it again. WAITS: anything
# else it waits for, which goes on by itself.
WORK, YOU, STILL, WAITS = 'work', 'you', 'still', 'waits'

# The kind of what holds a ticket that waits to start, by the rule of its reason (floor/rules.py, place.py).
# A rule that is not here makes it stand still: Kairos does not start it by itself.
HELD = {
    FREE: 'start',
    'question': 'you',
    'person': 'person',
    'room': 'machine',
    'machine': 'machine',
    'repo': 'machine',
    'again': 'machine',
    'plan': 'plan',
    'reserve': 'plan',
    'state_full': 'full',
    'agent_full': 'full',
    'day_full': 'full',
    'waits': 'ticket',
    'group': 'ticket',
    'before': 'ticket',
    'wants': 'ticket',
}
START = 'start'


def held(why: Row | None) -> str:
    """The kind of what holds a ticket that waits to start. One that nothing holds can start."""
    return HELD.get(why['rule'], STILL) if why else START


def steps(settings: Row) -> list[tuple[str, int, Row]]:
    """The steps of the way, in order: each with its state and its place in that state's phase."""
    out: list[tuple[str, int, Row]] = []
    for state in settings['states']:
        spec = projects.phase_of(settings, state['id'])
        if spec is not None:
            out += [(state['id'], n, step) for n, step in enumerate(projects.steps_of(spec))]
        elif state['column'] == 'active':
            out.append((state['id'], 0, {'kind': 'agent'}))
    return out


def ways(store: Store, who: Who, project: str, settings: Row, rows: list[Row]) -> dict[str, Row]:
    """The way of each ticket in progress, by its key. `rows`: the board's, each with its reason (`why`)."""
    active = {s['id'] for s in settings['states'] if s['column'] == 'active'}
    mine = [row for row in rows if row['state'] in active]
    if not mine:
        return {}
    order = steps(settings)
    place = {(state, n): i for i, (state, n, _) in enumerate(order)}
    moved = {
        one['ticket']: one['at']
        for one in store.all(
            "SELECT ticket, MAX(at) AS at FROM activity WHERE project = ? AND kind = 'move' GROUP BY ticket",
            project,
        )
    }
    on = {one['id'] for one in machines(store) if one['on']}
    # A session on a machine that is off is not at work: it is heard of again when its machine is back. One
    # without a machine runs on somebody's own computer.
    live = {
        one['id']: 'away' if one['machine'] and one['machine'] not in on else one['state']
        for one in store.all(
            'SELECT s.id, s.state, s.machine FROM sessions s JOIN tickets t ON t.session = s.id'
            ' WHERE t.project = ?',
            project,
        )
    }
    running = _running(store, project, {row['state'] for row in mine})
    out = {}
    for row in mine:
        strip = flow.of_ticket(store, project, row, settings, row['why'])
        at, since, back = _where(row, strip, place)
        out[row['key']] = {
            'at': at,
            'mark': _mark(store, who, project, row, order[at][2], live.get(row['session']), running),
            'back': back,
            'since': max(since, moved.get(row['key'], 0.0)) or row['updated'],
        }
    return out


def _where(row: Row, strip: Row, place: dict[tuple[str, int], int]) -> tuple[int, float, list[int]]:
    """The step the ticket is at, when the step before it there ended, and the steps ahead it came back from.
    A state without a phase is its one step."""
    phase = next((p for p in strip['phases'] if p['state'] == row['state']), None)
    if phase is None:
        return place[(row['state'], 0)], 0.0, []
    n = next((s['index'] for s in phase['steps'] if s['status'] == 'now'), len(phase['steps']) - 1)
    at = place[(row['state'], n)]
    since = max(
        (r['at'] for s in phase['steps'] if s['index'] < n for r in s['rounds']),
        default=0.0,
    )
    back = sorted(
        place[(p['state'], s['index'])]
        for p in strip['phases']
        for s in p['steps']
        if _failed_last(s['rounds']) and place[(p['state'], s['index'])] > at
    )
    return at, since, back


def _failed_last(rounds: list[Row]) -> bool:
    """Whether the last round that judged the ticket failed. A run that could not run judged nothing."""
    judged = [r['outcome'] for r in rounds if r['outcome'] in results.HANDED]
    return bool(judged) and judged[-1] == results.FAILED


def _mark(
    store: Store,
    who: Who,
    project: str,
    row: Row,
    step: Row,
    session: str | None,
    running: set[tuple[str, str]],
) -> str:
    """What the ticket does at its step: see WORK, YOU, STILL and WAITS."""
    if session:
        return _of_session(who, session)
    if step['kind'] == 'command' and (row['key'], row['state']) in running:
        return WORK
    progress = phases.progress_of(store, project, row['key'], row['state'])
    if progress['stuck'] == row['state']:
        return YOU if who.owner and phases.open_ask(store, progress['asked']) else STILL
    why = row['why']
    owners = (
        step['kind'] == 'person'
        and step.get('who') == crew.OWNER['id']
        and why
        and why['rule'] == phases.PHASE
    )
    if owners or (why and why['rule'] == 'question'):
        return YOU if who.owner else WAITS
    if row['at_ceiling'] or (why and why['rule'] != phases.PHASE and held(why) == STILL):
        return STILL
    return WAITS


def _of_session(who: Who, state: str) -> str:
    """A session at work on the ticket works, or waits for the owner's answer; held, or waiting for its
    machine, it goes on by itself."""
    if state in ('starting', 'working'):
        return WORK
    return YOU if state == 'waiting' and who.owner else WAITS


def _running(store: Store, project: str, states: set[str]) -> set[tuple[str, str]]:
    """The tickets whose command a machine has in hand now, each with its state. One that is over and waits
    to be judged does not run."""
    out = set()
    for state in states:
        for one in phases.open_commands(store, project, state):
            if one['state'] in hearing.IN_HAND and one['payload'].get('verdict') != 'pending':
                out |= {(key, state) for key in groups.keys_of(one['payload'])}
    return out
