"""A standstill: a project with tickets that could be worked on, and no work on it for half an hour. Kairos
says it once, on the home page and to the owner's phone (push.py), with the one cause that frees the most
tickets first. It is said again only after work went on and stopped again.

Work is a session on a ticket at work on a machine that is on (or opened by hand), or a command of a phase
that a machine that is on has in hand. The orchestrator talking is no work on a ticket.

A ticket that could be worked on is one the board gives a reason for (`board._why_nobody`), or one whose
session is not at work. Its cause, the first that holds:
1. a question to the owner about it is open: it waits for the owner's answer;
2. it waits for other tickets: its cause is the first ticket of that chain that waits for none;
3. its phase is stuck: the same step failed, or could not run, with the same sentence. Two tickets or more
   with that are one fault of the flow, not a fault of each ticket;
4. every machine that has what it needs is off;
5. else the rule of its reason on the board.
The rules are these, in plain code: no model.
"""

from datetime import datetime

from kairos import needs, projects, tickets
from kairos.floor import board as floor_board
from kairos.floor import phases
from kairos.floor.machines import could_call, machines
from kairos.floor.place import _has
from kairos.floor.scene import Reason, Scene
from kairos.floor.shared import AT_WORK, apart
from kairos.hearing import IN_HAND
from kairos.store import Row, Store, new_id, now

STANDS_FOR = 1800.0  # seconds without work before a project is said to stand still
STILL = 'still'  # a mark: when a round first saw the project with work to do, and none at work
SHOWN = 3  # causes the words name at the most, the one that frees the most tickets first

type Cause = tuple[str, ...]


def tell(store: Store, at: float = 0.0) -> None:
    """One round, for each project: a standstill that lasted STANDS_FOR is told once; one that is over, as
    work goes on or nothing is left to do, ends, so that the next is told again. Its words follow its cause
    while it lasts. Not while the hub is back so shortly that a machine may not have called in yet."""
    if not could_call(store):
        return
    at = at or now()
    every = machines(store)
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        with apart(project := row['id']):
            _tell_project(store, Scene(store, project), every, at)


def current(store: Store, project: str) -> Row | None:
    """The standstill of a project that is told and not over: its `since` and its `text`. None when none."""
    return store.one(
        'SELECT id, since, text, at FROM standstills WHERE project = ? AND over IS NULL', project
    )


def _tell_project(store: Store, here: Scene, every: list[Row], at: float) -> None:
    told = current(store, here.id)
    on = {m['id'] for m in every if m['on']}
    stuck = [] if _at_work(store, here.id, on) else _stuck(store, here, every)
    if not stuck:
        if store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', here.id, STILL):
            with store.change():
                store.run('DELETE FROM marks WHERE project = ? AND name = ?', here.id, STILL)
        if told:
            with store.change():
                store.set('standstills', {'id': told['id']}, over=at)
            store.tell(here.id, 'standstill')
        return
    since = max(_last_work(store, here.id), _first_seen(store, here.id, at))
    if at - since < STANDS_FOR:
        return
    text = _words(store, here, every, stuck, since if told is None else told['since'])
    if told and told['text'] == text:
        return
    with store.change():
        if told:
            store.set('standstills', {'id': told['id']}, text=text)
        else:
            store.add('standstills', id=new_id(), project=here.id, since=since, text=text, at=at, over=None)
    store.tell(here.id, 'standstill')


def _first_seen(store: Store, project: str, at: float) -> float:
    """When a round first saw the project with work to do and none at work: a project that had nothing to
    do, or that Kairos did not look at before, does not stand still since its last work long ago."""
    mark = store.one('SELECT value FROM marks WHERE project = ? AND name = ?', project, STILL)
    if mark:
        return float(mark['value'])
    with store.change():
        store.put('marks', ('project', 'name'), project=project, name=STILL, value=at)
    return at


def _at_work(store: Store, project: str, on: set[str]) -> bool:
    """Whether work goes on: a session on a ticket at work, on a machine that is on or opened by hand, or a
    command of a phase that a machine that is on has in hand."""
    marks = ', '.join('?' * len(AT_WORK))
    for one in store.all(
        f'SELECT machine, ours FROM sessions WHERE project = ? AND ticket IS NOT NULL AND state IN ({marks})',  # noqa: S608
        project, *AT_WORK,
    ):  # fmt: skip
        if not one['ours'] or one['machine'] in on:
            return True
    marks = ', '.join('?' * len(IN_HAND))
    return any(
        job['machine'] in on and job['payload'].get('project') == project
        for job in store.all(
            f"SELECT machine, payload FROM jobs WHERE kind = 'command' AND state IN ({marks})",  # noqa: S608
            *IN_HAND,
        )
    )


