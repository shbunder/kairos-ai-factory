"""A phase of steps (KAI-316), and a phase with one command (KAI-321).

A phase holds ordered steps: an agent (the state's agent, a session), a command (a machine runs it, with no
session) or a person (their yes is waited for). They run from top to bottom and stop at the first that does
not succeed. When every step succeeded, the ticket goes on to the next state. A failed step sends the ticket
back to the state the owner names (`back`), with the report: at most twice for one ticket and phase. The third
failure is handed to the orchestrator, which chooses one thing (`orchestrator.choose_after_failure`); the
owner is asked when it has not chosen within CHOOSE_FOR (`ask_if_unchosen`). A result counts only for its
commit: when the branch has a new commit, the results of the phase are void and its steps run again; the count
is not reset. A ticket sent back waits for a new commit, or for its agent to hand in success on the same one:
a check can fail by chance, and then there is nothing to repair. That commit is judged again, and its failures
still count. An agent's result counts once, for the state it was handed in for (`step_ended`).

A command step runs on a machine, with the exact commit of the step before it, so the next machine judges what
the last one did. Progress is kept on the ticket (`tickets.phase_steps`, see `_progress`).

The owner sets the phases in the project's settings, `phases`, per state in progress: either `steps` and
`back`, or, as before, one command with its time limit, where it runs (`where`), the branch it moves (`to`),
`back` and `one_at_a_time`. See `projects.steps_of`.

A command in a fresh copy takes up to `together` tickets in one run (KAI-364, `_together`): the first that
wait there when it is free, and that one machine can run it for. It never waits for more. When that run fails,
it has judged none of them: each then runs alone (`alone`, `_may_join`), and only that counts. What a run
keeps of its group is in floor/groups.py.

The hub gives the turn: `tick` starts the command of the first waiting ticket whose current step is a command,
once no other command of that phase is open on any machine. A machine that goes away with a command open keeps
its turn: the hub does not give it on by the clock, as the command may still be running. The turn ends when
the machine hands in the outcome, which a runner does when it is back (`runner/command.py`, `resume`), or when
the machine is removed from the factory (`sessions.leave`). A command that moves a branch keeps its turn until
a machine has looked at the server after it ended (`settle`). A command that could not run is tried again by
the rules of a session that could not run: after 1, 5 and 15 minutes, three times at most; then it is handed
to the orchestrator as a third failure is (`_hand_over`).

A step that is a person asks for a yes on the commit the ticket stands on (KAI-378, floor/yes.py), and so does
a landing that changes a file the owner named (KAI-318). No session and no job waits for the answer: the
round of the clock reads it (`owner_answers`). A yes counts for that commit only. A no sends the ticket back
with the words, and is no failure: the person judged, so it does not count towards the third.

An open question to the owner about the ticket holds its next command, as it holds a session (holds.py). A
command that runs already goes on.

Nothing here runs anything: the machine runs the command, and this module decides from what it reports.
"""

import re
from typing import Any

from kairos import asks, hearing, holds, landed, needs, projects, shares, tickets, tickets_group, tickets_move
from kairos.errors import Refused
from kairos.floor import commands, groups, looks, returned, yes
from kairos.floor.machines import WORKS_WITH, machine_name, one_machine
from kairos.floor.scene import Reason, Scene, Wish
from kairos.floor.shared import CHOOSE_FOR, PAUSES, RETRIES, _job, apart
from kairos.floor.yes import NO, YES, Wanted
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER, Who

PHASE = 'phase'  # the rule of a ticket whose phase has a command or an agent step: see `reason`
# seconds the machines get to see what an agent pushed, before a commit sent back is judged again, where its
# runner said no commit at its end (`_blocked`)
GRACE = 90.0
OUTPUT = 2000  # the most characters of a command's output that go on the ticket
SENT_BACK = 2  # failures of one phase that send the ticket back by itself; the next one is the orchestrator's
ENDS, LINE = 20, 200  # lines of the failed step's output that the ticket keeps, and signs of each
WHY = 300  # signs of the failure's sentence that the ticket keeps, for the question the owner is asked
THIRD, UNABLE = 'failed the third time', 'could not run'  # why a ticket is handed to the orchestrator: `how`

# How a move begins that sends a ticket back because a step of its phase failed. The page's History reads it.
STEP_FAILED = re.compile(r'The step of \S+ failed: ')


def tick(store: Store) -> None:
    """One round of the clock: first the outcomes that wait for the machines to see a branch, then the next
    command of each waiting ticket, where its turn comes. Only a project whose coordinator is on starts
    anything by itself, and only one that has a share of the work."""
    settle(store)
    owner_answers(store)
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
            if projects.phase_of(settings, ticket['state']) is not None and not ticket['session']:
                _go_on(store, project, ticket['key'], waiting)


def _go_on(store: Store, project: str, key: str, waiting: list[Row]) -> None:
    """One waiting ticket's part of the round: its command is given, when its turn has come. Read again,
    decided and given in one change: a result may have come in since the round read the board, and have sent
    the ticket back (KAI-396)."""
    with store.change():
        if (here := _in_phase(store, project, key)) is None or not here[0]['settings']['coordinator']:
            return
        _unable(store, *here)
        _look_for_push(store, *here)
        _ask_for_yes(store, *here)
        _waited(store, *here)
        if (here := _in_phase(store, project, key)) is None:
            return  # what was looked at just now sent it back
        why, machine = _turn(store, *here)
        if not why and machine is not None:
            _give_together(store, *here, [other['key'] for other in waiting], machine)


def _in_phase(store: Store, project: str, key: str) -> tuple[Row, Row, Row] | None:
    """The project, the ticket and its phase as they are now. None when the ticket is gone, stands in no
    phase, has a session, or goes where the first ticket of its group goes. It is asked inside the change
    that acts on it."""
    one = projects.get(store, project)
    ticket = store.one('SELECT * FROM tickets WHERE project = ? AND key = ?', project, key)
    if ticket is None or ticket['session'] or tickets_group.follows(ticket):
        return None
    spec = projects.phase_of(one['settings'], ticket['state'])
    return None if spec is None else (one, ticket, spec)


def _give_together(store: Store, one: Row, ticket: Row, spec: Row, waiting: list[str], machine: Row) -> None:
    """The command starts for this ticket, and for those that can start with it now. `waited`: how many could
    start on this step at this moment, whether they are taken or not. The others are read again too, inside
    the change: a result may have moved one of them since the round read the board (KAI-396)."""
    at = _current(store, one['id'], ticket, spec)
    now = {
        row['key']: row
        for row in store.all(
            'SELECT * FROM tickets WHERE project = ? AND state = ?', one['id'], ticket['state']
        )
    }
    ready = [
        other
        for other in (now[key] for key in waiting if key in now and key != ticket['key'])
        if not other['session']
        and not tickets_group.follows(other)
        and _current(store, one['id'], other, spec) == at
        and not _turn(store, one, other, spec)[0]
    ]
    group, machine = _together(store, one, projects.steps_of(spec)[at], ticket, ready, machine)
    _give_command(store, one, group, spec, machine, waited=1 + len(ready))


