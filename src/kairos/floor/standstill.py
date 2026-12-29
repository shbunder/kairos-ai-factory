"""A standstill: a project with tickets that could be worked on, and no work on it for half an hour. Kairos
says it once, on the home page and to the owner's phone (push.py), with the one cause that frees the most
tickets first. It is said again only after work went on and stopped again.

Work is a session on a ticket at work on a machine that is on (or opened by hand), or a command of a phase
that a machine that is on has in hand. The orchestrator talking is no work on a ticket.

A project the owner paused, at a share of 0%, does not stand still: nothing starts there by itself, by the
owner's own choice. A pause ends a standstill that was told, and after it the half hour counts afresh.

A ticket that could be worked on is one the board gives a reason for (`board._why_nobody`), or one whose
session is not at work. Its cause, the first that holds:
1. a question to the owner about it is open: it waits for the owner's answer. The question what comes next
   for a phase that is stuck (`phases.ask_owner`) is not meant here: that ticket has cause 3;
2. it waits for other tickets: its cause is the first ticket of that chain that waits for none. Where that
   ticket's own cause is one that tickets share, a machine that is off or a fault of the flow, it is that
   cause, so that all chains that end in it are counted together (`_groups`);
3. its phase is stuck: a step failed, or could not run. Two tickets or more with the same step and the same
   cause are one fault of the flow, not a fault of each ticket. The cause is the failure's sentence; where
   that says no more than that the command failed, the end of its output must be the same too (`_trace`);
4. every machine that has what it needs is off, and it does not go to a place outside the machines either;
5. else the rule of its reason on the board.
The rules are these, in plain code: no model.
"""

import re
from datetime import datetime

from kairos import holds, needs, projects, shares, tickets, tickets_group
from kairos.floor import board as floor_board
from kairos.floor import phases
from kairos.floor.machines import could_call, machines
from kairos.floor.place import _has, goes_outside
from kairos.floor.scene import Reason, Scene, Wish
from kairos.floor.shared import AT_WORK, _short, apart
from kairos.floor.words import _role_for
from kairos.hearing import IN_HAND
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS

STANDS_FOR = 1800.0  # seconds without work before a project is said to stand still
STILL = 'still'  # a mark: when a round first saw the project with work to do, and none at work
SHOWN = 3  # causes the words name at the most, the one that frees the most tickets first

# A sentence of the runner (runner/command.py) that says a command failed, and not why.
NO_CAUSE = re.compile(r'The command (?:exited with code \d+|asked to be tried again, so it could not run)\.$')
# What differs in the output from run to run of the same failure: an id or a commit, a time, and a number that
# stands alone, such as how many tests passed. The number of a line in a file stays: it says where.
PER_RUN = re.compile(
    r'\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b|\b\d+(?::\d\d)+(?:\.\d+)?\b|\b\d+(?:\.\d+)?m?s\b'
    r'|(?<!line )(?<![\w.:/\[-])\d+(?:\.\d+)?%?(?![\w:/-])'
)

type Cause = tuple[str, ...]
type Stuck = list[tuple[Row, Reason | None]]  # tickets, each with its reason on the board


def tell(store: Store, at: float = 0.0) -> None:
    """One round, for each project: a standstill that lasted STANDS_FOR is told once; one that is over, as
    work goes on, nothing is left to do or the owner paused the project, ends, so that the next is told
    again. Its words follow its cause while it lasts. Not while the hub is back so
    shortly that a machine may not have called in yet."""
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


def held_by_off(store: Store, project: str, every: list[Row]) -> list[Row]:
    """The open tickets that wait for no more than a machine that is off, for Kairos's field on each page:
    those machines by name, with how many tickets each lot of them holds up, the most first. Said at once, not
    after half an hour. A paused project waits by the owner's own choice. `every`: the machines, with `on`."""
    if all(m['on'] for m in every) or shares.of(store).get(project, 0) <= 0:
        return []
    here = Scene(store, project)
    held: dict[Cause, int] = {}
    for ticket, why in _stuck(store, here, every):
        cause = _cause(store, here, every, ticket, why)
        if cause[0] == 'off':
            held[cause[2:]] = held.get(cause[2:], 0) + 1
    most = sorted(held.items(), key=lambda one: (-one[1], one[0]))
    return [{'machines': list(names), 'tickets': count} for names, count in most]


def _tell_project(store: Store, here: Scene, every: list[Row], at: float) -> None:
    told = current(store, here.id)
    on = {m['id'] for m in every if m['on']}
    paused = shares.of(store).get(here.id, 0) <= 0
    stuck = [] if paused or _at_work(store, here.id, on) else _stuck(store, here, every)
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


def _stuck(store: Store, here: Scene, every: list[Row]) -> Stuck:
    """The open tickets that could be worked on, each with its reason on the board; None for one whose
    session is not at work. A group counts once, by its first ticket."""
    found: Stuck = []
    for ticket in store.all('SELECT * FROM tickets WHERE project = ? ORDER BY position, key', here.id):
        if here.column.get(ticket['state']) == 'closed' or tickets_group.follows(ticket):
            continue
        if ticket['session']:
            found.append((ticket, None))
        elif why := floor_board._why_nobody(here, ticket):
            found.append((ticket, why))
    return found


