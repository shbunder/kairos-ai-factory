"""A phase with a command instead of an agent (KAI-321).

A machine runs the command, with no Claude session. When it succeeds the ticket goes on to the next phase;
when
it fails the ticket goes back to the phase the owner names there, with the output. The owner sets it in the
project's settings, `phases`: for each state in progress that has no agent, the command, its time limit, where
it runs (`where`: the ticket's own branch, or a fresh copy of the branch `branch`), the branch it moves (`to`,
checked afterwards: the work must be on it, whatever the exit code), the state a failure goes back to
(`back`),
and whether one ticket at a time runs (`one_at_a_time`), over all machines together.

The hub gives the turn: `tick` starts the command of the first waiting ticket of the phase, once no other
command of that phase is open on any machine. A machine that goes away with a command open keeps its turn: the
hub does not give it on by the clock, as the command may still be running. The turn ends when the machine
hands
in the outcome, which a runner does when it is back (`runner/command.py`, `resume`). A command that could not
run is tried again by the rules of a session that could not run: after 1, 5 and 15 minutes, three times at
most.

Nothing here runs anything: the machine runs the command, and this module decides from what it reports.
"""

from typing import Any

from kairos import hearing, landed, needs, projects, shares, tickets, tickets_move
from kairos.errors import Refused
from kairos.floor import commands
from kairos.floor.machines import one_machine
from kairos.floor.scene import Reason, Scene, Wish
from kairos.floor.shared import PAUSES, RETRIES, _job
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER

PHASE = 'phase'  # the rule of a ticket whose phase has a command: no agent starts on it
GRACE = (
    90.0  # seconds the machines have to see what a command that moves a branch pushed, before it is judged
)
OUTPUT = 2000  # the most characters of a command's output that go on the ticket


def tick(store: Store) -> None:
    """One round of the clock: first the outcomes that wait for the machines to see a branch, then the next
    command of each waiting ticket, where its turn comes. Only a project whose coordinator is on starts
    anything by itself, and only one that has a share of the work."""
    settle(store)
    for row in store.all('SELECT id FROM projects WHERE archived = 0 ORDER BY id'):
        project = row['id']
        try:
            one = projects.get(store, project)
        except Exception as problem:  # broken settings keep no command of the others: their own rules say so
            print(f'kairos: {project}: its settings do not read: {problem!r}', flush=True)
            continue
        settings = one['settings']
        if not settings['phases'] or not settings['coordinator'] or shares.of(store).get(project, 0) <= 0:
            continue
        waiting = sorted(tickets.board(store, OWNER, project), key=lambda t: (t['priority'], t['position']))
        for ticket in waiting:
            spec = projects.phase_of(settings, ticket['state'])
            if spec is None or ticket['session']:
                continue
            why, machine = _turn(store, one, ticket, spec)
            if not why and machine is not None:
                _give_command(store, one, ticket, spec, machine)


def reason(here: Scene, wish: Wish) -> Reason | None:
    """Why the ticket's phase does not run now, for the board and `why_not`. None when its phase has no
    command.
    Such a phase has no agent: the ticket is never started as a session."""
    spec = projects.phase_of(here.settings, wish.ticket['state'])
    if spec is None:
        return None
    why, _ = _turn(here.store, here.project, wish.ticket, spec)
    return Reason(PHASE, why or 'Its command starts when its turn comes.')


def _turn(store: Store, one: Row, ticket: Row, spec: Row) -> tuple[str, Row | None]:
    """Why the command of the ticket's phase does not start now, in words; or '' and the machine it starts on.
    The answer stays the same until the machines say something new."""
    project, key, state = one['id'], ticket['key'], ticket['state']
    open_ = _open(store, project, state)
    if mine := [row for row in open_ if row['payload'].get('ticket') == key]:
        return f'Its command runs on {_named(store, mine[0])} now.', None
    if spec['where'] == 'ticket' and not ticket['branch']:
        return 'It has no branch, so its command has nothing to run in.', None
    if spec['one_at_a_time'] and open_:
        first = open_[0]
        who, where = first['payload']['ticket'], _named(store, first)
        return f'{key} waits for {who}, whose command runs on {where} now.', None
    if said := _retry_wait(store, project, key, state):
        return said, None
    words = tuple(needs.of(one['settings'], ticket))
    if (machine := commands.fitting(store, one, words)) is None:
        return _no_machine(words), None
    return '', machine


def _retry_wait(store: Store, project: str, key: str, state: str) -> str:
    """Why a command that could not run is not tried again yet, or ''. As for a session that could not run:
    after 1, 5 and 15 minutes, three times at most (shared.PAUSES)."""
    count, last = _could_not_run_in_a_row(store, project, key, state)
    if count > RETRIES:  # the first try and three again, as for a session
        return (
            f'Its command could not run {count} times in a row, so it is not run again: the orchestrator or'
            ' the owner looks at it.'
        )
    if count and now() < last + PAUSES[count - 1]:
        return 'Its command could not run, so it is tried again after the pause.'
    return ''


def _no_machine(words: tuple[str, ...]) -> str:
    said = f', and have {" and ".join(words)}' if words else ''
    return (
        'No machine can run its command now: one must be on, take this repository, have the same version as'
        f' the factory, and not be under an install{said}.'
    )


def _named(store: Store, row: Row) -> str:
    """The name of the machine a command runs on; and that it is away, when it is."""
    machine = one_machine(store, row['machine'])
    if machine['on']:
        return machine['name']
    return f'{machine["name"]}, which is away: its command counts until it hands in its result'


