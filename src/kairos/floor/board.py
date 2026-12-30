"""The board: every ticket with the one reason nobody works on it, and what is told of reasons."""

import json
from typing import Any

from kairos import SILENT, asks, crew, holds, landed, projects, tickets, tickets_group
from kairos.errors import Refused
from kairos.floor import flow, way
from kairos.floor.machines import could_call, machines
from kairos.floor.place import _placed
from kairos.floor.rules import LEFT_UNDONE, NOBODY, _plan_holds, nobody_text, why_not
from kairos.floor.scene import Reason, Scene, Wish, _day_full
from kairos.floor.sessions import _offer, stuck
from kairos.floor.shared import AT_WORK, HELD_FOR, apart, is_lead
from kairos.floor.words import _role_for, _worker
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who


def board(store: Store, who: Who, project: str, drawn: bool = False) -> list[Row]:
    """Every ticket, and why nobody works on it when somebody should. `drawn`: for the board of the page, each
    also with the kind of what holds it (`held`), and one in progress with its way (floor/way.py)."""
    rows, here = tickets.board(store, who, project), Scene(store, project)
    rows = [{**row, 'why': _why(here, who, row)} for row in rows]
    if not drawn:
        return rows
    ways = way.ways(store, who, project, here.settings, rows)
    return [{**row, 'held': way.held(row['why']), 'way': ways.get(row['key'])} for row in rows]


def ticket(store: Store, who: Who, project: str, key: str) -> Row:
    """One ticket whole, with the same reason as on the board, and the same kind of hold and way (KAI-392)."""
    row = tickets.full(store, who, project, key)
    every = machines(store)
    here = Scene(store, project)
    why = _why(here, who, row)
    return {
        **row,
        'why': why,
        'held': way.held(why),
        'way': way.ways(store, who, project, here.settings, [{**row, 'why': why}]).get(key),
        'sessions': [_offer(_placed(store, one, every)) for one in row['sessions']],
        'flow': flow.of_ticket(store, project, row, here.settings, why),  # the phases of the ticket (KAI-317)
        'group': [one['key'] for one in tickets_group.members(store, project, row['group_of'])],
    }


def stands_now(store: Store, who: Who, project: str, keys: set[str]) -> dict[str, str]:
    """What happens with each of these tickets now, in one sentence. One that is gone is left out."""
    if not keys:
        return {}
    here = Scene(store, project)
    return {
        row['key']: _stands(store, here, who, row)
        for row in tickets.board(store, who, project)
        if row['key'] in keys
    }


def _stands(store: Store, here: Scene, who: Who, row: Row) -> str:
    title = here.title[row['state']]
    if here.column[row['state']] == 'closed':
        return f'Now it is {title}.'
    why = _why(here, who, row)
    if said := flow.of_ticket(store, here.id, row, here.settings, why)['sentence']:
        return said
    # A project without phases: who has it, or why nobody does.
    if row['has'] and row['has']['how'] == 'at work':
        return f'Now: {row["has"]["name"]} works on it.'
    return f'Now: {why["text"]}' if why else f'Now it is {title}.'


def _why(here: Scene, who: Who, ticket: Row) -> Row | None:
    """For a ticket that is ready, or that an agent is next on. None when somebody works on it."""
    why = _why_nobody(here, ticket)
    return why.shown(who) if why else None


def _why_nobody(here: Scene, ticket: Row) -> Reason | None:
    state = ticket['state']
    if ticket['session'] or here.column.get(state) == 'closed':
        return None
    # A ticket in a state in progress that nobody has goes on to the rules, which say that no agent works
    # there. One that a person has is theirs, and says nothing.
    open_work = here.column.get(state) == 'active' and not ticket['assignee']
    if state in here.column and state != here.last and not _worker(here.settings, ticket) and not open_work:
        return None
    why = why_not(here, Wish(ticket, KAIROS, _role_for(here.settings, ticket)))
    if why is None and here.column.get(state) == 'active':
        # No reason at all: a fault of Kairos, not of the ticket (KAI-334).
        return Reason(
            'strange',
            f'Kairos has no reason for {ticket["key"]} here: it is not at work, waits for nothing named,'
            ' and is not with the orchestrator or the owner. This is a fault of Kairos, not of the ticket.',
        )
    return why