def _together(
    store: Store, one: Row, step: Row, first: Row, ready: list[Row], machine: Row
) -> tuple[list[Row], Row]:
    """The tickets one run takes, in the order they stand, and the machine for all of them. One is left out
    when no machine has what it needs and what those before it need."""
    group = [first]
    if not _may_join(store, one['id'], first):
        return group, machine
    for other in ready:
        if len(group) >= projects.together_of(step):
            break
        if not _may_join(store, one['id'], other):
            continue
        fits = commands.fitting(store, one, groups.needed(one['settings'], step, [*group, other]))
        if fits is not None:
            group.append(other)
            machine = fits
    return group, machine


def _may_join(store: Store, project: str, ticket: Row) -> bool:
    """Whether a ticket may share its run of a command in a fresh copy. Not one without a branch; nor one of
    a group that failed, on the commit it had then. One that a step before passed on may: the fresh copy runs
    its own branch, and the run judges the commit that step passed on (`_judges`, KAI-402)."""
    alone = _progress_now(store, project, ticket['key'], ticket['state'])['alone']
    failed = alone.get('state') == ticket['state'] and alone.get('head') == _judges(store, project, ticket)
    return bool(ticket['branch']) and not failed


def _judges(store: Store, project: str, ticket: Row) -> str:
    """The commit of the ticket that a command in a fresh copy judges: the one a step before it in the phase
    passed on, else the branch as the machines last saw it. A newer commit voids its outcome (`_moved_on`)."""
    progress = _progress_now(store, project, ticket['key'], ticket['state'])
    return progress['commit'] or _head(store, project, ticket)


def reason(here: Scene, wish: Wish) -> Reason | None:
    """Why the ticket's phase does not run now, for the board and `why_not`. None when its phase has nothing
    to wait for: no phase, or an agent step that may start (the sessions start that agent, not this module).
    A command, a person, or a hold is a reason: such a ticket is never started as a session."""
    spec = projects.phase_of(here.settings, wish.ticket['state'])
    if spec is None:
        return None
    if projects.steps_of(spec)[_current(here.store, here.id, wish.ticket, spec)]['kind'] == 'agent':
        blocked = _blocked(here.store, here.id, wish.ticket, wish.ticket['state'], 'agent')
        return Reason(PHASE, blocked) if blocked else None
    why, _ = _turn(here.store, here.project, wish.ticket, spec)
    return Reason(PHASE, why or 'Its command starts when its turn comes.')


def _turn(store: Store, one: Row, ticket: Row, spec: Row) -> tuple[str, Row | None]:
    """Why the command of the ticket's current step does not start now, in words; or '' and the machine it
    starts on. The answer stays the same until the machines say something new."""
    project, state = one['id'], ticket['state']
    current = projects.steps_of(spec)[_current(store, project, ticket, spec)]
    if current['kind'] == 'agent':
        return '', None  # the state's agent starts by the sessions' own rules
    if current['kind'] == 'wait':  # it judges nothing, so only a ticket handed to the orchestrator holds it
        stuck = _blocked(store, project, ticket, state, 'agent')
        return stuck or _wait_why(store, one, ticket, current), None
    if blocked := _blocked(store, project, ticket, state, current['kind']):
        return blocked, None
    if (waits := _yes_waits(store, one, ticket, spec)) or current['kind'] == 'person':
        return waits or 'The yes is there: the ticket goes on in a moment.', None
    return _command_turn(store, one, ticket, current, _open(store, project, state))


def _wait_why(store: Store, one: Row, ticket: Row, step: Row) -> str:
    """What a step that waits until the ticket's work is on a branch says now (KAI-320)."""
    if landed.is_on(store, one['id'], ticket, step['on']):
        return f'Its work is on {step["on"]}: the ticket goes on in a moment.'
    if not ticket['branch']:
        return f'It has no branch, so no work of it can come on {step["on"]}.'
    return f'It waits until its work is on {step["on"]}, as the machines see it.'


def _waited(store: Store, one: Row, ticket: Row, spec: Row) -> None:
    """A step that waits succeeds once the machines see all of the ticket's work on its branch. Kairos moves
    nothing there: a command of the project does, as a job that moves that branch (KAI-320)."""
    project, key, state = one['id'], ticket['key'], ticket['state']
    step = projects.steps_of(spec)[_current(store, project, ticket, spec)]
    if step['kind'] != 'wait' or _progress_now(store, project, key, state)['stuck'] == state:
        return
    if landed.is_on(store, project, ticket, step['on']):
        sentence = f'Its work is on {step["on"]}, as the machines see it.'
        _step_done(store, project, key, state, True, sentence, '', _head(store, project, ticket))


def _command_turn(
    store: Store, one: Row, ticket: Row, current: Row, open_: list[Row]
) -> tuple[str, Row | None]:
    """The turn of a command step that is not held: its machine, its branch, its place in line, its pause."""
    key = ticket['key']
    if mine := [row for row in open_ if key in groups.keys_of(row['payload'])]:
        others = groups.others(mine[0]['payload'], key)
        together = f', together with {groups.said(others)},' if others else ''
        return f'Its command{together} {_doing(store, mine[0])}.', None
    numbers = holds.holding(store, one['id']).get(key)
    if numbers or (current['where'] == 'ticket' and not ticket['branch']):
        no_branch = 'It has no branch, so its command has nothing to run in.'
        return holds.waits(key, numbers) if numbers else no_branch, None
    if current['one_at_a_time'] and open_:
        return (
            f'{key} waits for {groups.said(groups.keys_of(open_[0]["payload"]))}, whose command'
            f' {_doing(store, open_[0])}.',
            None,
        )
    if said := _retry_wait(store, one['id'], ticket):
        return said, None
    words = tuple(needs.of_command(one['settings'], ticket, current))
    if (machine := commands.fitting(store, one, words)) is None:
        return _no_machine(words), None
    return '', machine


def _blocked(store: Store, project: str, ticket: Row, state: str, kind: str) -> str:
    """Why the ticket's phase waits now for a step of this kind ('agent', 'command' or 'person'). Handed to
    the orchestrator (`stuck`), it waits for every step. A command or a person that judged its commit, and
    sent the ticket back, waits for a new commit, or for its agent to say that this one is right (`right`, see
    `_step_done`). That agent's runner says on which commit its folder stood when it ended (`on`): the same
    commit is judged again at once; another one first waits until the machines name it, or until one that was
    asked to look says that the server does not have it (`_look_for_push`, KAI-382). Only where its runner
    said no commit, as one from before, do the machines get GRACE seconds. Its agent repairs meanwhile. ''
    when nothing holds it."""
    progress = _progress_now(store, project, ticket['key'], state)
    if progress['stuck'] == state:
        how = 'its command could not run' if progress['how'] == UNABLE else f'{state} failed three times'
        if open_ask(store, progress['asked']):
            return f'It waits for the owner: {how}, and the owner was asked what next.'
        return f'It waits for the orchestrator: {how}, and the orchestrator chooses what comes next.'
    hold = progress['hold']
    if kind == 'agent' or hold.get('state') != state or not hold.get('commit'):
        return ''
    if _head(store, project, ticket) not in ('', hold['commit']):
        return ''  # a new commit: it is judged
    return _sent_back(hold)


