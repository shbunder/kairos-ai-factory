"""The scene of one ticket or one schedule line: what is known there, and the places that hold it."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from kairos import crew, hearing, holds, projects, tickets
from kairos.errors import Refused
from kairos.floor.machines import machines, one_machine
from kairos.floor.shared import AT_WORK, DAY
from kairos.store import Row, Store, now
from kairos.who import Who


def _takes(place: Row, address: str) -> bool:
    """Whether this machine works on this repository, by what its runner.toml allows. That is known of a new
    repository too, before the machine ever heard of it. One with an older runner does not say what it
    allows: it gets the work, and refuses it itself."""
    allowed = place['report'].get('repos')
    return allowed is None or projects.allowed(address, allowed)


# How many sessions a place outside the machines takes at once, through all machines
# together, when the owner set no other number. Such a session takes no place of its machine.
OUTSIDE = 8
OUTSIDE_MARK = 'outside-places'  # the mark, of no project, that holds the owner's number
OUTSIDE_MOST = 100  # the most the owner may set


def outside_room(store: Store) -> int:
    """How many sessions a place outside the machines takes at once: the owner's number, else OUTSIDE."""
    row = store.one("SELECT value FROM marks WHERE project = '' AND name = ?", OUTSIDE_MARK)
    return int(row['value']) if row else OUTSIDE


def set_outside_room(store: Store, who: Who, places: Any) -> int:
    """The owner says how many sessions a place outside the machines takes at once. 0: none goes there."""
    who.only_owner('say how many sessions work outside the machines')
    if type(places) is not int or not 0 <= places <= OUTSIDE_MOST:
        raise Refused(f'The places outside the machines are a whole number from 0 to {OUTSIDE_MOST}.')
    with store.change():
        store.put('marks', ('project', 'name'), project='', name=OUTSIDE_MARK, value=places)
    store.tell('', 'machines')
    return places


def _outside_agents(machine: Row) -> set[str]:
    """The coding agents of this machine that work outside it, by what its runner says."""
    return {name for name, where in machine['report'].get('where', {}).items() if where.get('far')}


def outside_has(machine: Row, agent: str) -> set[str]:
    """The needs that the place outside this machine where `agent` works has, as its runner says. A runner
    that says none, as an older one, has none there."""
    return set((machine['report'].get('far_has') or {}).get(agent) or [])


def _room(store: Store, name: str) -> tuple[int, int, int, int]:
    """How many places a machine has, and how many sessions are at work there, held, and waiting. The
    orchestrator needs no place. A session outside the machine takes no place of it (see `_outside_used`)."""
    machine = one_machine(store, name)
    outside = _outside_agents(machine)
    rows = store.all(
        'SELECT state, agent, COUNT(*) AS n FROM sessions WHERE machine = ? AND ours = 1 AND lead_of IS NULL'
        ' GROUP BY state, agent',
        name,
    )
    count: dict[str, int] = {}
    for row in rows:
        if row['agent'] not in outside:
            count[row['state']] = count.get(row['state'], 0) + row['n']
    room = int(machine['report'].get('room') or 3)
    # A command runs in a place of its machine from the moment it is handed to it, until its outcome is in
    # (KAI-282): so a session that would take that place waits, as it waits for a session at work.
    commands = _commands_open(store, name)
    return (
        room,
        sum(count.get(s, 0) for s in AT_WORK) + commands,
        count.get('held', 0),
        count.get('waiting', 0),
    )


def _commands_open(store: Store, name: str) -> int:
    marks = ', '.join('?' * len(hearing.OFFERED + hearing.IN_HAND))
    row = store.one(
        f"SELECT COUNT(*) AS n FROM jobs WHERE machine = ? AND kind = 'command' AND state IN ({marks})",  # noqa: S608
        name,
        *hearing.OFFERED,
        *hearing.IN_HAND,
    )
    return (row or {})['n']


def _outside_used(store: Store, agent: str) -> int:
    """How many sessions of one place outside the machines are at work or held, through any machine."""
    marks = ', '.join('?' * (len(AT_WORK) + 1))
    row = store.one(
        'SELECT COUNT(*) AS n FROM sessions WHERE agent = ? AND ours = 1'  # noqa: S608 - only marks
        f' AND state IN ({marks})',
        agent,
        *AT_WORK,
        'held',
    )
    return (row or {})['n']


def _places_taken(store: Store, name: str) -> str:
    """Why this machine has no place for a new session; nothing when it has. One that waits for a person takes
    no place, but only as many as the machine has places wait for free: so it never has more than twice its
    number open. One that is held goes first."""
    room, at_work, held, waiting = _room(store, name)
    if at_work + held + max(0, waiting - room) < room:
        return ''
    count = ((at_work, 'at work'), (held, 'held until there is a place'), (waiting, 'waiting for a person'))
    return f'({projects.counted(room, "place")}: {", ".join(f"{n} {what}" for n, what in count if n)})'


