"""Tickets: what must be done, where it stands, and who has it.

The moves, the writes and the claims are in tickets_move, tickets_write and tickets_claim.
"""

import re
from dataclasses import dataclass

from kairos import clock, crew, landed, needs, projects
from kairos.errors import Refused, missing
from kairos.given import Shape
from kairos.store import Row, Store, now
from kairos.who import Who

TYPES = ('story', 'bug', 'finding', 'task')


EDITABLE: Shape = {
    'title': str, 'body': str, 'done_when': str, 'type': str, 'milestone': str, 'area': str, 'priority': int,
    'blocked_by': [str], 'branch': str, 'assignee': str, 'needs': [str], 'look': bool,
}  # fmt: skip


# What a request may say about a ticket. `add` and `edit` have switches beside these, for Kairos itself.
NEW: Shape = {'key': str, 'state': str, **EDITABLE}


CHANGE: Shape = {'version': int, **EDITABLE}


_KEY = re.compile(r'[A-Za-z][A-Za-z0-9]*(-[A-Za-z0-9]+)+')


LATELY = (
    60.0  # seconds: a machine that reported longer ago has not reported lately (floor/shared.py ON: the same)
)


REVIEW = 2000  # signs of what a review asked for, kept with the ticket it sent back


class Unproven(Refused):
    """A session says a ticket is finished and the machines see otherwise."""

    def __init__(self, key: str, why: str) -> None:
        super().__init__(f'{key} does not close: {why}', 409)
        self.why = why


def note(
    store: Store,
    project: str,
    ticket: str | None,
    kind: str,
    text: str,
    who: Who,
    words: str = '',
    ask: str | None = None,
    **names: str,
) -> int:
    """`text`: as people read it. The orchestrator is told the parts instead: `words`, what `who` typed
    themselves, and `names`, what somebody may have chosen, by its label in spoken.py. `ask`: the question
    this is, or answers. Answers the id of the line."""
    id = store.add(
        'activity', project=project, ticket=ticket, kind=kind, text=text, by=who.name, speaker=who.kind,
        invited=who.roles.get(project, ''), words=words, ask=ask, names=names, at=now(),
    )  # fmt: skip
    store.tell(project, 'activity')
    return id


def is_key(key: str | None) -> bool:
    return bool(key and _KEY.fullmatch(key))


def get(store: Store, project: str, key: str) -> Row:
    row = store.one('SELECT * FROM tickets WHERE project = ? AND key = ?', project, key)
    if row is None:
        raise missing(f'The ticket {key}')
    return row


def of_session(store: Store, project: str, session: str | None) -> str | None:
    """The ticket in this project that a session works on, or worked on last."""
    one = store.one('SELECT ticket FROM sessions WHERE id = ? AND project = ?', session, project)
    return one['ticket'] if one else None


def full(store: Store, who: Who, project: str, key: str) -> Row:
    who.may_use(project)
    ticket = get(store, project, key)
    ticket['activity'] = store.all(
        'SELECT * FROM activity WHERE project = ? AND ticket = ? ORDER BY id DESC LIMIT 100', project, key
    )
    rows = store.all(
        'SELECT * FROM sessions WHERE (project = ? AND ticket = ?)'
        ' OR EXISTS (SELECT 1 FROM json_each(earlier) WHERE value = ?) ORDER BY started DESC',
        project,
        key,
        f'{project}/{key}',
    )
    ticket['sessions'] = [crew.shown(store, crew.as_seen(who, row)) for row in rows]
    ticket['results'] = store.all(
        'SELECT * FROM results WHERE project = ? AND ticket = ? ORDER BY at DESC, rowid DESC', project, key
    )
    live = next((row for row in rows if row['id'] == ticket['session']), None)
    ticket['has'] = crew.has(store, projects.get(store, project)['settings'], ticket, live)
    ticket['time'] = clock.of_ticket(store, project, key)
    ticket['waits_for'] = open_blockers(store, project, ticket)
    ticket['at_ceiling'] = held_back(store, project).get(key, 0)
    return ticket