def _sent_back(hold: Row) -> str:
    """Why a commit that was sent back is not judged again yet, while the machines still name it (`_blocked`);
    '' when it is judged now."""
    on = str(hold.get('on') or '')
    if hold.get('right') and on == hold['commit']:
        return ''  # its agent changed nothing: the same commit is judged again
    if hold.get('right') and on:
        return (
            f'It waits until the machines see commit {on[:7]} on the server: its agent handed in success on'
            ' it. That commit is judged then. When the server does not have it, the ticket goes back.'
        )
    if hold.get('right') and now() - hold['right'] >= GRACE:
        return ''
    return (
        'It waits for a new commit: it was sent back on the commit it has. That one is judged again once'
        ' its agent has handed in success on it.'
    )


def _look_for_push(store: Store, one: Row, ticket: Row, spec: Row) -> None:
    """Ends the wait for a commit that an agent handed in on after its ticket was sent back, and that the
    machines do not name (`_sent_back`). It may never have reached the server, as when its push was refused.
    So the machines that are on are asked to look, in a job made after that hand-in, and the first that did
    decides (KAI-382): the server still has the commit that was sent back, or no such branch, and the ticket
    goes back with that reason, a failure that counts; or it has a new commit, and that one is judged."""
    project, key, state = one['id'], ticket['key'], ticket['state']
    if projects.steps_of(spec)[_current(store, project, ticket, spec)]['kind'] == 'agent':
        return
    progress = _progress_now(store, project, key, state)
    hold = progress['hold']
    on, old = str(hold.get('on') or ''), hold.get('commit')
    waits = hold.get('state') == state and hold.get('right') and old and on not in ('', old)
    if not waits or progress['stuck'] == state or _head(store, project, ticket) not in ('', old):
        return
    branch, of = ticket['branch'], f'{project} {key} {hold["right"]}'
    asked = looks.asked_about(store, of)
    # A machine that looked and said no commit is one of before KAI-382: it reported its branches after its
    # look, and those still name the old one.
    saw = [(row['machine'], row['payload'].get('server')) for row in asked if row['state'] == 'done']
    if not saw:
        if not looks.still_looks(store, asked):
            about = {'of': of, 'branches': branch, 'to': one['settings']['branch'], 'head': ''}
            looks.ask_again(store, project, asked, about)
        return
    machine, looked = saw[0]
    there = looked['commit'] if looked else old
    if there not in ('', old):
        progress['hold'] = {}
        store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
        return
    stands = f'{branch} is at commit {there[:7]} there' if there else f'{branch} is not there'
    sentence = (
        f'Its agent handed in success on commit {on[:7]}, but that is not what the server has: {stands}, as'
        f' {machine_name(store, machine)} saw it after that. The commit has to be pushed first.'
    )
    _step_done(store, project, key, state, False, sentence, '', old)


def _current(store: Store, project: str, ticket: Row, spec: Row) -> int:
    """The index of the step the ticket is at, in its phase."""
    progress = _progress_now(store, project, ticket['key'], ticket['state'])
    return min(progress['at'], len(projects.steps_of(spec)) - 1)


def _head(store: Store, project: str, ticket: Row) -> str:
    """The commit of the ticket's branch as the machines last saw it; '' when none has reported it."""
    return commands.head_of(store, project, ticket['branch']) if ticket['branch'] else ''


def _read(store: Store, project: str, key: str) -> Row:
    row = store.one('SELECT phase_steps FROM tickets WHERE project = ? AND key = ?', project, key)
    return dict((row or {})['phase_steps'] or {}) if row else {}


def _progress(raw: Row, state: str) -> Row:
    """Where the ticket is in its phase: the step it is at, the commit that step's result came on, the
    failures of each phase (kept across states), the hold after a send-back, and the state it is stuck in.
    A step is counted in the state the progress was kept for; in another state it starts again at the first.
    `since`: when it was last handed to the orchestrator (stuck, or the owner's answer); `asked`: the question
    the owner was asked about it; `why`: the failure's sentence; `failed_on`: the commit of the last failure;
    `failed_at`: the step that failed; `ends`: the last lines of its output, by which the same failure on two
    tickets is known (floor/standstill.py); `how`: THIRD or UNABLE; `tried`: when somebody last chose for it:
    what could not run before that no longer counts; `person`: the owner's question about a landing's commit,
    as a version before KAI-378 kept it: only read (`yes.latest`). `seen`: the commits, with a space
    between, that machines named for the branch when the step's result came and that its commit builds on, as
    when they had not yet reported the push (KAI-357): the branch at one of them has no new commit.
    `void`: the commit of the step's result and the other commit that made it void, until a step passes
    again. `alone`: the state and the branch's commit of a
    ticket whose group failed: on that commit it runs alone (`_may_join`). `returned`: the last step that did
    not succeed, as its next builder is told it (floor/returned.py).
    """
    fresh = raw.get('state') == state
    return {
        'state': state,
        'at': int(raw.get('at', 0)) if fresh else 0,
        'commit': str(raw.get('commit', '')) if fresh else '',
        'stuck': str(raw.get('stuck', '')),
        'fails': {str(k): int(v) for k, v in (raw.get('fails') or {}).items()},
        'hold': dict(raw.get('hold') or {}),
        'since': float(raw.get('since') or 0.0),
        'asked': str(raw.get('asked') or ''),
        'why': str(raw.get('why') or ''),
        'how': str(raw.get('how') or THIRD),
        'failed_at': int(raw.get('failed_at') or 0),
        'ends': str(raw.get('ends') or ''),
        'tried': float(raw.get('tried') or 0.0),
        'failed_on': str(raw.get('failed_on') or ''),
        'person': dict(raw.get('person') or {}),
        'seen': str(raw.get('seen') or '') if fresh else '',
        'void': dict(raw.get('void') or {}) if fresh else {},
        'alone': dict(raw.get('alone') or {}),
        'returned': dict(raw.get('returned') or {}),
    }


def progress_of(store: Store, project: str, key: str, state: str) -> Row:
    """The progress of a ticket in its phase, as the page shows it (floor/flow.py)."""
    return _progress_now(store, project, key, state)


def _progress_now(store: Store, project: str, key: str, state: str) -> Row:
    """The progress of the ticket in `state`, kept up to date: when the branch has a commit the step's result
    did not come on, the results of the phase are void and it starts again at its first step. An older
    commit a machine named when the result came (`seen`) is no new one: it may report a push later than its
    agent hands its result in. Once the machines name the result's own commit, an older one counts as old only
    as long as a machine still names it: that one has not looked since (KAI-438). Put back on it later, the
    branch did move."""
    raw = _read(store, project, key)
    progress = _progress(raw, state)
    branch = store.one('SELECT branch FROM tickets WHERE project = ? AND key = ?', project, key)
    head = commands.head_of(store, project, branch['branch']) if branch and branch['branch'] else ''
    if progress['at'] and progress['commit'] and head == progress['commit']:
        still = commands.named_for(store, project, branch['branch'])
        progress['seen'] = ' '.join(one for one in progress['seen'].split() if one in still)
    elif progress['at'] and progress['commit'] and head and head not in progress['seen'].split():
        # Void: a new commit, its steps run again; the count stays.
        progress['void'] = {'commit': progress['commit'], 'head': head}
        progress.update(at=0, commit='', seen='')
    if progress != _progress(raw, state) or raw.get('state') != state:
        store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
    return progress