def tell_reasons(store: Store, told: dict[str, list[Any]]) -> None:
    """One round: an open board is read again when a reason on it changed. What changes one may be something
    its reader hears nothing of: time, a machine, work on another project. So the reasons themselves are
    compared, whatever they are made of. `told`: those of the round before, by project."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            rows = store.all(
                'SELECT * FROM tickets WHERE project = ? AND session IS NULL'
                ' AND state NOT IN (SELECT value FROM json_each(?)) ORDER BY key',
                project,
                json.dumps([id for id, column in here.column.items() if column == 'closed']),
            )
            said = [(one['key'], why) for one in rows if (why := _why(here, OWNER, one))]
            if said != told.get(project):
                told[project] = said
                store.tell(project, 'tickets')


NOBODY_MARK = 'nobody:'  # one mark per state: the orchestrator was told that nobody works in it


def tell_nobody(store: Store) -> None:
    """One round: a state in progress that no agent works in, with a ticket nobody has, is news for the
    orchestrator once, told as news on the board so that it wakes it as news does. The mark goes when no such
    ticket stands there any more, so the state is told again if it gets one again."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            stuck = _stuck(store, here)
            for name in [m['name'] for m in store.all('SELECT name FROM marks WHERE project = ?', project)]:
                if name.startswith(NOBODY_MARK) and name.removeprefix(NOBODY_MARK) not in stuck:
                    store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, name)
            for state, title in stuck.items():
                name = NOBODY_MARK + state
                if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, name):
                    continue
                with store.change():
                    store.put('marks', ('project', 'name'), project=project, name=name, value=now())
                    tickets.note(store, project, None, 'nobody', nobody_text(title), KAIROS, state=title)


def _stuck(store: Store, here: Scene) -> dict[str, str]:
    """The states in progress where a ticket that nobody has stands and no agent is next: id and title."""
    stuck: dict[str, str] = {}
    for ticket in store.all('SELECT * FROM tickets WHERE project = ? AND session IS NULL', here.id):
        if here.column.get(ticket['state']) != 'active' or ticket['state'] in stuck:
            continue
        if (why := _why_nobody(here, ticket)) and why.rule == NOBODY:
            stuck[ticket['state']] = here.title[ticket['state']]
    return stuck


STUCK = 'stuck:'  # a mark per ticket: the orchestrator was told that only it or the owner starts it again
ON_MAIN = 'on_main:'  # a mark per ticket: the orchestrator was told that its built work is on main already
IDLE = 'idle:'  # a mark per reason: the owner was told that the project stands, and why


def tell_stuck(store: Store) -> None:
    """One round: a ticket that only the orchestrator or the owner starts again, and a built ticket whose work
    is on the main branch as the machines see it, are news once each, as a state nobody works in is. That news
    wakes the orchestrator, so that it is not left to the one round in which the reason first came. A mark per
    ticket: the reason coming back is told again. A project whose settings do not coordinate says the same on
    its page, but wakes nobody."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            wanted = _waiting_marks(store, here)
            for name in [m['name'] for m in store.all('SELECT name FROM marks WHERE project = ?', project)]:
                if name.startswith((STUCK, ON_MAIN)) and name not in wanted:
                    store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, name)
            for name, (kind, key, text) in wanted.items():
                if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, name):
                    continue
                with store.change():
                    store.put('marks', ('project', 'name'), project=project, name=name, value=now())
                    tickets.note(store, project, key, kind, text, KAIROS)


NAMED = 'named:'  # a mark per ticket: the last answer after which the orchestrator was told of the name on it


def tell_named(store: Store) -> None:
    """One round: a ticket that still stands in the owner's name once every question about it is answered is
    news for the orchestrator, once for each time that comes. No agent starts on it as long as the name is
    there, and the name may stand for something else: so it is never taken off here."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            theirs = {
                NAMED + ticket['key']: ticket
                for ticket in store.all(
                    'SELECT * FROM tickets WHERE project = ? AND assignee = ?', project, crew.OWNER['id']
                )
                if here.column.get(ticket['state']) != 'closed'
            }
            marks = store.all('SELECT name, value FROM marks WHERE project = ?', project)
            before = {m['name']: m['value'] for m in marks if m['name'].startswith(NAMED)}
            for name in before.keys() - theirs.keys():
                store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, name)
            for name, ticket in theirs.items():
                at = holds.answered(store, ticket)
                if at <= before.get(name, 0.0):
                    continue
                text = (
                    f"Every question about {ticket['key']} is answered, but it stands in the owner's name, so"
                    ' no agent starts on it. That name comes off when nothing else is for the owner to do.'
                )
                with store.change():
                    store.put('marks', ('project', 'name'), project=project, name=name, value=at)
                    tickets.note(store, project, ticket['key'], 'named', text, KAIROS)


SILENT_MARK = 'silent:'  # a mark per session: the orchestrator was told that it said nothing for long
GONE_MARK = 'gone:'  # a mark per session: the orchestrator was told that its machine went off with it on it