@dataclass(frozen=True)
class Stands:
    """Where every ticket of a project stands, read once: whoever looks at many tickets passes it on."""

    settings: Row
    state: dict[str, str]

    def closed(self) -> set[str]:
        done = {s['id'] for s in self.settings['states'] if s['column'] == 'closed'}
        return {key for key, state in self.state.items() if state in done}


def stands(store: Store, project: str) -> Stands:
    rows = store.all('SELECT key, state FROM tickets WHERE project = ?', project)
    return Stands(projects.get(store, project)['settings'], {row['key']: row['state'] for row in rows})


def board(store: Store, who: Who, project: str) -> list[Row]:
    """Every ticket, without its long text."""
    who.may_use(project)
    here = stands(store, project)
    settings = here.settings
    rows = store.all(
        'SELECT project, key, title, type, state, milestone, area, priority, blocked_by, session, branch,'
        ' assignee, unproven, position, version, updated, stopped, needs, look, phase_steps, group_of'
        ' FROM tickets WHERE project = ?'
        ' ORDER BY position, key',
        project,
    )
    full = held_back(store, project)
    live = {
        one['id']: one
        for one in store.all(
            'SELECT s.* FROM sessions s JOIN tickets t ON t.session = s.id WHERE t.project = ?', project
        )
    }
    return [
        {
            **{name: value for name, value in row.items() if name != 'phase_steps'},
            'step': _step(row),
            'waits_for': open_blockers(store, project, row, here=here),
            'at_ceiling': full.get(row['key'], 0),
            'has': crew.has(store, settings, row, live.get(row['session'])),
        }
        for row in rows
    ]


def _step(row: Row) -> int:
    """Which step of its state's phase the ticket is at, from 0. What was kept for another state counts
    for nothing."""
    kept = row['phase_steps'] or {}
    return int(kept.get('at', 0)) if kept.get('state') == row['state'] else 0


def builder_roles(settings: Row) -> set[str]:
    """The agents that build: the ones that work on a ticket that is ready or being built, and the
    fallback where the project names no agent for ready. Only their starts count against the most builder
    starts on one ticket; a review or a landing never does."""
    roles = {settings['workers'].get(state, '') for state in ('ready', 'building')} - {''}
    if not roles or crew.ready_without_agent(settings):
        roles.add(crew.FALLBACK)
    return roles


def begun(store: Store, project: str, roles: set[str]) -> dict[str, int]:
    """Per ticket, how many builder starts it had: each session of a builder, and each wake-up of one. A
    session that ended because its machine lacked a program (failed_for 'missing') is no start that counts."""
    marks = ', '.join('?' * len(roles))
    rows = store.all(
        'SELECT ticket, SUM(1 + wakes) AS n FROM sessions WHERE project = ? AND ours = 1'  # noqa: S608 - marks
        f" AND ticket IS NOT NULL AND failed_for != 'missing' AND role IN ({marks}) GROUP BY ticket",
        project,
        *sorted(roles),
    )
    return {row['ticket']: row['n'] for row in rows}


def allowed(settings: Row, ticket: Row) -> int:
    """How many builder starts this ticket may have: the project's most, and what the owner said Go on for."""
    return settings['builder_starts_per_ticket'] + ticket['room']


def builder_next(settings: Row, ticket: Row) -> bool:
    """Whether a builder is the one that starts on this ticket next, by itself: not one a person has, and not
    a review. A ticket that waits for a review is not held back by its builder starts."""
    if crew.is_person(ticket['assignee']):
        return False
    role = ticket['assignee'] or crew.by_state(settings, ticket)
    if not role:  # the fallback starts on it by itself in ready alone: anywhere else nobody is next
        return ticket['state'] == crew.ready_without_agent(settings)
    return role in builder_roles(settings)


def at_ceiling(store: Store, project: str) -> dict[str, int]:
    """The open tickets that need a builder and had as many builder starts as they may have, and how many.
    The rules of a start, a wake-up and a takeover read this, whether a session works on the ticket or not."""
    settings = projects.get(store, project)['settings']
    counts = begun(store, project, builder_roles(settings))
    closed = closed_keys(store, project)
    rows = store.all('SELECT key, room, state, assignee FROM tickets WHERE project = ?', project)
    return {
        row['key']: counts[row['key']]
        for row in rows
        if row['key'] in counts
        and row['key'] not in closed
        and builder_next(settings, row)
        and counts[row['key']] >= allowed(settings, row)
    }