def _retry_wait(store: Store, project: str, ticket: Row) -> str:
    """Why a command that could not run is not tried again yet, or ''. As for a session that could not run:
    after 1, 5 and 15 minutes, three times at most (shared.PAUSES)."""
    count, last, _, _ = _could_not_run_in_a_row(store, project, ticket)
    if count > RETRIES:  # the first try and three again, as for a session
        return (
            f'Its command could not run {count} times in a row, so it is not run again: the orchestrator or'
            ' the owner looks at it.'
        )
    if count and now() < last + PAUSES[count - 1]:
        return 'Its command could not run, so it is tried again after the pause.'
    return ''


def _unable(store: Store, one: Row, ticket: Row, spec: Row) -> None:
    """A command that could not run, and is not tried again, is handed to the orchestrator as a third failure
    is: it chooses, or else the owner is asked. Once: the choice starts the count again (`unstick`)."""
    progress = _progress_now(store, one['id'], ticket['key'], ticket['state'])
    if progress['stuck'] == ticket['state'] or projects.steps_of(spec)[progress['at']]['kind'] != 'command':
        return
    count, _, sentence, output = _could_not_run_in_a_row(store, one['id'], ticket)
    if count > RETRIES:
        said = f'Its command could not run {count} times in a row: {sentence}'
        progress['failed_at'] = progress['at']
        judged = _judges(store, one['id'], ticket)
        progress['returned'] = returned.of(
            one['settings'], ticket['state'], progress['at'], judged, said, output
        )
        _hand_over(store, one['id'], ticket['key'], ticket['state'], progress, UNABLE, said, output)


def _no_machine(words: tuple[str, ...]) -> str:
    said = f', and have {" and ".join(words)}' if words else ''
    return (
        f'No machine can run its command now: one must be on, take this repository, {WORKS_WITH}, and not be'
        f' under an install{said}.'
    )


def _doing(store: Store, row: Row) -> str:
    """What an open command does now: it runs, or it is over and waits to be judged (`settle`)."""
    if row['payload'].get('verdict') == 'pending':
        return (
            f'is over, and waits until a machine has looked at the server since, to see its work on'
            f' {row["payload"]["to"]}'
        )
    return f'runs on {_named(store, row)} now'


def _named(store: Store, row: Row) -> str:
    """The name of the machine a command runs on; and that it is away, when it is."""
    machine = one_machine(store, row['machine'])
    if machine['on']:
        return machine['name']
    return f'{machine["name"]}, which is away: its command counts until it hands in its result'


def _open(store: Store, project: str, state: str) -> list[Row]:
    """The commands of this phase that are not over, in order: waiting for their machine, taken by it, or
    handed in and waiting until a machine has looked at the server since (`settle`)."""
    rows = [
        row
        for job_state in (*hearing.OFFERED, *hearing.IN_HAND)
        for row in store.all(
            "SELECT id, machine, state, payload, rowid FROM jobs WHERE kind = 'command' AND state = ?",
            job_state,
        )
    ]
    rows += _pending(store)
    rows.sort(key=lambda row: row['rowid'])
    return [
        row
        for row in rows
        if row['payload'].get('project') == project and row['payload'].get('state') == state
    ]


def open_commands(store: Store, project: str, state: str) -> list[Row]:
    """The commands of this phase that are not over, for the board (floor/way.py): see `_open`."""
    return _open(store, project, state)


def runs_now(store: Store, project: str, key: str, state: str) -> bool:
    """Whether a command of the ticket's phase is open for it."""
    return any(key in groups.keys_of(row['payload']) for row in _open(store, project, state))


def _pending(store: Store) -> list[Row]:
    """The commands of phases that succeeded and moved a branch, and are not judged yet. Those of a line of
    the schedule are not here: it judges its own (`commands.settle_moves`)."""
    return [
        row
        for row in store.all(
            "SELECT *, rowid FROM jobs WHERE kind = 'command' AND state = 'done'"
            " AND json_extract(payload, '$.verdict') = 'pending' ORDER BY rowid"
        )
        if row['payload'].get('ticket')
    ]


def _could_not_run_in_a_row(store: Store, project: str, ticket: Row) -> tuple[int, float, str, str]:
    """How many of the newest commands of this ticket in its phase could not run one after the other, since
    somebody last chose for it; when the newest of them was handed in, what it said, and its output."""
    key, state = ticket['key'], ticket['state']
    tried = _progress(_read(store, project, key), state)['tried']
    count, last, said, output = 0, 0.0, '', ''
    for row in store.all(
        "SELECT payload, created, finished FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed')"
        ' ORDER BY rowid DESC LIMIT 200'
    ):
        given = row['payload']
        if given.get('project') != project or given.get('ticket') != key or given.get('state') != state:
            continue
        result = given.get('result') or {}
        if result.get('outcome') != 'could not run' or row['created'] <= tried:
            break
        if not count:
            last, said = row['finished'] or 0.0, result.get('sentence', '')
            output = str(result.get('output') or '')
        count += 1
    return count, last, said, output


def _give_command(
    store: Store, one: Row, group: list[Row], spec: Row, machine: Row, *, waited: int = 1
) -> str:
    """The current step's command goes to the machine that can run it, for one ticket or a group. It runs in
    the ticket's branch, or in a fresh copy of the branch the step names: then the script of that branch is
    the one that runs. KAIROS_TO is the branch it moves, when it moves one. `commit`: in the ticket's branch,
    the exact commit the step before it passed on, when there is one: the machine checks that commit out, so
    it judges what that step did. In a fresh copy none: checked out over it, the ticket's commit would run its
    own script in place of that of the branch named (KAI-402). `head` then says what it judges."""
    ticket, key = group[0], group[0]['key']
    progress = _progress_now(store, one['id'], key, ticket['state'])
    steps = projects.steps_of(spec)
    step = steps[progress['at']]
    fresh = step['where'] == 'fresh'
    payload: dict[str, Any] = {
        'project': one['id'],
        'repo': one['repo'],
        'base': one['settings']['branch'],
        'ref': step['branch'] if fresh else ticket['branch'],
        'command': step['command'],
        'minutes': step['minutes'],
        'tickets': _keys(store, one['id'], ticket),
        'branches': ticket['branch'] or '',
        'to': step.get('to', ''),
        'ticket': key,
        'state': ticket['state'],
        'back': spec['back'],
        'step': progress['at'],
        'steps': len(steps),
        'commit': '' if fresh else progress['commit'],
        # what it judges, when it runs in another branch: `_moved_on`
        'head': _judges(store, one['id'], ticket) if fresh else _head(store, one['id'], ticket),
        'waited': waited,
    }
    if len(group) > 1:
        payload |= {
            'ticket': '',  # no ticket's own: each gets its record of it (`groups.split`)
            'head': '',
            'tickets': ' '.join(_keys(store, one['id'], each) for each in group),
            'branches': ' '.join(dict.fromkeys(each['branch'] for each in group)),
            'group': [
                {'ticket': each['key'], 'branch': each['branch'], 'head': _judges(store, one['id'], each)}
                for each in group
            ],
        }
    return _job(store, machine['id'], 'command', '', payload)


