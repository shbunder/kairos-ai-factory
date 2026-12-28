"""Handing out: where the owner switched it on, a free place goes to the ticket nearest to done. Which project
gets the place is the one furthest below its share of the pie (see `shares.py`), by what its sessions have
cost."""

from datetime import UTC, datetime

from kairos import needs, projects, shares, tickets
from kairos.errors import Refused
from kairos.floor import rules
from kairos.floor.board import _why_nobody
from kairos.floor.machines import machines
from kairos.floor.rules import FREE
from kairos.floor.scene import Reason, Scene
from kairos.floor.sessions import _start
from kairos.floor.shared import AT_WORK, apart
from kairos.floor.words import _role_for
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER

DAY = 86400.0
HALF_LIFE = 3 * DAY  # use is what sessions cost, and it halves for every three days since
LOOKBACK = 30 * DAY  # older use weighs less than a thousandth: it is not counted
TURNS = 10  # a project's usual cost is the mean of its last sessions that cost something
UNIT = 1.0  # what a session costs when nothing has cost anything yet: work under way still counts
# Until KAI-288, of 22 December 2026, a session's whole cost was added again each time it was resumed. One
# that began before this moment may stand far too high. It is the end of that day: the repair was installed
# after it was made, and at which hour is not known here.
COUNTED_ONCE = datetime(2026, 12, 23, tzinfo=UTC).timestamp()
CLEARLY = 10  # points below its share from which a project is told why it gets less


def _by_role(store: Store) -> dict[str, float]:
    """What a session of each role usually cost since costs are counted once: the mean over all projects."""
    rows = store.all(
        'SELECT role, AVG(cost) AS mean FROM sessions WHERE project IS NOT NULL AND costed = 1 AND cost > 0'
        ' AND started >= ? GROUP BY role',
        COUNTED_ONCE,
    )
    return {row['role']: row['mean'] for row in rows}


def _cost(row: Row, by_role: dict[str, float]) -> float:
    """What a session counts for. One from before costs were counted once cost at most what is kept, so it
    counts for no more than its role usually cost since. With no such session of its role yet, it counts as
    kept."""
    if row['started'] >= COUNTED_ONCE:
        return row['cost']
    return min(row['cost'], by_role.get(row['role'], row['cost']))


def _usual(store: Store, by_role: dict[str, float]) -> tuple[dict[str, float], float]:
    """What a session of each project usually costs, and what it is when a project has no such sessions yet:
    the
    mean over all projects, or a unit when nothing has cost anything."""
    rows = store.all(
        'SELECT project, role, cost, started FROM sessions WHERE project IS NOT NULL'
        " AND state IN ('ended', 'failed') AND cost > 0 ORDER BY updated DESC LIMIT 2000"
    )
    by: dict[str, list[float]] = {}
    for row in rows:
        if len(by.setdefault(row['project'], [])) < TURNS:
            by[row['project']].append(_cost(row, by_role))
    every = [cost for costs in by.values() for cost in costs]
    fallback = sum(every) / len(every) if every else UNIT
    return {p: sum(costs) / len(costs) for p, costs in by.items()}, fallback


def use(store: Store, at: float | None = None) -> dict[str, float]:
    """What each project has used of the Claude plan, in cost: each session's cost, halved for every three
    days
    since it was last updated. A session under way counts with its project's usual cost."""
    at = now() if at is None else at
    by_role = _by_role(store)
    usual, fallback = _usual(store, by_role)
    marks = ', '.join('?' * len(AT_WORK))
    rows = store.all(
        'SELECT project, role, cost, costed, started, updated, state FROM sessions WHERE project IS NOT NULL'  # noqa: S608 - only marks
        f' AND (updated > ? OR state IN ({marks}))',
        at - LOOKBACK,
        *AT_WORK,
    )
    out: dict[str, float] = {}
    for row in rows:
        project = row['project']
        weight = 0.5 ** (max(0.0, at - row['updated']) / HALF_LIFE)
        out[project] = out.get(project, 0.0)
        if row['costed']:
            out[project] += _cost(row, by_role) * weight
        elif row['state'] not in AT_WORK:  # no cost known (a place outside a machine): its usual cost counts
            out[project] += usual.get(project, fallback) * weight
        if row['state'] in AT_WORK:
            out[project] += usual.get(project, fallback)
    return out