def held_back(store: Store, project: str) -> dict[str, int]:
    """The tickets at their most that nothing works on now: the one condition the card, the ticket and the
    owner's question read. While a builder is still at work on the ticket, nothing is held back yet."""
    has = store.all('SELECT key FROM tickets WHERE project = ? AND session IS NOT NULL', project)
    busy = {row['key'] for row in has}
    # A builder at work on the first ticket of a group works on all of them (KAI-319).
    grouped = store.all("SELECT key, group_of FROM tickets WHERE project = ? AND group_of != ''", project)
    busy |= {row['key'] for row in grouped if row['group_of'] in busy}
    return {key: n for key, n in at_ceiling(store, project).items() if key not in busy}


def closed_keys(store: Store, project: str) -> set[str]:
    return stands(store, project).closed()


def open_blockers(store: Store, project: str, ticket: Row, here: Stands | None = None) -> list[str]:
    """What it waits for: the tickets that block it and are not closed. The one place that says so: the
    board, starting a session and taking a ticket all ask here. The first ticket of a group waits for what
    each ticket of the group waits for, outside the group: they are built and landed as one (KAI-319). In a
    project that lists its branches, a ticket also no longer holds up another once its work is on the branch
    new tickets start from, as the machines see it: what starts there has it (KAI-320)."""
    wanted, inside = list(ticket['blocked_by']), {ticket['key']}
    if ticket.get('group_of') == ticket['key']:
        group = store.all(
            'SELECT key, blocked_by FROM tickets WHERE project = ? AND group_of = ?', project, ticket['key']
        )
        inside |= {row['key'] for row in group}
        wanted += [key for row in group for key in row['blocked_by']]
    wanted = [key for key in dict.fromkeys(wanted) if key not in inside]
    if not wanted:
        return []
    here = here or stands(store, project)
    left = [key for key in wanted if key not in here.closed()]
    if not left or not here.settings['branches']:  # a project with one branch waits until it is closed
        return left
    return [key for key in left if not _on_start(store, project, key, projects.start_of(here.settings))]


def _on_start(store: Store, project: str, key: str, start: str) -> bool:
    """Whether the work of this ticket is on the branch new tickets start from, as the machines see it."""
    row = store.one('SELECT key, branch FROM tickets WHERE project = ? AND key = ?', project, key)
    return row is not None and landed.is_on(store, project, row, start)


def ready(store: Store, who: Who, project: str) -> list[Row]:
    """What can be picked up now: in the last backlog state, nobody on it, nothing blocking it."""
    states = [s['id'] for s in projects.get(store, project)['settings']['states'] if s['column'] == 'backlog']
    rows = board(store, who, project)
    return sorted(
        (r for r in rows if r['state'] == states[-1] and not r['session'] and not r['waits_for']),
        key=lambda r: (r['priority'], r['position']),
    )


def _clean(store: Store, project: str, fields: Row, key: str | None = None) -> Row:
    if 'title' in fields and not str(fields['title']).strip():
        raise Refused('A ticket needs a title.')
    if fields.get('type', 'story') not in TYPES:
        raise Refused(f'A ticket is one of: {", ".join(TYPES)}.')
    if not 1 <= int(fields.get('priority', 3)) <= 5:
        raise Refused('Priority goes from 1 (first) to 5 (last).')
    for blocker in fields.get('blocked_by') or []:
        if blocker == key:
            raise Refused('A ticket cannot wait for itself.')
        get(store, project, blocker)
    if 'needs' in fields:
        needs.check(fields['needs'])
    if fields.get('assignee'):
        crew.check_assignee(store, projects.get(store, project), fields['assignee'])
    return fields


def _is_lead(store: Store, who: Who) -> bool:
    """The orchestrator is the one session Kairos started that works for the whole project."""
    return who.session is not None and store.one(
        'SELECT 1 FROM sessions WHERE id = ? AND role = ?', who.session, crew.ORCHESTRATOR
    ) is not None  # fmt: skip