def _keys(store: Store, project: str, ticket: Row) -> str:
    """What KAIROS_TICKETS names for this ticket: itself, or each ticket of the group it leads."""
    return ' '.join(tickets_group.keys_of(store, project, ticket['key']))


def outcome(store: Store, job: str) -> None:
    """What came of a command of a ticket's phase, once its machine handed it in (`jobs.finished`). A command
    that could not run moves nothing: `_turn` decides when it is tried again. A command that succeeded and
    moves a branch is judged in `settle`, once a machine has looked at the server after it ended."""
    row = store.one('SELECT * FROM jobs WHERE id = ?', job)
    if row is not None and row['payload'].get('group'):
        for its in groups.records(store, job):
            outcome(store, its)
        return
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
    """Judges the commands that succeeded and moved a branch: the ticket's work must be on that branch on the
    server. Judged only on what a machine saw of the server after the command ended (KAI-382): first what its
    own machine looked at as soon as it ended, handed in with its result (`server`); without that, what the
    machines that are on answer when they are asked to look now (`looks.differs`). Until one has, the command
    waits: a machine that is off, or looks only every few minutes, makes no landing fail."""
    for row in _pending(store):
        given = row['payload']
        try:
            ticket = tickets.get(store, given['project'], given['ticket'])
        except Refused:  # the ticket is gone: nothing to move, and the other commands are judged all the same
            store.set('jobs', {'id': row['id']}, payload={**given, 'verdict': 'judged'})
            continue
        differs = _differs(store, row, ticket)
        if differs is None:
            continue
        result = given['result']
        if not differs:
            store.set('jobs', {'id': row['id']}, payload={**given, 'verdict': 'judged'})
            commands.moved(store, given['project'], given['to'], looks.tip_seen(store, row))
            _judged(store, row, True, result['sentence'], result['output'], landed_=True)
            continue
        sentence = (
            f'The command exited with code 0, but its work is not on {given["to"]}: {" ".join(differs)}'
        )
        if given.get('with'):
            sentence += f' It ran together with {groups.said(given["with"])}, so it now runs alone.'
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


def _differs(store: Store, row: Row, ticket: Row) -> list[str] | None:
    """Why the work of a command that moved a branch is not on it, as a machine saw the server after the
    command ended (`looks.differs`); empty when it is all there; None while no machine has looked since."""
    given, branch = row['payload'], ticket['branch']
    if not branch:
        return []  # nothing to compare, as `landed.differences` says
    if branch == given['to']:
        return [f'Its branch is {branch}, the branch it moves itself: that does not show what was done.']
    return looks.differs(store, row, branch, given.get('head', '') if given.get('branches') == branch else '')


def told_past(store: Store, one: Row, past: Any) -> None:
    """The commits that the commit of a session's folder builds on, as its machine tells them at a turn's end.
    Kept are those that a machine names for its branch now: a machine that does has not seen the push yet.
    Each machine counts, not only the one the hub goes by now: that one may go off (KAI-438). Any other commit
    is somebody else's, and makes the result void (`_step_done`)."""
    named = commands.named_for(store, one['project'], one['branch']) if one['branch'] else set()
    older = [commit for commit in sorted(named) if commit in past[1:]] if type(past) is list else []
    store.set('sessions', {'id': one['id']}, builds_on=' '.join(older))


def step_ended(store: Store, one: Row) -> bool:
    """An agent's session on a ticket is over: what it handed in is the result of the ticket's step, when
    that step is an agent (KAI-316). A result that could not run is tried again by the sessions instead.
    A result counts once: a session that is woken up, answers and ends again has nothing new. True when its
    result was taken as its step's success: then it handed the ticket on."""
    if not one['project'] or not one['ticket']:
        return False
    kept = store.one('SELECT * FROM results WHERE session = ? AND counted = 0', one['id'])
    if kept is None:
        return False
    store.set('results', {'session': one['id']}, counted=1)
    if kept['outcome'] not in ('success', 'failed'):
        return False
    return _step_handed(store, one['project'], one['ticket'], kept)


def _step_handed(store: Store, project: str, key: str, kept: Row) -> bool:
    """An agent's result on a ticket: it is that of the step the ticket is at, when that step is an agent and
    the ticket still stands in the state the result was handed in for. A builder that is woken up during a
    review does not pass that review: its result is no result of another agent's phase."""
    row = store.one('SELECT state FROM tickets WHERE project = ? AND key = ?', project, key)
    if row is None or row['state'] != kept['state']:
        return False
    settings = projects.get(store, project)['settings']
    spec = projects.phase_of(settings, row['state'])
    if spec is None:
        return False
    builders = tickets.builder_roles(settings)
    if kept['role'] in builders and settings['workers'].get(row['state']) not in builders:
        return False
    if projects.steps_of(spec)[_current(store, project, {'key': key, **row}, spec)]['kind'] != 'agent':
        return False
    ok = kept['outcome'] == 'success'
    said = (kept['summary'], kept['report'], kept['commit_sha'])
    one = store.one('SELECT builds_on, last_commit FROM sessions WHERE id = ?', kept['session'])
    older, told = (one['builds_on'], one['last_commit']) if one else ('', '')
    _step_done(store, project, key, row['state'], ok, *said, older=older, told=told)
    return ok


def _moved_on(store: Store, given: Row, ticket: Row, commit: str) -> bool:
    """Whether the ticket's branch has a new commit since this command started, so its outcome says nothing of
    it. In the ticket's branch it judged `commit`; in a fresh copy of another it judged the branch as it was
    at its start (`head`). A machine may run a commit that the hub hears of only later: as long as the hub
    still sees what it saw at the start, nothing has moved."""
    started = given.get('head') or ''
    progress = _progress_now(store, given['project'], ticket['key'], ticket['state'])
    if started and progress['commit'] == started:
        return False  # the commit a step before passed on, and still the ticket's: `_progress_now` says so
    ran = commit if given.get('ref') == given.get('branches') else started
    head = _head(store, given['project'], ticket)
    return bool(ran and head) and head not in (ran, started)