def tell_silent(store: Store) -> None:
    """One round: a session at work that is silent, or gone with its machine (see `sessions.stuck`), is news
    once, on its ticket. That news wakes the orchestrator, which stops it or sends it a message; it changes
    nothing by itself. A mark per session: once it is no longer so, as when it says something, the mark goes,
    and the next time is told again. The orchestrator is not told of itself. Not while the hub is back so
    shortly that a machine may not have called in yet: what was told before stays told."""
    if not could_call(store):
        return
    every = machines(store)
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            wanted: dict[str, tuple[str, Row, str]] = {}
            for one in store.all(
                "SELECT * FROM sessions WHERE project = ? AND ours = 1 AND state = 'working'", project
            ):
                found = None if is_lead(one) else stuck(store, one, every)
                if found:
                    mark = (SILENT_MARK if found['how'] == 'silent' else GONE_MARK) + one['id']
                    wanted[mark] = (found['how'], one, _stuck_words(one, found, every))
            for name in [m['name'] for m in store.all('SELECT name FROM marks WHERE project = ?', project)]:
                if name.startswith((SILENT_MARK, GONE_MARK)) and name not in wanted:
                    store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, name)
            for name, (kind, one, text) in wanted.items():
                if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, name):
                    continue
                with store.change():
                    store.put('marks', ('project', 'name'), project=project, name=name, value=now())
                    tickets.note(store, project, one['ticket'], kind, text, KAIROS)


def _stuck_words(one: Row, found: Row, every: list[Row]) -> str:
    machine = next((m['name'] for m in every if m['id'] == one['machine']), one['machine'])
    minutes = round((now() - found['since']) / 60)
    if found['how'] == 'gone':
        return (
            f'The {one["role"]} was at work on {machine}, and that machine went off {minutes} minutes ago.'
            ' Nothing is heard of it until the machine is back. Stop it to free its ticket, or wait.'
        )
    text = f'The {one["role"]} on {machine} said nothing for {round(SILENT / 60)} minutes while at work.'
    if found['last']:
        ago = round((now() - found['last_at']) / 60)
        text += f' Its last line, {ago} minutes ago, is a step that may still run: {found["last"]}.'
    return text + ' Being named changes nothing by itself: stop it, or send it a message.'


HELD = 'held:'  # a mark per ticket: it was told that the orchestrator is held back from it, and since when
ASKED = 'held'  # the kind of question the owner is asked when it stays held