def _last_work(store: Store, project: str) -> float:
    """When the last work on a ticket of the project ended: a session, or a command. 0 when there was none."""
    session = store.one(
        'SELECT MAX(updated) AS at FROM sessions WHERE project = ? AND ticket IS NOT NULL', project
    )
    commands = store.all("SELECT payload, finished FROM jobs WHERE kind = 'command' AND finished IS NOT NULL")
    ended = [job['finished'] for job in commands if job['payload'].get('project') == project]
    return max([(session or {}).get('at') or 0.0, *ended])


def _stuck(store: Store, here: Scene, every: list[Row]) -> list[tuple[Row, Reason | None]]:
    """The open tickets that could be worked on, each with its reason on the board; None for one whose
    session is not at work."""
    found: list[tuple[Row, Reason | None]] = []
    for ticket in store.all('SELECT * FROM tickets WHERE project = ? ORDER BY position, key', here.id):
        if here.column.get(ticket['state']) == 'closed':
            continue
        if ticket['session']:
            found.append((ticket, None))
        elif why := floor_board._why_nobody(here, ticket):
            found.append((ticket, why))
    return found


def _cause(store: Store, here: Scene, every: list[Row], ticket: Row, why: Reason | None) -> Cause:
    """The cause of one ticket, as the module's text says: the first that holds."""
    if _asks_owner(store, here.id, ticket['key']):
        return ('owner',)
    if why is not None and why.rule == 'waits':
        root = _root(here, ticket)
        if root:
            return ('ticket', root)
    if stuck := phases.stuck_in(store, here.id, ticket['key']):
        return ('flow', ticket['state'], str(stuck['at']), stuck['how'], stuck['why'])
    if off := _machines_off(store, here, every, ticket):
        return off
    return ('rule', why.rule if why else 'session')


def _asks_owner(store: Store, project: str, key: str) -> bool:
    """Whether a question or a permission about this ticket waits for the owner. News that is only to be seen
    asks nothing."""
    return any(
        row['options'] != ['Seen']
        for row in store.all(
            'SELECT options FROM asks WHERE project = ? AND ticket = ? AND answered IS NULL'
            " AND kind IN ('question', 'permission')",
            project,
            key,
        )
    )


def _root(here: Scene, ticket: Row) -> str:
    """The first ticket at the end of what this one waits for: open, and waiting for no open ticket itself.
    '' when the chain goes round, or ends in a ticket that does not exist."""
    stands, seen = here.stands, {ticket['key']}
    key = ticket['key']
    row = ticket
    while waits := tickets.open_blockers(here.store, here.id, row, stands):
        key = waits[0]
        if key in seen or key not in stands.state:
            return ''
        seen.add(key)
        row = tickets.get(here.store, here.id, key)
    return key if key != ticket['key'] else ''


def _machines_off(store: Store, here: Scene, every: list[Row], ticket: Row) -> Cause | None:
    """A ticket whose session is on a machine that is off, or for which every machine that has what it needs
    is off: those machines by name, and what it needs. None when one of them is on, or there is none."""
    if ticket['session']:
        one = store.one('SELECT machine FROM sessions WHERE id = ?', ticket['session'])
        machine = next((m for m in every if one and m['id'] == one['machine']), None)
        return ('off', '', machine['name']) if machine and not machine['on'] else None
    words = list(needs.of(here.settings, ticket))
    spec = projects.phase_of(here.settings, ticket['state'])
    if spec:
        step = projects.steps_of(spec)[phases._current(store, here.id, ticket, spec)]
        if step['kind'] != 'agent':
            words += [word for word in step.get('needs') or [] if word not in words]
    fit = [m for m in every if _has(m, tuple(words))]
    if not fit or any(m['on'] for m in fit):
        return None
    return ('off', ' and '.join(words), *sorted(m['name'] for m in fit))