def enters(
    store: Store,
    who: Who,
    project: str,
    key: str,
    now_in: str,
    state: str,
    *,
    new: bool = False,
    history: bool = False,
    room: bool = True,
    passes: bool = False,
) -> None:
    """The one check for a ticket that enters `state`: an add (`new`), a move, a start or a claim (`now_in`
    is where it stands). `who`: whoever it is for; when Kairos moves it for a session, that session.

    - Only the owner moves a ticket into a state that is the owner's, and only the owner passes over one.
    - Nobody adds a ticket in a closed state, and a state with a limit takes no more than that, for a move
      or an add. Work in progress that goes back to an earlier state in progress is not new, so the limit
      does not hold it: that state can be over its limit, and nothing new enters until it is under it again.
      A session Kairos started adds in the first state only.
    `history`: the ticket comes from an earlier board, and a person brings it in as it stood: no closed-state
    or limit rule for that import.
    `room`: off where the caller checks the limit itself, such as a start that says why not.
    `passes`: Kairos gives up what nobody took up (`schedule.give_up`): that goes past every state without
    being in one, so a state between that is the owner's does not hold it. The state it goes to still does."""
    settings = projects.get(store, project)['settings']
    states = settings['states']
    ids = [s['id'] for s in states]
    target = states[ids.index(state)]
    if target.get('owner') and not (history and who.by_hand):
        who.only_owner(f'add a ticket in {state}' if new else f'move a ticket to {target["title"]}')
    if not new and not who.owner and not passes:
        lo, hi = sorted((ids.index(now_in), ids.index(state)))
        for passed in states[lo + 1 : hi]:
            if passed.get('owner'):
                raise Refused(
                    f'{key} may not pass {passed["title"]}: only the owner moves a ticket past it.', 403
                )
    session = who.session is not None
    imported = new and history and not session  # a person brings in an earlier board as it stood
    if new and not imported and target['column'] == 'closed':
        raise Refused(f'Nobody adds a ticket in {target["title"]}, which is closed.', 403)
    if new and session and state != ids[0] and not _is_lead(store, who):
        raise Refused(f'A session adds a ticket in {states[0]["title"]} only.', 403)
    comes_back = not new and _comes_back(states, now_in, state)
    if room and not comes_back and ((not new and target['column'] == 'active') or (new and not imported)):
        _room(store, project, settings, state, key)


def _comes_back(states: list[Row], now_in: str, state: str) -> bool:
    """Whether this move takes work in progress back to an earlier state in progress."""
    active = [s['id'] for s in states if s['column'] == 'active']
    return now_in in active and state in active[: active.index(now_in)]


def _next_key(store: Store, project: str, prefix: str) -> str:
    rows = store.all('SELECT key FROM tickets WHERE project = ?', project)
    numbers = [int(m[1]) for r in rows if (m := re.fullmatch(rf'{re.escape(prefix)}-(\d+)', r['key']))]
    return f'{prefix}-{max(numbers, default=0) + 1}'


def _text(ticket: Row) -> str:
    return f'{ticket.get("body", "")}\n{ticket.get("done_when", "")}'


def _works_on_one(store: Store, who: Who) -> Row | None:
    """The session asking, unless it is the orchestrator, which hands out the work of the whole project."""
    if who.session is None:
        return None
    return store.one(
        'SELECT ticket, role FROM sessions WHERE id = ? AND role != ?',
        who.session,
        crew.ORCHESTRATOR,
    )


def _own_ticket_only(store: Store, who: Who, project: str, key: str) -> None:
    """A worker moves its own ticket. Only the orchestrator and people move others."""
    session = _works_on_one(store, who)
    if session and session['ticket'] not in (None, key):
        raise Refused(
            f'This session works on {session["ticket"]}. Report what you found as a new ticket.', 403
        )


def findable(store: Store, project: str, settings: Row) -> list[Row]:
    """The tickets that say what is known already, the newest first: all but those that are done."""
    passed = passed_state(settings)
    closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
    rows = store.all(
        'SELECT key, title, type, state FROM tickets WHERE project = ? AND state != ? ORDER BY created DESC',
        project,
        passed,
    )
    return [{**row, 'open': row['state'] not in closed} for row in rows]