def _judged(store: Store, row: Row, ok: bool, sentence: str, output: str, *, landed_: bool = False) -> None:
    """A command's outcome, judged: its step is over, on the commit it ran on. An outcome on a commit that the
    ticket's branch has left is void, a pass and a failure alike, and the phase runs again. So is a pass of a
    step the ticket has already left: the ticket stands where its newer step is, and that step runs again.
    `landed_`: the machines see all of the branch where the command put it, whatever commit it ran on."""
    given = row['payload']
    project, key, state = given['project'], given['ticket'], given['state']
    commit = str((given.get('result') or {}).get('commit') or '')
    ticket = store.one('SELECT key, state, branch FROM tickets WHERE project = ? AND key = ?', project, key)
    if ticket is None or ticket['state'] != state:
        return  # moved meanwhile: its outcome is kept with the job, and nothing moves
    progress = _progress_now(store, project, key, state)
    if not ok and given.get('of'):  # its group failed, or left its work out: that is no failure of its own
        progress['alone'] = {'state': state, 'head': given['head']}
        store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
        tickets.note(store, project, key, 'comment', f'Its step did not pass: {sentence}', KAIROS)
        store.tell(project, 'tickets')
        return
    left = ok and given.get('step') is not None and progress['at'] != given['step']
    if left or (not landed_ and _moved_on(store, given, ticket, commit)):
        if not left:
            progress.update(at=0, commit='')
            store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
        said = 'passed' if ok else 'failed'
        text = f'A step {said} on a commit its ticket no longer stands on: it is void, and runs again.'
        tickets.note(store, project, key, 'comment', text, KAIROS)
        return
    _step_done(store, given['project'], given['ticket'], given['state'], ok, sentence, output, commit)


def _step_done(
    store: Store, project: str, key: str, state: str, ok: bool, sentence: str, output: str, commit: str,
    *, older: str = '', told: str = '',
) -> None:  # fmt: skip
    """A step of the ticket's phase is over, on `commit`. A step that succeeded: the next one goes on, or
    after the last the ticket goes on. A step that failed: the ticket goes back to the state the phase names,
    with the report; the third failure of the phase is handed to the orchestrator, and the ticket stays where
    it is. `older`: the commits machines may still name for the branch, as `commit` builds on them. An agent's
    success on a commit the branch has left is void, after the last step too: the phase runs again (KAI-380).
    `told`: the commit an agent's runner said its folder stood on at its end, '' when it said none.
    """
    raw = store.one('SELECT state, branch FROM tickets WHERE project = ? AND key = ?', project, key)
    if raw is None or raw['state'] != state:
        return  # moved meanwhile: its step's result is kept in its results, and nothing moves
    settings = projects.get(store, project)['settings']
    spec = projects.phase_of(settings, state)
    if spec is None:
        return
    steps = projects.steps_of(spec)
    progress = _progress_now(store, project, key, state)
    # A commit is kept only for a step that ran on the ticket's own branch: the void rule compares with it.
    on_ticket = steps[progress['at']].get('where', 'ticket') == 'ticket'
    commit = commit if on_ticket else ''
    judged = commit or _judges(store, project, {'key': key, **raw})  # the ticket's commit, also of a landing
    if ok:
        if steps[progress['at']]['kind'] == 'agent' and progress['hold']:
            # Its agent says that the work is right: a commit that was sent back is judged once more. The
            # failures still count, so it ends at the third.
            progress['hold'] = {**progress['hold'], 'right': now(), 'on': told}
            store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
        head = _head(store, project, {'branch': raw['branch']})
        # Only a commit known to be older is no new one. Any other makes this result void at once.
        behind = list(dict.fromkeys([*older.split(), *progress['seen'].split()])) if commit else []
        older_ = head != commit and head in behind
        if progress['at'] + 1 < len(steps):
            past = returned.passed(progress['returned'], state, progress['at'])
            progress.update(
                at=progress['at'] + 1, commit=commit, seen=' '.join(behind), void={}, returned=past
            )
            store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
            store.tell(project, 'tickets')
            return
        agent = steps[progress['at']]['kind'] == 'agent'  # a command's commit is judged in `_judged`
        if agent and commit and head and head != commit and not older_:
            # The last step, on a commit the branch has left: the ticket does not go on with a commit that no
            # step of this phase saw (KAI-380). The phase runs again; the board says why (`void_of`).
            progress.update(at=0, commit='', seen='', void={'commit': commit, 'head': head})
            store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
            text = (
                f'Its step passed on commit {commit[:7]}, but its branch is at commit {head[:7]}: that result'
                f' is void, and the ticket stays in {state}. Its steps run again on the new commit.'
            )
            tickets.note(store, project, key, 'comment', text, KAIROS)
            store.tell(project, 'tickets')
            return
        unnamed = tickets_group.unnamed(store, project, key, state, head or commit)
        if unnamed is None:
            sentence += (
                ' No machine told the commits of its branch, so Kairos did not see whether each ticket of the'
                ' group has one.'
            )
        if not unnamed:
            _move(store, project, key, state, _next_state(store, project, state), sentence)
            return
        # A group goes on only with a commit for each of its tickets: else it fails as any step does.
        sentence = (
            f'No commit on {raw["branch"]} names {", ".join(unnamed)}: each ticket of the group has a commit'
            ' that names its key.'
        )
    fails = progress['fails'].get(state, 0) + 1
    progress['fails'][state] = fails
    failed_at = progress['at']
    told_ = returned.of(settings, state, failed_at, judged, sentence, output)
    progress.update(at=0, commit='', failed_on=commit, returned=told_)
    text = f'The step of {state} failed: {sentence}'  # as STEP_FAILED reads it
    if fails > SENT_BACK:
        progress['failed_at'] = failed_at
        _hand_over(store, project, key, state, progress, THIRD, sentence, output)
        return
    back = spec['back']
    # The phase that judged it waits for a new commit: its repair (in `back`) runs, and the same commit is not
    # judged again.
    progress['hold'] = {'state': state, 'commit': commit}
    store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
    _move(store, project, key, state, back, text, output)


def _hand_over(
    store: Store, project: str, key: str, state: str, progress: Row, how: str, sentence: str, output: str
) -> None:
    """The ticket stays where it is, and the orchestrator chooses what comes next
    (`orchestrator.choose_after_failure`). `how`: THIRD, or UNABLE for a command that could not run."""
    lines = [line.strip()[:LINE] for line in output.splitlines() if line.strip()]
    ends = '\n'.join(lines[-ENDS:])
    progress.update(stuck=state, since=now(), asked='', why=sentence[:WHY], how=how, ends=ends)
    store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
    states = projects.get(store, project)['settings']['states']
    title = next(s['title'] for s in states if s['id'] == state)
    text = f'The phase {title} {how}: {sentence} The orchestrator chooses what comes next.'
    tickets.note(store, project, key, 'trouble', text, KAIROS)


def _move(
    store: Store, project: str, key: str, state: str, target: str, sentence: str, output: str = ''
) -> None:
    """Moves the ticket by its phase's step. A ticket moved meanwhile stays where it is, and the ticket says
    so."""
    try:
        moved = tickets_move.by_phase(store, project, key, state, target, sentence, output[-OUTPUT:])
    except Refused as no:  # the flow does not allow the move: the ticket says so, and stands where it is
        tickets.note(
            store, project, key, 'comment', f'Its step ended, but Kairos cannot move it: {no.said}', KAIROS
        )
        return
    if not moved:
        tickets.note(
            store, project, key, 'comment', 'Its step ended, and the ticket was moved meanwhile.', KAIROS
        )


def _next_state(store: Store, project: str, state: str) -> str:
    states = projects.get(store, project)['settings']['states']
    ids = [s['id'] for s in states]
    return states[ids.index(state) + 1]['id']