def _cause(store: Store, here: Scene, every: list[Row], ticket: Row, why: Reason | None) -> Cause:
    """The cause of one ticket, as the module's text says: the first that holds."""
    stuck = phases.stuck_in(store, here.id, ticket['key'])
    if _asks_owner(store, here.id, ticket['key'], but=stuck['asked'] if stuck else ''):
        return ('owner',)
    if why is not None and why.rule == 'waits':
        root = _root(here, ticket)
        if root:
            return ('ticket', root)
    if stuck:
        return (
            'flow',
            ticket['state'],
            str(stuck['failed_at']),
            stuck['how'],
            stuck['why'],
            _trace(ticket, stuck),
        )
    if off := _machines_off(store, here, every, ticket):
        return off
    if why is None:
        return ('session', _session_of(store, ticket)['state'])
    return ('rule', why.rule)


def _trace(ticket: Row, stuck: Row) -> str:
    """What two failures must share beside their sentence to have the same cause. '' when the sentence says
    the cause itself. Else the end of the output, without what differs per run; with no output nothing says
    that it is the same, so it is the ticket's own."""
    if not NO_CAUSE.search(stuck['why']):
        return ''
    if not stuck['ends']:
        return str(ticket['key'])
    own = [word for word in (ticket['branch'], ticket['key']) if word]
    text = re.sub('|'.join(rf'(?<!\w){re.escape(word)}(?!\w)' for word in own), '#', stuck['ends'])
    return PER_RUN.sub('#', text)