def _room(store: Store, project: str, settings: Row, state: str, key: str) -> None:
    if full := state_full(store, project, settings, state, key):
        raise Refused(full, 409)


def state_full(store: Store, project: str, settings: Row, state: str, key: str = '') -> str:
    """Why no more tickets go into this state; nothing when there is room. `key`: one that is not counted."""
    most = settings['at_most'].get(state)
    if most is None:
        return ''
    # A group counts once: its first ticket stands for it (tickets_group.py).
    here = store.all(
        'SELECT key, state, phase_steps FROM tickets WHERE project = ? AND state = ? AND key != ?'
        " AND group_of IN ('', key)",
        project,
        state,
        key,
    )
    # One that waits for a person's yes takes nobody's place: that can last for days (KAI-378).
    # Nor does one whose step waits until its work is on a branch (KAI-320).
    # Nor does one whose session waits for an answer (KAI-418). Once it is answered the ticket counts again,
    # and its session goes on whether there is room or not: this is asked only of what enters.
    waits = _waits_for_an_answer(store, project)
    here = [
        row
        for row in here
        if (projects.step_at(settings, row)[1] or {}).get('kind') not in ('person', 'wait')
        and row['key'] not in waits
    ]
    if len(here) < most:
        return ''
    title = next(s['title'] for s in settings['states'] if s['id'] == state)
    if most < 1:
        return f'{title} takes no tickets: its limit in the project settings is {most}.'
    now_in = ', '.join(row['key'] for row in here)
    if len(here) > most:  # work was sent back to it
        return (
            f'{title} is full: at most {most}, now {len(here)}: {now_in}. {len(here) - most + 1} of them have'
            ' to move on before another one enters.'
        )
    return f'{title} is full: at most {most}, now {now_in}. One of them has to move on first.'


# Whether session `s` can do nothing until somebody answers what it asked. Not one that asked and works on,
# nor one that waits for something else, such as word of its work outside its machine. The limit of a state
# and that of an agent (`_agent_full` in floor/scene.py) both leave such a session out.
WAITS_FOR_AN_ANSWER = (
    "(s.state = 'waiting' AND EXISTS (SELECT 1 FROM asks a WHERE a.session = s.id AND a.answered IS NULL))"
)


def _waits_for_an_answer(store: Store, project: str) -> set[str]:
    """The tickets whose session waits for an answer."""
    rows = store.all(
        'SELECT t.key FROM tickets t JOIN sessions s ON s.id = t.session'  # noqa: S608 - only our own words
        f' WHERE t.project = ? AND {WAITS_FOR_AN_ANSWER}',
        project,
    )
    return {row['key'] for row in rows}


def _is_somebody(who: Who) -> bool:
    """The owner or somebody they invited. A session opened by hand is not: a model asks there too."""
    return who.owner or who.invited


def _is_away(store: Store, session: str | None) -> bool:
    """Its work may go on outside its machine. Until that is known to be over, it keeps its ticket."""
    return store.one('SELECT 1 FROM sessions WHERE id = ? AND away = 1', session) is not None


def finished(store: Store, project: str, settings: Row, lo: float, hi: float) -> dict[str, int]:
    """The tickets whose last move between two moments was to done, in the order of those moves, each with the
    id of its line in what happened. One sent back before the end is not there."""
    done = next(s['title'] for s in settings['states'] if s['id'] == passed_state(settings))
    last: dict[str, tuple[str, int]] = {}
    for line in store.all(
        "SELECT id, ticket, json_extract(names, '$.state') AS state FROM activity WHERE project = ?"
        " AND kind = 'move' AND ticket IS NOT NULL AND at >= ? AND at < ? ORDER BY id",
        project,
        lo,
        hi,
    ):
        last.pop(line['ticket'], None)  # so that they stand in the order of their last move
        last[line['ticket']] = (line['state'], line['id'])
    return {key: id for key, (state, id) in last.items() if state == done}


def passed_state(settings: Row) -> str:
    """The state of work that is done: the first closed one. Any later one is for what was given up."""
    return next(s['id'] for s in settings['states'] if s['column'] == 'closed')