def _words(
    store: Store, here: Scene, every: list[Row], stuck: list[tuple[Row, Reason | None]], since: float
) -> str:
    """What is said: since when the project stood still, and its causes, the one that frees the most tickets
    first. A ticket at the end of a chain frees itself too."""
    groups: dict[Cause, list[tuple[Row, Reason | None]]] = {}
    for ticket, why in stuck:
        groups.setdefault(_cause(store, here, every, ticket, why), []).append((ticket, why))
    order = sorted(groups.items(), key=lambda item: -len(item[1]) - (item[0][0] == 'ticket'))
    told = [_cause_words(store, here, every, cause, list_) for cause, list_ in order[:SHOWN]]
    return f'{here.project["name"]} has stood still since {_moment(since)}. ' + ' '.join(told)


def _cause_words(
    store: Store, here: Scene, every: list[Row], cause: Cause, list_: list[tuple[Row, Reason | None]]
) -> str:
    count = len(list_)
    first_ticket, first_why = list_[0]
    first = first_ticket['key']
    many = projects.counted(count, 'ticket')
    wait = 'waits' if count == 1 else 'wait'
    kind = cause[0]
    if kind == 'owner':
        return f'{first} waits for your answer.' if count == 1 else f'{many} wait for your answer.'
    if kind == 'ticket':
        root = cause[1]
        return f'{many} {wait} for {root}, {_root_words(store, here, every, root)}'
    if kind == 'flow':
        return _flow_words(here, cause, first, count)
    if kind == 'off':
        return f'{many} {wait} for {_need_words(cause[1], count)}, and {_off_words(list(cause[2:]))}.'
    text = first_why.text if first_why else 'its session is not at work.'
    if count == 1:
        return f'{first}: {text}'
    return f'{many} wait, the first of them {first}: {text}'


def _flow_words(here: Scene, cause: Cause, first: str, count: int) -> str:
    """A phase stuck: on one ticket, the fault of that ticket; on more, with the same cause, of the flow."""
    _, state, at, how, sentence = cause
    many = projects.counted(count, 'ticket')
    step = f'the step {_step_name(here, state, int(at))} of {here.title.get(state, state)}'
    what = 'could not run' if how == phases.UNABLE else 'failed three times'
    said = sentence.strip() if sentence.strip().endswith(('.', '!', '?')) else f'{sentence.strip()}.'
    if count == 1:
        return f'{first} is stuck: {step} {what}: {said}'
    return (
        f'{step[0].upper()}{step[1:]} {what} for {many}, each with the same cause: {said}'
        ' This is a fault of the flow, not of each ticket.'
    )


def _root_words(store: Store, here: Scene, every: list[Row], key: str) -> str:
    """What the ticket at the end of a chain waits for itself, as the rest of a sentence."""
    root = tickets.get(store, here.id, key)
    if _asks_owner(store, here.id, key):
        return 'which waits for your answer.'
    if root['session']:
        off = _machines_off(store, here, every, root)
        return f'whose session is on {off[2]}, and that machine is off.' if off else 'which is at work.'
    why = floor_board._why_nobody(here, root)
    if why is None:
        return f'which stands in {here.title.get(root["state"], root["state"])}, where nobody starts it.'
    if stuck := phases.stuck_in(store, here.id, key):
        return f'which is stuck: {stuck["why"]}'
    if off := _machines_off(store, here, every, root):
        return f'which waits for {_need_words(off[1], 1)}, and {_off_words(list(off[2:]))}.'
    return f'which waits too: {why.text}'


def _need_words(words: str, count: int) -> str:
    """What the tickets wait for: a machine that has what they need, or the machine their session is on."""
    return f'a machine with {words}' if words else 'its machine' if count == 1 else 'their machine'


def _off_words(names: list[str]) -> str:
    return f'{" and ".join(names)} {"is" if len(names) == 1 else "are"} off'


def _step_name(here: Scene, state: str, at: int) -> str:
    spec = projects.phase_of(here.settings, state) or {}
    steps = projects.steps_of(spec) if spec else []
    step = steps[min(at, len(steps) - 1)] if steps else {}
    return str(step.get('label') or step.get('command') or 'of its command')


def _moment(at: float) -> str:
    """A moment as the hub's clock says it: the hour today, else the day and the hour."""
    when = datetime.fromtimestamp(at)
    if when.date() == datetime.fromtimestamp(now()).date():
        return when.strftime('%H:%M')
    return f'{when.day} {when.strftime("%B, %H:%M")}'