def _asks_owner(store: Store, project: str, key: str, but: str = '') -> bool:
    """Whether a question or a permission about this ticket waits for the owner. News that is only to be seen
    asks nothing. `but`: a question that is not counted."""
    keys = tickets_group.keys_of(store, project, key)  # a question about one of a group holds the group
    return any(row['id'] != but for one in keys for row in holds.open_about(store, project, one))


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
    is off: those machines by name, and what it needs. None when one of them is on, there is none,
    or its session goes to a place outside the machines now: then no machine that is off holds it."""
    if ticket['session']:
        one = store.one('SELECT machine FROM sessions WHERE id = ?', ticket['session'])
        machine = next((m for m in every if one and m['id'] == one['machine']), None)
        return ('off', '', machine['name']) if machine and not machine['on'] else None
    words = list(needs.of(here.settings, ticket))
    spec = projects.phase_of(here.settings, ticket['state'])
    step = projects.steps_of(spec)[phases._current(store, here.id, ticket, spec)] if spec else None
    if step and step['kind'] == 'person':
        return None  # no machine is waited for
    if step and step['kind'] == 'command':
        words += [word for word in step.get('needs') or [] if word not in words]
    elif goes_outside(here, Wish(ticket, KAIROS, _role_for(here.settings, ticket))):
        return None
    fit = [m for m in every if _has(m, tuple(words))]
    if not fit or any(m['on'] for m in fit):
        return None
    return ('off', ' and '.join(words), *sorted(m['name'] for m in fit))


def _groups(store: Store, here: Scene, every: list[Row], stuck: Stuck) -> list[tuple[Cause, Stuck, int]]:
    """Each cause, with the tickets that have it themselves and how many more wait for those. A ticket that
    waits for others is counted with the ticket at the end of its chain when that one's cause is shared: a
    machine that is off, or the same failure on two tickets or more. Else its cause is that ticket."""
    own: dict[Cause, Stuck] = {}
    cause_of: dict[str, Cause] = {}
    for ticket, why in stuck:
        cause = cause_of[ticket['key']] = _cause(store, here, every, ticket, why)
        own.setdefault(cause, []).append((ticket, why))
    behind: dict[Cause, int] = {}
    for cause in [cause for cause in own if cause[0] == 'ticket']:
        end = cause_of.get(cause[1])
        if end and (end[0] == 'off' or (end[0] == 'flow' and len(own[end]) > 1)):
            behind[end] = behind.get(end, 0) + len(own.pop(cause))
    return [(cause, list_, behind.get(cause, 0)) for cause, list_ in own.items()]


def _words(store: Store, here: Scene, every: list[Row], stuck: Stuck, since: float) -> str:
    """What is said: since when the project stood still, and its causes, the one that frees the most tickets
    first. A ticket at the end of a chain frees itself too."""
    order = sorted(
        _groups(store, here, every, stuck),
        key=lambda group: -len(group[1]) - group[2] - (group[0][0] == 'ticket'),
    )
    told = [_cause_words(store, here, *group) for group in order[:SHOWN]]
    return f'{here.project["name"]} has stood still since {_moment(since)}. ' + ' '.join(told)


def _cause_words(store: Store, here: Scene, cause: Cause, list_: Stuck, behind: int) -> str:
    count = len(list_) + behind
    first_ticket, first_why = list_[0]
    first = first_ticket['key']
    many = projects.counted(count, 'ticket')
    wait = 'waits' if count == 1 else 'wait'
    kind = cause[0]
    if kind == 'owner':
        return f'{first} waits for your answer.' if count == 1 else f'{many} wait for your answer.'
    if kind == 'ticket':
        root = cause[1]
        return f'{many} {wait} for {root}, {_root_words(store, here, root)}'
    if kind == 'flow':
        return _flow_words(store, here, cause, [ticket for ticket, _ in list_], behind)
    if kind == 'off' and behind and not cause[1]:  # the session of one is on it, and others wait for that one
        names = cause[2:]
        return f'{many} wait for {" and ".join(names)}, which {"is" if len(names) == 1 else "are"} off.'
    if kind == 'off':
        return f'{many} {wait} for {_need_words(cause[1], count)}, and {_off_words(list(cause[2:]))}.'
    said = f'its session {_session_words(store, first_ticket)}' if first_why is None else first_why.text
    return f'{first}: {said}' if count == 1 else f'{many} wait, the first of them {first}: {said}'


def _flow_words(store: Store, here: Scene, cause: Cause, stuck: list[Row], behind: int) -> str:
    """A phase stuck: on one ticket, the fault of that ticket; on more, with the same cause, of the flow.
    `behind`: how many more tickets wait for those."""
    _, state, at, how, sentence, trace = cause
    count = len(stuck)
    many = projects.counted(count, 'ticket')
    step = f'the step {_step_name(here, state, int(at))} of {here.title.get(state, state)}'
    what = 'could not run' if how == phases.UNABLE else 'failed three times'
    said = sentence.strip() if sentence.strip().endswith(('.', '!', '?')) else f'{sentence.strip()}.'
    progress = [phases.stuck_in(store, here.id, ticket['key']) or {} for ticket in stuck]
    asked = any(phases.open_ask(store, one.get('asked', '')) for one in progress)
    if count == 1:
        ask = ' You were asked what should happen to it.' if asked else ''
        return f'{stuck[0]["key"]} is stuck: {step} {what}: {said}{ask}'
    if trace:
        said += f' Its output ends the same each time: {_last_line(progress[0].get("ends", ""))}'
    ask = ' You were asked what should happen to them.' if asked else ''
    if behind:
        ask += f' {behind} more {"ticket waits" if behind == 1 else "tickets wait"} for them.'
    return (
        f'{step[0].upper()}{step[1:]} {what} for {many}, each with the same cause: {said}'
        f' This is a fault of the flow, not of each ticket.{ask}'
    )


def _last_line(ends: str) -> str:
    """The last line of an output that says something: not that of `make`, which only says that it stopped."""
    lines = ends.splitlines()
    line = next((one for one in reversed(lines) if not one.startswith('make')), lines[-1] if lines else '')
    return line if line.endswith(('.', '!', '?')) else f'{line}.'


def _session_of(store: Store, ticket: Row) -> Row:
    one = store.one('SELECT state, waiting FROM sessions WHERE id = ?', ticket['session'])
    return one or {'state': '', 'waiting': ''}


def _session_words(store: Store, ticket: Row) -> str:
    """What a session that is not at work waits for, after `its session` or `whose session`."""
    one = _session_of(store, ticket)
    if one['state'] == 'waiting':
        said = _short(' '.join((one['waiting'] or '').split()))
        if not said:
            return 'waits for you.'
        return f'waits for you: {said}' if said.endswith(('.', '!', '?')) else f'waits for you: {said}.'
    if one['state'] == 'held':
        return 'is held, and goes on when its machine has a free place.'
    return 'is quiet.' if one['state'] == 'idle' else 'is not at work.'


def _root_words(store: Store, here: Scene, key: str) -> str:
    """What the ticket at the end of a chain waits for itself, as the rest of a sentence. Not a machine that
    is off: those behind it then have that cause too (`_groups`)."""
    root = tickets.get(store, here.id, key)
    if _asks_owner(store, here.id, key):
        return 'which waits for your answer.'
    if root['session']:
        return f'whose session {_session_words(store, root)}'
    why = floor_board._why_nobody(here, root)
    if why is None:
        return f'which stands in {here.title.get(root["state"], root["state"])}, where nobody starts it.'
    if stuck := phases.stuck_in(store, here.id, key):
        return f'which is stuck: {stuck["why"]}'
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
    return 'of a person' if step.get('kind') == 'person' else str(step.get('command') or 'of its agent')


def _moment(at: float) -> str:
    """A moment as the hub's clock says it: the hour today, else the day and the hour."""
    when = datetime.fromtimestamp(at)
    if when.date() == datetime.fromtimestamp(now()).date():
        return when.strftime('%H:%M')
    return f'{when.day} {when.strftime("%B, %H:%M")}'