def _seen(
    store: Store, project: str, ticket: Row, step: Row, settings: Row
) -> tuple[str, list[str] | None] | None:
    """What the machines see of a landing's commit (KAI-318): the commit, and the files it changes that the
    owner named (None when no machine has said which files that commit changes). None when the step does not
    move a branch, the ticket has no commit yet, or the project names no file."""
    named = set(settings.get('owner_files') or [])
    if not step.get('to') or not named or not ticket['branch']:
        return None
    head = _head(store, project, ticket)
    if not head:
        return None
    for row in store.all(
        'SELECT data FROM branches WHERE project = ? AND name = ?', project, ticket['branch']
    ):
        data = row['data']
        if data.get('commit') == head and 'files' in data:
            return head, [name for name in data['files'] if name in named]
    return head, None


def _names(files: list[str]) -> str:
    """The first names of a list of files, and how many more there are."""
    more = f' and {len(files) - 3} more' if len(files) > 3 else ''
    return ', '.join(files[:3]) + more


def _wanted(store: Store, one: Row, ticket: Row, spec: Row) -> tuple[str, Wanted | None]:
    """The yes that the ticket's current step waits for (floor/yes.py), or why nobody can be asked yet.
    Neither where the step needs none: an agent, or a command that lands no file the owner named (KAI-318)."""
    project, at = one['id'], _current(store, one['id'], ticket, spec)
    step, of = projects.steps_of(spec)[at], f'{ticket["state"]}/{at}'
    if step['kind'] == 'person':
        if not ticket['branch']:
            return 'It has no branch, so there is nothing to say yes to.', None
        commit = _judges(store, project, ticket)
        if not commit or _not_seen_yet(store, project, ticket):
            return 'It waits until the machines have said at which commit its branch is.', None
        asked = '' if step['who'] == projects.THE_OWNER else step['who']
        return '', Wanted(of, commit, asked, step['look'])
    if step['kind'] == 'command' and (seen := _seen(store, project, ticket, step, one['settings'])):
        head, files = seen
        if files is None:
            return 'It waits: the machines have not said yet which files its commit changes.', None
        if files:
            return '', Wanted(of, head, files=tuple(files))
    return '', None


def _not_seen_yet(store: Store, project: str, ticket: Row) -> bool:
    """Whether an agent just handed in on a commit that the machines do not name yet: the first step of the
    next phase then still sees the one before it, and nobody is asked about that. They get GRACE seconds."""
    if _progress_now(store, project, ticket['key'], ticket['state'])['commit']:
        return False  # the step before passed that commit on
    last = store.one(
        "SELECT commit_sha, at FROM results WHERE project = ? AND ticket = ? AND outcome = 'success'"
        ' ORDER BY at DESC, rowid DESC LIMIT 1',
        project,
        ticket['key'],
    )
    head = _head(store, project, ticket)
    return bool(last and last['commit_sha']) and last['commit_sha'] != head and now() - last['at'] < GRACE


def _asked(store: Store, one: Row, ticket: Row, wanted: Wanted) -> Row | None:
    """The question for this yes that still counts. After a no the ticket went back, and its agent may say
    that the same commit is right: then the person is asked again."""
    progress = _progress_now(store, one['id'], ticket['key'], ticket['state'])
    row = yes.latest(store, one['id'], ticket['key'], wanted, progress['person'])
    return None if row and yes.right_since(store, row) else row


def _yes_waits(store: Store, one: Row, ticket: Row, spec: Row) -> str:
    """Why the step waits for a person, in words; '' when it may go on. A new commit needs a new yes."""
    why, wanted = _wanted(store, one, ticket, spec)
    if wanted is None:
        return why
    answer, _ = yes.said(_asked(store, one, ticket, wanted))
    if answer == YES:
        return ''
    name = yes.named(store, wanted.asked)
    if answer == NO:
        return f'It waits for a new commit: {name} did not say yes to this one.'
    what = f'the change of {_names(list(wanted.files))} in commit' if wanted.files else 'commit'
    about = ' and how it looks' if wanted.look else ''
    return f'It waits for {name}: a yes to {what} {wanted.commit[:7]}{about}.'


def _ask_for_yes(store: Store, one: Row, ticket: Row, spec: Row) -> None:
    """Asks for the yes that the step waits for, once for each commit. A question about a look shows the
    pictures that an agent handed in of that commit. Without one nobody is asked: the ticket goes back for
    them, as after any step that failed."""
    project, key, state = one['id'], ticket['key'], ticket['state']
    step = projects.steps_of(spec)[_current(store, project, ticket, spec)]
    if step['kind'] == 'agent' or _blocked(store, project, ticket, state, step['kind']):
        return
    _, wanted = _wanted(store, one, ticket, spec)
    if wanted is None or _asked(store, one, ticket, wanted) is not None:
        return
    shown = yes.pictures_of(store, project, key, wanted.commit) if wanted.look else []
    if wanted.look and not shown:
        sentence = (
            f'{_capital(yes.named(store, wanted.asked))} is to say how it looks, and no picture of commit'
            f' {wanted.commit[:7]} was handed in. The agent before that step hands them in with its result.'
        )
        _step_done(store, project, key, state, False, sentence, '', wanted.commit)
        return
    yes.ask(store, project, key, wanted, *_question(store, one, ticket, spec, step, wanted), shown)


def _question(
    store: Store, one: Row, ticket: Row, spec: Row, step: Row, wanted: Wanted
) -> tuple[str, str, tuple[str, str]]:
    """The question, its advice, and what a yes and a no do."""
    key, title = ticket['key'], {s['id']: s['title'] for s in one['settings']['states']}
    subject = _subject(store, one['id'], ticket, wanted.commit)
    about = f' Its subject: {subject[:120]}.' if subject else ''
    once = ' A yes counts for this commit only: a new commit is asked again.'
    commit = f'Commit {wanted.commit[:7]} of {ticket["branch"]}'
    back = f'It goes back to {title[spec["back"]]} with your words.'
    if wanted.files:
        question = f'May {key} land its change of {_names(list(wanted.files))} on {step["to"]}?'
        return question, f'{commit} changes {", ".join(wanted.files[:10])}.{about}{once}', ('It lands.', back)
    last = int(wanted.of.rpartition('/')[2]) + 1 == len(projects.steps_of(spec))
    on = title[_next_state(store, one['id'], ticket['state'])] if last else 'its next step'
    who = f' {yes.named(store, wanted.asked)} is asked; the owner can answer too.' if wanted.asked else ''
    question = f'Does {key} look good?' if wanted.look else f'May {key} go on to {on}?'
    return question, f'{ticket["title"][:120]}. {commit}.{about}{once}{who}', (f'It goes on to {on}.', back)