def tell_held(store: Store) -> None:
    """One round: a ticket waits for the orchestrator (see `tell_stuck`), and the Claude plan or the day's
    number holds the orchestrator back. The ticket says so, once for each time that reason comes. When it is
    still held after HELD_FOR, the owner is asked once what to do about it."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        with apart(project):
            _tell_held_project(store, project)


def _tell_held_project(store: Store, project: str) -> None:
    names = [m['name'] for m in store.all('SELECT name FROM marks WHERE project = ?', project)]
    waiting = [name[len(STUCK) :] for name in names if name.startswith(STUCK)]
    held, ask, advice = _held_by(store, Scene(store, project)) if waiting else ('', '', '')
    marks = {
        m['name'][len(HELD) :]: m['value']
        for m in store.all('SELECT name, value FROM marks WHERE project = ?', project)
        if m['name'].startswith(HELD)
    }
    for key in [key for key in marks if not held or key not in waiting]:
        store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, HELD + key)
        del marks[key]
    if not held:
        return
    for key in waiting:
        if key not in marks:
            text = (
                f'The orchestrator is held back: {held}. {key} waits for it, and is told when that is over.'
            )
            with store.change():
                store.put('marks', ('project', 'name'), project=project, name=HELD + key, value=now())
                tickets.note(store, project, key, 'held', text, KAIROS)
            marks[key] = now()
    since = min(marks.values(), default=now())
    # One question for each held episode: an answered one counts too, asked since the episode began.
    if now() - since < HELD_FOR or store.one(
        'SELECT 1 FROM asks WHERE project = ? AND says = ? AND (answered IS NULL OR at >= ?)',
        project,
        ASKED,
        since,
    ):
        return
    asks.add(
        store, KAIROS, project,
        f'The orchestrator is held back for half an hour: {held}. {ask}',
        advice,
        ['Seen'], next(iter(marks)), says=ASKED,
    )  # fmt: skip


def _held_by(store: Store, here: Scene) -> tuple[str, str, str]:
    """Why the orchestrator is held back now, in words, with the question the owner is asked and the advice
    that goes with it: the Claude plan, or the number of sessions for the day. The remedy follows the reason:
    raising the day's number lets it go on only when the day holds it. Nothing here lets a plan hold go on;
    it is woken when the plan has room. ('', '', '') when nothing holds it."""
    if why := _plan_holds(here, None):
        what = (
            'the reserve on the Claude plan is reached'
            if why.rule == 'reserve'
            else 'the Claude plan is nearly used up'
        )
        return (
            what,
            'Wait for the plan to have room?',
            'Nothing here lets it go on now: it is woken when the plan has room again.',
        )
    if _day_full(store, here.id):
        return (
            'the number of sessions for the day is reached',
            'Wait, or raise the number?',
            'Nothing starts by itself while it is held. Raise the number in the project settings to let it'
            ' go on now; otherwise it is woken when the day allows.',
        )
    return '', '', ''


def _waiting_marks(store: Store, here: Scene) -> dict[str, tuple[str, str, str]]:
    """Each mark that stands for now, with what is told of it: the kind of news, the ticket and the words."""
    wanted: dict[str, tuple[str, str, str]] = {}
    built = _built_states(here.settings)
    for ticket in store.all('SELECT * FROM tickets WHERE project = ? AND session IS NULL', here.id):
        key = ticket['key']
        if here.column.get(ticket['state']) == 'closed':
            continue
        why = _why_nobody(here, ticket)
        if why and why.rule == LEFT_UNDONE:
            wanted[STUCK + key] = ('stuck', key, why.text)
        elif ticket['state'] in built and ticket['branch'] and here.project['repo']:
            try:
                on_main = not landed.differences(store, here.id, ticket)
            except Refused:  # such as a repository that was taken out: nothing to compare with
                continue
            if on_main:
                wanted[ON_MAIN + key] = (
                    'on_main',
                    key,
                    'Its work is on the main branch as the machines see it, and it is built. Close it: its'
                    ' session is over, so the orchestrator or the owner moves it to done.',
                )
    return wanted


def _built_states(settings: Row) -> set[str]:
    """The states after building: where a ticket waits for a review or a landing, not for a builder."""
    order = [s['id'] for s in settings['states']]
    builders = tickets.builder_roles(settings)
    building = [i for i, id in enumerate(order) if settings['workers'].get(id, '') in builders]
    if not building:
        return set()
    return {
        s['id'] for i, s in enumerate(settings['states'])
        if i > max(building) and s['column'] == 'active'
    }  # fmt: skip


def tell_idle(store: Store) -> None:
    """One round: a project with open tickets where nothing is at work and nothing is asked of the owner says
    so on its page, with the reason of its first open ticket. Told again only when that reason changes, and a
    project that is busy or asks something has no such line. Nothing wakes on it."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            here = Scene(store, project)
            found = _idle_reason(store, here)
            current = f'{IDLE}{found[2].rule}' if found else ''
            for name in [m['name'] for m in store.all('SELECT name FROM marks WHERE project = ?', project)]:
                if name.startswith(IDLE) and name != current:
                    store.run('DELETE FROM marks WHERE project = ? AND name = ?', project, name)
            if not found or store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, current):
                continue
            with store.change():
                store.put('marks', ('project', 'name'), project=project, name=current, value=now())
                tickets.note(store, project, None, 'idle', _idle_words(*found), KAIROS)


def _idle_reason(store: Store, here: Scene) -> tuple[int, str, Reason] | None:
    """How many open tickets there are, and the first one with its reason; None when something is at work,
    something is asked of the owner, or no ticket stands open."""
    marks = ', '.join('?' * len(AT_WORK))
    if store.one(
        f"SELECT 1 FROM sessions WHERE project = ? AND ours = 1 AND state IN ({marks}, 'held')",  # noqa: S608
        here.id, *AT_WORK,
    ):  # fmt: skip
        return None
    if store.one('SELECT 1 FROM asks WHERE project = ? AND answered IS NULL', here.id):
        return None
    reasons = []
    for ticket in store.all(
        'SELECT * FROM tickets WHERE project = ? AND session IS NULL ORDER BY key', here.id
    ):
        if here.column.get(ticket['state']) == 'closed':
            continue
        if why := _why_nobody(here, ticket):
            reasons.append((ticket['key'], why))
    if not reasons:
        return None
    key, why = reasons[0]
    return len(reasons), key, why


def _idle_words(count: int, key: str, why: Reason) -> str:
    return (
        f'Nothing is at work on this project, and nothing is asked of the owner, while'
        f' {projects.counted(count, "open ticket")} stand{"s" if count == 1 else ""} open.'
        f' The first of them, {key}: {why.text}'
    )