def _open(store: Store, project: str, state: str) -> list[Row]:
    """The commands of this phase not handed in yet, waiting for their machine or taken by it, in order."""
    rows = [
        row
        for job_state in (*hearing.OFFERED, *hearing.IN_HAND)
        for row in store.all(
            "SELECT id, machine, state, payload, rowid FROM jobs WHERE kind = 'command' AND state = ?",
            job_state,
        )
    ]
    rows.sort(key=lambda row: row['rowid'])
    return [
        row
        for row in rows
        if row['payload'].get('project') == project and row['payload'].get('state') == state
    ]


def _could_not_run_in_a_row(store: Store, project: str, key: str, state: str) -> tuple[int, float]:
    """How many of the newest commands of this ticket and phase could not run one after the other, and when
    the newest of them was handed in."""
    count, last = 0, 0.0
    for row in store.all(
        "SELECT payload, finished FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed')"
        ' ORDER BY rowid DESC LIMIT 200'
    ):
        given = row['payload']
        if given.get('project') != project or given.get('ticket') != key or given.get('state') != state:
            continue
        if (given.get('result') or {}).get('outcome') != 'could not run':
            break
        if not count:
            last = row['finished'] or 0.0
        count += 1
    return count, last


def _give_command(store: Store, one: Row, ticket: Row, spec: Row, machine: Row) -> str:
    """The command goes to the machine that can run it. It runs in the ticket's branch, or in a fresh copy of
    the branch the phase names: then the script of that branch is the one that runs. KAIROS_TO is the
    branch it moves, when it moves one."""
    key = ticket['key']
    payload: dict[str, Any] = {
        'project': one['id'],
        'repo': one['repo'],
        'base': one['settings']['branch'],
        'ref': spec['branch'] if spec['where'] == 'fresh' else ticket['branch'],
        'command': spec['command'],
        'minutes': spec['minutes'],
        'tickets': key,
        'branches': ticket['branch'] or '',
        'to': spec.get('to', ''),
        'ticket': key,
        'state': ticket['state'],
        'back': spec['back'],
    }
    return _job(store, machine['id'], 'command', '', payload)


def outcome(store: Store, job: str) -> None:
    """What came of a command of a ticket's phase, once its machine handed it in (`jobs.finished`). A command
    that could not run moves nothing: `_turn` decides when it is tried again. A command that succeeded and
    moves a branch is judged in `settle`, once the machines have seen what it pushed."""
    row = store.one('SELECT * FROM jobs WHERE id = ?', job)
    if row is None or not row['payload'].get('ticket') or row['state'] not in ('done', 'failed'):
        return
    given = row['payload']
    result = given.get('result') or {}
    if result.get('outcome') == 'could not run':
        return
    if result.get('outcome') == 'success' and given.get('to'):
        store.set('jobs', {'id': job}, payload={**given, 'verdict': 'pending'})
        return
    ok = result.get('outcome') == 'success'
    _judged(store, row, ok, result.get('sentence', ''), result.get('output', ''))


def settle(store: Store) -> None:
    """Judges the commands that succeeded and moved a branch: the work must be on that branch as the machines
    see it. Until they have seen it the command waits, GRACE seconds at most; then it did not succeed."""
    at = now()
    for row in store.all(
        "SELECT id, payload, finished FROM jobs WHERE kind = 'command' AND state = 'done' ORDER BY rowid DESC"
        ' LIMIT 200'
    ):
        given = row['payload']
        if given.get('verdict') != 'pending' or not tickets.is_key(given['ticket']):
            continue
        try:
            ticket = tickets.get(store, given['project'], given['ticket'])
        except Refused:  # the ticket is gone: nothing to move, and the other commands are judged all the same
            store.set('jobs', {'id': row['id']}, payload={**given, 'verdict': 'judged'})
            continue
        differs = landed.differences(store, given['project'], ticket, onto=given['to'])
        if differs and at - (row['finished'] or 0) < GRACE:
            continue
        result = given['result']
        if not differs:
            store.set('jobs', {'id': row['id']}, payload={**given, 'verdict': 'judged'})
            _judged(store, row, True, result['sentence'], result['output'])
            continue
        sentence = (
            f'The command exited with code 0, but its work is not on {given["to"]}: {" ".join(differs)}'
        )
        failed = {**result, 'outcome': 'failed', 'sentence': sentence}
        store.set(
            'jobs',
            {'id': row['id']},
            state='failed',
            error=sentence,
            payload={**given, 'verdict': 'judged', 'result': failed},
        )
        _judged(
            store, store.one('SELECT * FROM jobs WHERE id = ?', row['id']), False, sentence, result['output']
        )


def _judged(store: Store, row: Row, ok: bool, sentence: str, output: str) -> None:
    """Moves the ticket of a command that is judged: on when it succeeded, back when it did not. A ticket that
    was moved meanwhile stays where it is, and the ticket says so."""
    given = row['payload']
    project, key, state = given['project'], given['ticket'], given['state']
    target = _next_state(store, project, state) if ok else given['back']
    text = sentence if ok else f'The command of {state} failed: {sentence}'
    try:
        moved = tickets_move.by_phase(
            store, project, key, state, target, text, '' if ok else output[-OUTPUT:]
        )
    except Refused as no:  # the flow does not allow the move: the ticket says so, and stands where it is
        said = f'Its command ended, but Kairos cannot move it: {no.said}'
        tickets.note(store, project, key, 'comment', said, KAIROS)
        return
    if not moved:
        tickets.note(
            store, project, key, 'comment', 'Its command ended, and the ticket was moved meanwhile.', KAIROS
        )


def _next_state(store: Store, project: str, state: str) -> str:
    states = projects.get(store, project)['settings']['states']
    ids = [s['id'] for s in states]
    return states[ids.index(state) + 1]['id']