def _subject(store: Store, project: str, ticket: Row, commit: str) -> str:
    """The first line of this commit's message, as a machine told it; '' when none did."""
    rows = store.all('SELECT data FROM branches WHERE project = ? AND name = ?', project, ticket['branch'])
    return next((str(r['data'].get('subject') or '') for r in rows if r['data'].get('commit') == commit), '')


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def owner_answers(store: Store) -> None:
    """One round of the clock: what the people that steps wait for have said. A yes takes the ticket over a
    step that is a person; a landing goes on by itself (`_turn`). A no sends the ticket back, once. Then the
    questions that no longer hold are taken away, as after a new commit."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        try:
            one = projects.get(store, project)
        except Exception as problem:  # broken settings keep no answer of the others: their own rules say so
            print(f'kairos: {project}: its settings do not read: {problem!r}', flush=True)
            continue
        if not one['settings']['phases']:
            continue
        for ticket in tickets.board(store, OWNER, project):
            spec = projects.phase_of(one['settings'], ticket['state'])
            if spec is None or ticket['session']:
                continue
            with store.change():  # on what the ticket says now, as in `_go_on`
                if here := _in_phase(store, project, ticket['key']):
                    _answered(store, *here)
    for ask in yes.open_ones(store):
        with apart(ask['project']), store.change():
            here = _in_phase(store, ask['project'], ask['ticket'])
            why, wanted = _wanted(store, *here) if here else ('', None)
            if not why and not yes.is_for(ask, wanted):
                yes.take_away(store, ask)


def _answered(store: Store, one: Row, ticket: Row, spec: Row) -> None:
    """What the answer does to the ticket. A no holds its commit: it is not judged again until there is a new
    one, or its agent says that it is right. A no is a person's word and no failure, so it is not counted. It
    sends the ticket back once (`acted`)."""
    project, key, state = one['id'], ticket['key'], ticket['state']
    step = projects.steps_of(spec)[_current(store, project, ticket, spec)]
    if step['kind'] == 'agent' or _blocked(store, project, ticket, state, step['kind']):
        return
    _, wanted = _wanted(store, one, ticket, spec)
    row = _asked(store, one, ticket, wanted) if wanted else None
    answer, words = yes.said(row)
    if wanted is None or row is None or not answer or row['acted']:
        return
    who = yes.who_said(row)
    if answer == YES:
        if step['kind'] == 'person':
            text = f'{who} said yes to commit {wanted.commit[:7]}.'
            _step_done(store, project, key, state, True, text, '', wanted.commit)
        return
    what = f'the change of {_names(list(wanted.files))} in commit' if wanted.files else 'commit'
    sentence = f'{who} did not say yes to {what} {wanted.commit[:7]}.'
    if words:
        sentence += f' They said: {words}'
    progress = _progress_now(store, project, key, state)
    # The latest return, so its builder is told this one and not a failure from before.
    told_ = returned.of(one['settings'], state, progress['at'], wanted.commit, sentence)
    progress.update(at=0, commit='', hold={'state': state, 'commit': wanted.commit}, returned=told_)
    yes.used(store, row)
    store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)
    _move(store, project, key, state, spec['back'], sentence)


def with_now(store: Store, project: str, key: str, state: str, step: int) -> list[str]:
    """The tickets that the open command of this ticket runs for too, for the page (floor/flow.py). Empty for
    every step but the one it runs: the tickets of another step are chosen when that step starts."""
    for row in _open(store, project, state):
        if row['payload'].get('step') == step and key in groups.keys_of(row['payload']):
            return groups.others(row['payload'], key)
    return []


def void_of(store: Store, project: str, key: str, state: str) -> Row:
    """The step's result that a newer commit made void in this state: its `commit` and that `head`. Empty
    when none, or when a step passed since."""
    return _progress_now(store, project, key, state)['void']


def stuck_in(store: Store, project: str, key: str) -> Row | None:
    """The progress of a ticket whose phase failed the third time, or whose command could not run, and that
    waits for a choice; None when it is not
    stuck in the state it stands in."""
    ticket = tickets.get(store, project, key)
    progress = _progress_now(store, project, key, ticket['state'])
    return progress if progress['stuck'] == ticket['state'] else None


def unstick(
    store: Store,
    project: str,
    key: str,
    state: str,
    *,
    reset: bool = False,
    hold: bool = False,
    note: str = '',
) -> None:
    """The orchestrator's choice for a stuck ticket: it is no longer handed to the orchestrator, and its phase
    starts again at its first step. `reset`: the failures of the phase count again from zero. `hold`: the
    commit that failed is not judged again, as after a send-back, whose repair comes first. `note`: what the
    orchestrator sends it back with, for its next builder."""
    progress = _progress_now(store, project, key, state)
    progress.update(stuck='', since=0.0, asked='', why='', ends='', how=THIRD, tried=now(), at=0, commit='')
    if reset:
        progress['fails'][state] = 0
    if hold:
        progress['hold'] = {'state': state, 'commit': progress['failed_on']}
    if note and progress['returned']:
        progress['returned'] = {**progress['returned'], 'note': note}
    store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)


def ask_owner(store: Store, who: Who, project: str, key: str, question: str, advice: str = '') -> None:
    """The owner is asked what comes next for a ticket that failed the third time. The ticket is the owner's
    until the question is answered (`asked`). `who`: the orchestrator, or Kairos when the half hour is over.
    """
    row = asks.add(store, who, project, question, advice, ticket=key)
    state = tickets.get(store, project, key)['state']
    progress = _progress_now(store, project, key, state)
    progress['asked'] = row['id']
    store.set('tickets', {'project': project, 'key': key}, phase_steps=progress)


def open_ask(store: Store, id: str) -> bool:
    """Whether the owner's question about a stuck ticket stands unanswered."""
    if not id:
        return False
    row = store.one('SELECT answered FROM asks WHERE id = ?', id)
    return row is not None and row['answered'] is None


def ask_if_unchosen(store: Store) -> None:
    """One round of the clock: a ticket that failed the third time, and that the orchestrator has not chosen
    for within CHOOSE_FOR, is put to the owner once. Until that question is answered the owner has the
    ticket; the answer hands it back to the orchestrator, and the time starts again from the answer. Whether
    the orchestrator is held back or woken does not change this: nothing else is waited for."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0'):
        project = row['id']
        with apart(project):
            _ask_unchosen(store, project)


def _ask_unchosen(store: Store, project: str) -> None:
    for ticket in store.all('SELECT key, state, phase_steps FROM tickets WHERE project = ?', project):
        raw = ticket['phase_steps'] or {}
        if raw.get('stuck') != ticket['state']:
            continue
        progress = _progress(raw, ticket['state'])
        if open_ask(store, progress['asked']):
            continue
        if not progress['since'] and not progress['asked']:  # stuck before this was kept: the time starts now
            progress['since'] = now()
            store.set('tickets', {'project': project, 'key': ticket['key']}, phase_steps=progress)
            continue
        answered = (
            store.one('SELECT answered FROM asks WHERE id = ?', progress['asked'])
            if progress['asked']
            else None
        )
        handed = float((answered or {}).get('answered') or progress['since'])
        if now() - handed < CHOOSE_FOR:
            continue
        settings = projects.get(store, project)['settings']
        title = next(s['title'] for s in settings['states'] if s['id'] == ticket['state'])
        ask_owner(
            store,
            KAIROS,
            project,
            ticket['key'],
            f'{ticket["key"]} {progress["how"]} in {title}, and nothing was chosen for it in half an'
            ' hour. What should happen to it?',
            'The orchestrator chooses one: try it again, send it back with a note, change the ticket, or give'
            f' it up. Its last failure: {progress["why"] or "no reason was given."}',
        )