def _agent_full(store: Store, project: str, settings: Row, role: str) -> str:
    """Why this agent takes no more work; nothing when it does. A session that waits for an answer does not
    count, as that can last for days (KAI-425). Once it is answered it counts again, and goes on whether there
    is room or not: this is asked only of a session that starts, or that wakes up after it was over."""
    one = crew.agent(settings, role)
    row = store.one(
        'SELECT COUNT(*) AS n FROM sessions s WHERE s.project = ? AND s.role = ? AND s.ours = 1'  # noqa: S608
        " AND s.state IN ('queued', 'starting', 'working', 'waiting', 'held')"
        f' AND NOT {tickets.WAITS_FOR_AN_ANSWER}',
        project,
        role,
    )
    busy = (row or {})['n']
    if not one['at_once'] or busy < one['at_once']:
        return ''
    return (
        f'{one["name"]} is at work on {busy}, and does at most {one["at_once"]} at once: the ticket can'
        ' start when one of those is over.'
    )


@dataclass(frozen=True)
class Reason:
    """Why no session starts on a ticket. `text`: for everybody who sees the project, so it tells nothing of
    another one. `more`: what else the owner reads. `starts`: whoever may hand out work can start one all the
    same: the board only says where it stands."""

    rule: str
    text: str
    more: str = ''
    starts: bool = False

    def told(self, who: Who) -> str:
        return f'{self.text} {self.more}' if self.more and not who.bound else self.text

    def shown(self, who: Who) -> Row:
        return {'rule': self.rule, 'text': self.told(who), 'starts': self.starts}


@dataclass(frozen=True)
class Wish:
    """A session somebody wants. `who`: Kairos, for what the board says and for a session on a schedule."""

    ticket: Row
    who: Who
    role: str
    machine: str = ''
    line: Row | None = None  # of the schedule of the project: then there is no ticket


NO_TICKET = {'key': '', 'area': '', 'state': ''}


class Scene:
    """What the rules on starting look at, as it is now. Each thing is read once, for all tickets of the
    project: so a long board is not slow. It is for one moment, and not kept."""

    def __init__(self, store: Store, project: str) -> None:
        self.store = store
        self.project = projects.get(store, project)
        self.id, self.settings = project, self.project['settings']
        self.column = {s['id']: s['column'] for s in self.settings['states']}
        self.title = {s['id']: s['title'] for s in self.settings['states']}
        self.first = next((id for id, column in self.column.items() if column == 'active'), '')
        self.last = next((id for id, column in reversed(self.column.items()) if column == 'backlog'), '')
        self._known: Row = {}

    def once(self, read: Callable[..., Any], *about: Any) -> Any:
        key = (read, about)
        if key not in self._known:
            self._known[key] = read(*about)
        return self._known[key]

    @cached_property
    def stands(self) -> tickets.Stands:
        return tickets.stands(self.store, self.id)

    @cached_property
    def machines(self) -> list[Row]:
        return machines(self.store)

    @cached_property
    def at_ceiling(self) -> dict[str, int]:
        return tickets.at_ceiling(self.store, self.id)

    @cached_property
    def asked(self) -> dict[str, list[int]]:
        """The tickets that an open question to the owner holds, with its numbers."""
        return holds.holding(self.store, self.id)

    @cached_property
    def day_full(self) -> str:
        return _day_full(self.store, self.id)

    def state_full(self, state: str) -> str:
        return tickets.state_full(self.store, self.id, self.settings, state)

    def agent_full(self, role: str) -> str:
        return _agent_full(self.store, self.id, self.settings, role)

    def places_taken(self, machine: str) -> str:
        return _places_taken(self.store, machine)

    @cached_property
    def outside_room(self) -> int:
        return outside_room(self.store)

    def outside_free(self, agent: str) -> int:
        """The places free in the place outside the machines where `agent` works."""
        return self.outside_room - self.once(_outside_used, self.store, agent)


def _day_full(store: Store, project: str) -> str:
    """Why nothing more starts in this project today; nothing when there is room."""
    most = projects.get(store, project)['settings']['sessions_per_day']
    row = store.one(
        "SELECT COUNT(*) AS n FROM sessions WHERE project = ? AND ours = 1 AND failed_for != 'missing'"
        ' AND started > ?',
        project,
        now() - DAY,
    )
    had = (row or {})['n']
    if had < most:
        return ''
    came = projects.counted(had, 'session')
    return f'This project had {came} in the last 24 hours, and at most {most} may start.'


def _ticket_full(store: Store, project: str, key: str) -> str:
    """The sentence that says why a ticket is at its most; '' when it is not."""
    had = tickets.at_ceiling(store, project).get(key)
    if not had:
        return ''
    one = tickets.get(store, project, key)
    came = projects.counted(had, 'builder start')
    if one['stopped']:
        return f'{key} had {came}, and the owner said Stop there.'
    most = tickets.allowed(projects.get(store, project)['settings'], one)
    return f'{key} had {came}, and at most {most} may start on one ticket.'