def order(store: Store, at: float | None = None) -> list[str]:
    """The projects that may get a place, the one furthest below its share first: its share of the use, less
    the share of the pie it was given. Equal ones by name. A project at 0% is not in it: it starts nothing by
    itself."""
    given = shares.of(store)
    used = use(store, at)
    total = sum(used.get(p, 0.0) for p in given)

    def behind(p: str) -> float:
        return given[p] / shares.TOTAL - (used.get(p, 0.0) / total if total else 0.0)

    return sorted((p for p in given if given[p] > 0), key=lambda p: (-behind(p), p))


def _plan_low(store: Store) -> bool:
    """Whether the Claude plan of a machine that is on is running low: then reviews and landings of every
    project
    go before any new build (before the plan is nearly used up, which holds every start)."""
    at = now()
    return any(m['on'] and rules._full_line(m, at, rules.PLAN_LOW) for m in machines(store))


def hand_out(store: Store) -> list[str]:
    """One round: where the owner switched it on, a free place goes to a ticket, one ticket of each project a
    round, the project furthest below its share first (see `order`). When the plan runs low, the reviews and
    landings of every project go first. Every rule on starting holds as for anybody: `why_not` is asked, and
    only
    a ticket that is free starts. Says what it started, as project/key."""
    started: list[str] = []
    turns = order(store)
    for reviews in (True, False) if _plan_low(store) else (False,):
        for project in turns:
            if any(one.split('/')[0] == project for one in started):
                continue
            with apart(project):
                if projects.get(store, project)['settings']['coordinator'] and (
                    key := _hand_one(store, project, reviews)
                ):
                    started.append(f'{project}/{key}')
    return started


def _hand_one(store: Store, project: str, reviews: bool = False) -> str:
    """Starts the first ticket of the project that is free, and says which; '' when none is. With `reviews`,
    only
    a ticket that a review or a landing takes next: an agent other than a builder."""
    here = Scene(store, project)
    far = {state: n for n, state in enumerate(here.column)}
    builders = tickets.builder_roles(here.settings)
    rows = sorted(
        tickets.board(store, OWNER, project),
        key=lambda one: (-far.get(one['state'], -1), one['priority'], one['position']),
    )
    for ticket in rows:
        if reviews and _role_for(here.settings, ticket) in builders:
            continue
        why = _why_nobody(here, ticket)
        if why and why.rule == FREE:
            try:  # looked at just now, and started under the lock: a press may have taken it since
                _start(store, KAIROS, project, ticket['key'], '', '', '')
            except Refused:
                continue
            return str(ticket['key'])
    return ''


def report(store: Store, at: float | None = None) -> list[Row]:
    """For the owner's page: each project that is not archived, what it was given and what it got of the use,
    and
    one sentence on why, where it got clearly less. `got` is None while nothing has been used yet."""
    given = shares.of(store)
    used = use(store, at)
    total = sum(used.get(p, 0.0) for p in given)
    names = {row['id']: row['name'] for row in store.all('SELECT id, name FROM projects WHERE archived = 0')}
    out = []
    for p in sorted(given, key=lambda p: names.get(p, p)):
        got = 100 * used.get(p, 0.0) / total if total else None
        less = got is not None and given[p] - got >= CLEARLY
        out.append(
            {
                'id': p,
                'name': names.get(p, p),
                'given': given[p],
                'got': got,
                'why': _why_less(store, p) if less else None,
            }
        )
    return out


def _why_less(store: Store, project: str) -> str:
    """One sentence on what holds a project back, when it got clearly less than it was given."""
    waiting = _waiting(store, project)
    if not waiting:
        return 'It has no work waiting, so the others use its places.'
    if machine := _held_by_one(store, project, waiting):
        return f'Its other work waits for {machine}.'
    return 'Its work waits for places that are taken, or held back for now.'


def _waiting(store: Store, project: str) -> list[tuple[Row, Reason]]:
    """Each ticket that nobody works on yet, with the one reason it does not start."""
    here = Scene(store, project)
    out = []
    for row in tickets.board(store, OWNER, project):
        if why := _why_nobody(here, row):
            out.append((row, why))
    return out


def _held_by_one(store: Store, project: str, waiting: list[tuple[Row, Reason]]) -> str:
    """The one machine that holds back all the waiting work: each ticket needs words that only that machine
    has,
    and its place there is full or the machine is off. '' when any other thing holds it back."""
    settings = projects.get(store, project)['settings']
    every = machines(store)
    named = set()
    for row, why in waiting:
        words = needs.of(settings, row)
        if why.rule not in ('room', 'machine') or not words:
            return ''
        holders = [m for m in every if set(words) <= set(m['report'].get('has') or [])]
        if len(holders) != 1:
            return ''
        named.add(holders[0]['name'])
    return named.pop() if len(named) == 1 else ''
