"""A command of a project, run by a machine as a step, with no Claude session (KAI-315).

The owner asks for it (`ask`). It is a job of kind `command` for one machine, that takes the project's
repository and speaks the hub's protocol: a machine is never a place outside one. It runs the command in a
fresh checkout of the project's branch, with a time limit the owner gave, and no key of Kairos. It says one
result back (`finished`): success, failed, or could not run. The hub keeps the rules here: a command that
could not run three times in a row is not run again, and a command is never given to a runner of another
protocol (the number is checked by `machines.refusal`, before a machine is on the list at all).

What a machine holds while it runs a command is work under way: `running` names it, so an install waits.
"""

import re
import shlex
from typing import Any

from kairos import hearing, projects, tickets, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import groups, looks
from kairos.floor.machines import WORKS_WITH, machine_name, machines
from kairos.floor.scene import Reason, Scene
from kairos.floor.shared import ON, PAUSES, _job
from kairos.store import Row, Store, now
from kairos.who import KAIROS, Who

OUTCOMES = ('success', 'failed', 'could not run')
MINUTES = (1, 720)  # the owner's time limit, in whole minutes: at least one, at most twelve hours
TRIES = 3  # could not run this many times in a row: it is not run again until its command changes
LONGEST = 2000  # the most characters of a command
OUTPUT = 4000  # the most characters of its output that a result keeps: the full log stays on the machine
SENTENCE = 500
TEXT = 500  # the most characters of the tickets and the branches named with a command


def _text(value: Any, limit: int, what: str) -> str:
    if value is None:
        return ''
    if type(value) is not str or len(value) > limit:
        raise Refused(f'{what} must be text of at most {limit} characters.', 400)
    return value


def checked(told: Any) -> Row | None:
    """A result a machine hands in, or None when it hands in none. Anything else is refused."""
    if told is None:
        return None
    known = {'outcome', 'sentence', 'output', 'commit'}
    # `named`: what the command wrote into KAIROS_RESULT, such as the tickets to blame. A runner from before
    # does not say it.
    if type(told) is not dict or not known <= set(told) <= {*known, 'named'}:
        raise Refused('A result of a command is not what it should be.', 400)
    if told['outcome'] not in OUTCOMES:
        raise Refused('A result of a command names no known outcome.', 400)
    named = _text(told.get('named'), SENTENCE, 'What a command named')
    return {
        'outcome': told['outcome'],
        'sentence': _text(told['sentence'], SENTENCE, 'The sentence of a result'),
        'output': _text(told['output'], OUTPUT, 'The output of a result'),
        'commit': _text(told['commit'], 64, 'The commit of a result'),
        **({'named': named} if named else {}),
    }


def looked(told: Any) -> Row | None:
    """What a machine saw on the server after a command that moves a branch ended (KAI-382): the commit of the
    ticket's branch (`commit`; where the server has no such branch, or for a line of the schedule, whose
    `branch` is '', the one the command was given, or '' when the machine does not have that), how many of
    its commits are not on the branch the command moves (`ahead`), and whether its work is all there
    (`landed`). None when it says nothing that reads so: the machines are then asked to look
    (`looks.differs`)."""
    shape = {'branch': str, 'to': str, 'commit': str, 'ahead': int, 'landed': bool, 'tip': str}
    # `tip`: the commit the branch moved is at. A runner from before does not say it.
    if type(told) is not dict or set(told) not in (set(shape), set(shape) - {'tip'}):
        return None
    shape = {name: kind for name, kind in shape.items() if name in told}
    if any(type(told[name]) is not kind for name, kind in shape.items()):
        return None
    if any(len(told.get(name, '')) > TEXT for name in ('branch', 'to', 'commit', 'tip')) or told['ahead'] < 0:
        return None
    return dict(told)


def ask(
    store: Store,
    project: str,
    command: str,
    minutes: Any,
    tickets: Any = '',
    branches: Any = '',
) -> Row:
    """The owner runs a command once, on the project's branch. Only the owner may ask: the caller checks
    that."""
    text = _text(command, LONGEST, 'The command').strip()
    if not text:
        raise Refused('Say which command to run.', 400)
    if type(minutes) is not int or not MINUTES[0] <= minutes <= MINUTES[1]:
        raise Refused(f'The time limit is whole minutes, from {MINUTES[0]} to {MINUTES[1]}.', 400)
    given = {
        'tickets': _text(tickets, TEXT, 'The tickets'),
        'branches': _text(branches, TEXT, 'The branches'),
    }
    one = projects.get(store, project)
    if not one['repo']:
        raise Refused('This project has no repository, so no machine can run its command.')
    if _could_not_run_in_a_row(store, project, text) >= TRIES:
        raise Refused(
            f'This command could not run {TRIES} times in a row, so it is not run again as it is. Look at '
            'the machine it ran on, or change the command.'
        )
    machine = _machine_for(store, one)
    job = _job(
        store,
        machine['id'],
        'command',
        '',
        {
            'project': project,
            'repo': one['repo'],
            'base': one['settings']['branch'],
            'command': text,
            'minutes': minutes,
            **given,
        },
    )
    return {'job': job, 'machine': machine['name']}


def _machine_for(store: Store, one: Row) -> Row:
    """The first machine, by name, that is on, takes the repository, speaks the hub's protocol, and is not
    under an install. No other place is looked at."""
    if mine := fitting(store, one):
        return mine
    raise Refused(
        f'No machine can run this command now: one must be on, take this repository, {WORKS_WITH}, and not be'
        ' under an install.'
    )


def fitting(store: Store, one: Row, words: tuple[str, ...] = ()) -> Row | None:
    """The first machine, by name, that can run a command of this project: on, taking its repository,
    speaking the hub's protocol (`machines.refusal`), not under an install, and with every need in `words`.
    None when there is none."""
    found = takers(store, one, words)
    return found[0] if found else None


def takers(store: Store, one: Row, words: tuple[str, ...] = ()) -> list[Row]:
    """Every machine that can run a command of this project, by name (see `fitting`)."""
    out = []
    for mine in machines(store):
        told = mine['report'].get('repos')
        if not mine['on'] or mine['refused'] or mine['installing'] or told is None:
            continue
        if not projects.allowed(one['repo'], told) or not set(words) <= set(mine['report'].get('has') or []):
            continue
        out.append(mine)
    return out


def _could_not_run_in_a_row(store: Store, project: str, command: str) -> int:
    count = 0
    for row in store.all(
        "SELECT payload FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed') ORDER BY rowid DESC"
        ' LIMIT 50'
    ):
        given = row['payload']
        if given.get('project') != project or given.get('command') != command:
            continue
        if given.get('of'):  # the record of a run for one ticket of its group: the run itself is counted
            continue
        if (given.get('result') or {}).get('outcome') != 'could not run':
            break
        count += 1
    return count


def finished(store: Store, row: Row, result: Row | None, error: str = '', server: Row | None = None) -> None:
    """What the machine says came of its command. Only success is done; the rest is failed, with its sentence.
    A machine that says no outcome, or fails before one, gives could not run, with what it said. `server`:
    what that machine saw on the server once the command ended (`looked`), kept with the job."""
    if result is None:
        result = {
            'outcome': 'could not run',
            'sentence': error or 'Nothing was said of it.',
            'output': '',
            'commit': '',
        }
    done = 'done' if result['outcome'] == 'success' else 'failed'
    with store.change():
        store.set(
            'jobs',
            {'id': row['id']},
            state=done,
            finished=now(),
            error='' if done == 'done' else result['sentence'],
            payload={**row['payload'], 'result': result, **({'server': server} if server else {})},
        )
        if row['payload'].get(
            'line'
        ):  # a command of a line of the schedule: what came of it is kept on the line
            _line_outcome(store, row['id'])
        if row['payload'].get('group'):
            groups.split(store, row, result)
    store.tell(row['payload'].get('project', ''), 'jobs')


def left(store: Store, name: str) -> None:
    """The machine no longer works for the factory: nobody hands in what came of its open commands, so each
    could not run, and its turn is over (phases.py). It is tried again elsewhere by the rules of its kind."""
    marks = ', '.join('?' * len(hearing.OFFERED + hearing.IN_HAND))
    for row in store.all(
        f"SELECT * FROM jobs WHERE machine = ? AND kind = 'command' AND state IN ({marks}) ORDER BY rowid",  # noqa: S608
        name,
        *hearing.OFFERED,
        *hearing.IN_HAND,
    ):
        finished(store, row, None, 'Its machine no longer works for the factory.')


def running(store: Store, name: str) -> list[str]:
    """The commands this machine is running now: what an install waits for."""
    rows = store.all(
        "SELECT payload FROM jobs WHERE machine = ? AND kind = 'command' AND state IN ('taken', 'retaken')"
        ' ORDER BY rowid',
        name,
    )
    return [f'a command of {row["payload"].get("project", "a project")}' for row in rows]


def listed(store: Store, project: str) -> list[Row]:
    """The last commands of a project, newest first, with what they gave."""
    rows = store.all(
        "SELECT id, machine, state, payload, created, finished FROM jobs WHERE kind = 'command'"
        ' ORDER BY rowid DESC LIMIT 200'
    )
    out = []
    for row in rows:
        given = row['payload']
        if given.get('project') != project or given.get('of'):
            continue
        out.append(
            {
                'id': row['id'],
                'machine': row['machine'],
                'state': row['state'],
                'command': given.get('command', ''),
                'minutes': given.get('minutes'),
                'created': row['created'],
                'finished': row['finished'],
                'result': given.get('result'),
            }
        )
    return out[:20]


# A line of the schedule that is a command (KAI-282): no session, one machine, one commit. Its commands run
# from
# top to bottom in one script (`set -e`, after the project's setup), so the second is not run after a failure
# of
# the first. Its run is a command job of its machine, the same as a command of a phase, and so is its place.

LINE_STEPS = 5  # the most commands one line runs
LINE_STEP = 500  # the most characters of one command
LINE_SCRIPT = 3000  # the most characters of the commands of one line, the setup not counted
FAILS = 3  # runs of one line that failed in a row: then it waits for somebody (as a session on a schedule)
TAIL_LINES = 30  # the last lines of its output that a finding or the page shows
TAIL = 2500  # and at most this many characters of them
BRANCH = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}')
STEP = re.compile(r'kairos: step (\d+) of (\d+): (.*)')


def steps_of(text: str) -> list[str]:
    """The commands of a line, one a line; the blank ones are left out. Refused when there are none, too many,
    too long, or one with a control character in it."""
    steps = [one.strip() for one in text.split('\n') if one.strip()]
    if not steps:
        raise Refused('Say the commands of the line, one on each line.')
    if len(steps) > LINE_STEPS:
        raise Refused(f'A line runs at most {LINE_STEPS} commands, one on each line.')
    if any(len(step) > LINE_STEP or not step.isprintable() for step in steps):
        raise Refused(f'Each command is at most {LINE_STEP} characters, on a line of its own.')
    if sum(len(step) for step in steps) > LINE_SCRIPT:
        raise Refused(f'The commands of a line are at most {LINE_SCRIPT} characters together.')
    return steps


def branch_ok(name: str) -> bool:
    """A branch name a line may name: plain, and not a path out of the repository."""
    return bool(BRANCH.fullmatch(name)) and '..' not in name and not name.endswith(('/', '.lock'))


def script_of(setup: str, steps: list[str]) -> str:
    """The script a machine runs for a line: the project's setup, then each command in turn, stopping at the
    first that fails. Each command says its place first, so the output shows where it stopped."""
    lines = ['set -e']
    if setup.strip():
        lines += [f'echo {shlex.quote("kairos: setup")}', setup.strip()]
    for number, step in enumerate(steps, 1):
        lines += [f'echo {shlex.quote(f"kairos: step {number} of {len(steps)}: {step}")}', step]
    return '\n'.join(lines) + '\n'


def head_of(store: Store, project: str, branch: str) -> str:
    """The commit of a branch as the machines saw it: the server's, where a machine has it, else its own.
    Of the machines that are on, the newest commit one names counts, by its commit time: a machine that has
    not fetched the latest push yet names an older one, also when it reported last (KAI-357). When none is
    on, the machine seen last counts. Empty when no machine has reported the branch."""
    rows = store.all(
        'SELECT b.data, m.seen FROM branches b JOIN machines m ON m.id = b.machine'
        ' WHERE b.project = ? AND b.name = ? ORDER BY m.seen DESC',
        project,
        branch,
    )
    if not rows:
        return ''
    on = [row for row in rows if now() - row['seen'] < ON] or rows[:1]
    seen = [row['data'].get('there') or row['data'] for row in on]
    # Of equal times, the first: the machine seen last.
    newest = max(seen, key=lambda one: one.get('at') if type(one.get('at')) is int else 0)
    return str(newest.get('commit') or '')


def named_for(store: Store, project: str, branch: str) -> set[str]:
    """Every commit a machine names for a branch, on or off: `head_of` picks one of them, and another one when
    a machine goes off."""
    rows = store.all('SELECT data FROM branches WHERE project = ? AND name = ?', project, branch)
    return {str((row['data'].get('there') or row['data']).get('commit') or '') for row in rows} - {''}


def branch_of(project: Row, line: Row) -> str:
    """The branch a line runs in: the one it names, or the project's."""
    return line['branch'] or project['settings']['branch']


def wants_run(store: Store, line: Row) -> bool:
    """Whether a line that starts when its branch has something new has something new: the branch's commit is
    not that of its last run that passed. A line at its time always wants its run."""
    if line['starts'] != 'new':
        return True
    head = head_of(store, line['project'], branch_of(projects.get(store, line['project']), line))
    return bool(head) and head != line['ran']


def _open_runs(store: Store, line: Row) -> list[Row]:
    """The runs of this line that are not over: also one that ended and waits for its verdict."""
    marks = ', '.join('?' * len(hearing.OFFERED + hearing.IN_HAND))
    rows = store.all(
        f"SELECT id, machine, state, payload FROM jobs WHERE kind = 'command' AND (state IN ({marks})"  # noqa: S608
        " OR (state = 'done' AND json_extract(payload, '$.verdict') = 'pending')) ORDER BY rowid",
        *hearing.OFFERED,
        *hearing.IN_HAND,
    )
    return [
        r
        for r in rows
        if r['payload'].get('line') == line['id'] and r['payload'].get('project') == line['project']
    ]


def fails_in_a_row(store: Store, line: Row) -> int:
    """How many runs of this line failed one after the other, the newest first, since its owner said to try
    again. A run that is still being judged does not count."""
    count = 0
    for row in store.all(
        "SELECT state, payload, taken FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed')"
        ' ORDER BY rowid DESC LIMIT 200'
    ):
        given = row['payload']
        if given.get('line') != line['id'] or given.get('project') != line['project']:
            continue
        if given.get('verdict') == 'pending':
            continue
        if (row['taken'] or 0) <= line['again'] or row['state'] == 'done':
            break
        count += 1
    return count


def why_no_line(store: Store, line: Row) -> Reason | None:
    """Why a command line does not start now, or None when it may start. The same rules as for a session on a
    schedule: one at a time, failing three times in a row waits, and a machine with no free place waits."""
    project = projects.get(store, line['project'])
    if project['archived']:
        return Reason('archived', 'This project is archived, so no job runs in it.')
    if before := _open_runs(store, line):
        return Reason(
            'before',
            'The one before it is not judged yet: it can start when a machine has looked at the server.'
            if before[0]['state'] == 'done'
            else 'The one before it is still at work: it can start when that one is over.',
        )
    if (fails := fails_in_a_row(store, line)) >= FAILS:
        return Reason(
            'failing',
            f'It failed {fails} times in a row: it can start when somebody presses Try again at the job.',
        )
    takers_now = takers(store, project)
    if not takers_now:
        return Reason(
            'no_machine',
            f'No machine can run it now: one must be on, take this repository, {WORKS_WITH}, and not be under'
            ' an install.',
        )
    here = Scene(store, line['project'])
    if any(not here.places_taken(machine['id']) for machine in takers_now):
        return None
    machine = takers_now[0]
    return Reason(
        'places',
        f'{machine["name"]} has no free place now {here.places_taken(machine["id"])}: it can start when'
        ' one is free.',
    )


def start_line(store: Store, line: Row) -> str:
    """Hands the commands of a line to a machine that can run them now: the line starts. Refused, with why,
    when it may not start. Returns the job."""
    project = projects.get(store, line['project'])
    if not project['repo']:
        raise Refused('This project has no repository, so no machine can run its commands.')
    if why := why_no_line(store, line):
        raise Refused(why.text, 409)
    machine = next(
        m for m in takers(store, project) if not Scene(store, line['project']).places_taken(m['id'])
    )
    branch, steps = branch_of(project, line), steps_of(line['commands'])
    payload = {
        'project': line['project'],
        'repo': project['repo'],
        'base': project['settings']['branch'],
        'ref': branch,
        'command': script_of(project['settings']['setup'], steps),
        'minutes': line['minutes'],
        'tickets': '',
        'branches': '',
        'to': line['moves'],
        'line': line['id'],
        'name': line['name'],
        'steps': steps,
        'branch': branch,
    }
    job = _job(store, machine['id'], 'command', '', payload)
    tickets.note(
        store,
        line['project'],
        None,
        'run',
        f'{line["name"]} starts on {machine["name"]}, as scheduled',
        KAIROS,
    )
    return job


def _took(row: Row) -> str:
    started = row['taken'] or row['created'] or 0
    minutes = max(1, round(((row['finished'] or now()) - started) / 60))
    return f'after {minutes} min'


def _tail(output: str) -> str:
    return '\n'.join(output.splitlines()[-TAIL_LINES:])[-TAIL:]


def _where_stopped(output: str) -> str:
    """The command that was running last, as its own script named it; or ''."""
    found = STEP.findall(output)
    return found[-1][2] if found else ''


def _line_outcome(store: Store, job: str) -> None:
    """What came of a command of a line, once its machine handed it in. A success that moves a branch is
    judged in `settle_moves`, once a machine has looked at the server after it ended."""
    row = store.one('SELECT * FROM jobs WHERE id = ?', job)
    given = row['payload']
    result = given.get('result') or {}
    if result.get('outcome') == 'success' and given.get('to'):
        store.set('jobs', {'id': job}, payload={**given, 'verdict': 'pending'})
        return
    _line_judged(
        store, row, result.get('outcome') == 'success', result.get('sentence', ''), result.get('output', '')
    )


def settle_moves(store: Store) -> None:
    """Judges the commands of lines that succeeded and move a branch: the commit of the run must be on that
    branch on the server, as a machine saw it after the run ended (`looks.differs`, as for a phase), and in a
    project that lists its branches it must be at exactly that commit (`_past_proven`). Until one has
    looked, the run waits. When it is not there, the run did not succeed, whatever the exit code said. A
    command of a phase is not judged here (`phases.settle`)."""
    for row in store.all(
        "SELECT * FROM jobs WHERE kind = 'command' AND state = 'done'"
        " AND json_extract(payload, '$.verdict') = 'pending' ORDER BY rowid"
    ):
        given = row['payload']
        if not given.get('line'):
            continue
        result = given['result']
        commit = result.get('commit', '')
        differs = looks.differs(store, row, '', commit)
        if differs is None:
            continue
        if not differs and not (past := _past_proven(store, row, commit)):
            store.set('jobs', {'id': row['id']}, payload={**given, 'verdict': 'judged'})
            moved(store, given['project'], given['to'], commit)
            _line_judged(store, row, True, result['sentence'], result.get('output', ''))
            continue
        sentence = (
            past
            if not differs
            else f'The command exited with code 0, but its commit {commit[:12] or "(none)"} is not on'
            f' {given["to"]}: {" ".join(differs)}'
        )
        # The owner reads it on the board.
        tickets.note(store, given['project'], None, 'run_trouble', sentence, KAIROS)
        failed = {**result, 'outcome': 'failed', 'sentence': sentence}
        store.set(
            'jobs',
            {'id': row['id']},
            state='failed',
            error=sentence,
            payload={**given, 'verdict': 'judged', 'result': failed},
        )
        _line_judged(
            store,
            store.one('SELECT * FROM jobs WHERE id = ?', row['id']),
            False,
            sentence,
            result.get('output', ''),
        )


def _past_proven(store: Store, row: Row, commit: str) -> str:
    """Why the branch a line moved is not at exactly the commit the line proved, as a machine saw the server
    after the run; '' when it is, or when no machine said where it is (a runner from before). What came onto
    the branch it runs on meanwhile was not proven, so it must not be moved along: what was tested is what
    moves (KAI-320). Only a project that lists its branches asks it: in one with a single branch the commit
    being on the branch is enough, as before, since its command may add a commit of its own after it."""
    to, tip = row['payload']['to'], looks.tip_seen(store, row)
    if not tip or tip == commit or not projects.get(store, row['payload']['project'])['settings']['branches']:
        return ''
    return (
        f'The command exited with code 0, but {to} is at commit {tip[:12]}, not at the commit it proved,'
        f' {commit[:12] or "(none)"}, as a machine saw the server after it ended: what came meanwhile was'
        ' moved along without being proven.'
    )


KEPT_TIPS = 50  # the commits kept for each branch that the flow put it at


def moved(store: Store, project: str, branch: str, commit: str) -> None:
    """The flow moved `branch` to `commit`, and a machine saw it there: another commit of it that no step put
    there moved outside the flow (floor/branches.py). Kept only for a project that lists its branches."""
    if not commit or not projects.get(store, project)['settings']['branches']:
        return
    keys = ('project', 'branch', 'commit_sha')
    store.put('flow_tips', keys, project=project, branch=branch, commit_sha=commit, at=now())
    store.run(
        'DELETE FROM flow_tips WHERE project = ? AND branch = ? AND commit_sha NOT IN (SELECT commit_sha FROM'
        ' flow_tips WHERE project = ? AND branch = ? ORDER BY at DESC LIMIT ?)',
        project, branch, project, branch, KEPT_TIPS,
    )  # fmt: skip


def _line_judged(store: Store, row: Row, ok: bool, sentence: str, output: str) -> None:
    """What a run of a line says: passed, with its time, on the line; or failed, which opens a finding of the
    line or adds a comment to the one it has. A line taken off the schedule meanwhile keeps its outcome on
    the job."""
    given = row['payload']
    project = given['project']
    line = store.one('SELECT * FROM schedule WHERE project = ? AND id = ?', project, given['line'])
    if line is None:
        return
    commit = (given.get('result') or {}).get('commit', '')
    where = machine_name(store, row['machine'])
    if ok:
        store.set('schedule', {'project': project, 'id': line['id']}, ran=commit)
        tickets.note(
            store,
            project,
            None,
            'run',
            f'{line["name"]} passed on {where}, {_took(row)}, at {commit[:12]}.',
            KAIROS,
        )
        return
    if (given.get('result') or {}).get('outcome') == 'could not run':
        tickets.note(
            store,
            project,
            None,
            'run_trouble',
            f'{line["name"]} could not run on {where}: {sentence}',
            KAIROS,
        )
    elif not _send_back(store, project, line, row, sentence, output):
        _failed(store, project, line, row, sentence, output, where)
    if (
        line['starts'] == 'new'
    ):  # a run that failed on this commit waits a pause, and three in a row wait for somebody
        pause = PAUSES[min(max(fails_in_a_row(store, line), 1), len(PAUSES)) - 1]
        store.set('schedule', {'project': project, 'id': line['id']}, due=now() + pause)


KEY = re.compile(r'[A-Z][A-Z0-9]*-\d+')  # a ticket's key, as a command names it in KAIROS_RESULT


def _send_back(store: Store, project: str, line: Row, row: Row, sentence: str, output: str) -> bool:
    """A run that failed and named the tickets to blame, in KAIROS_RESULT, sends each of them that stands in
    a phase back to where its phase sends a failure, first in line. Nothing is moved on the branch: the line
    moves it only by its own command. False when it named none here: then a finding is made (KAI-320)."""
    named = (row['payload'].get('result') or {}).get('named', '')
    settings = projects.get(store, project)['settings']
    sent = []
    for key in dict.fromkeys(KEY.findall(named)):
        ticket = store.one('SELECT key, state FROM tickets WHERE project = ? AND key = ?', project, key)
        spec = projects.phase_of(settings, ticket['state']) if ticket else None
        if spec is None:
            continue
        text = f'{line["name"]} failed, and named it: {sentence}'
        if tickets_move.by_phase(store, project, key, ticket['state'], spec['back'], text, output[-OUTPUT:]):
            first = store.one('SELECT MIN(position) AS low FROM tickets WHERE project = ?', project)
            store.set('tickets', {'project': project, 'key': key}, position=(first or {}).get('low', 0) - 1)
            sent.append(key)
    return bool(sent)


def _failed(store: Store, project: str, line: Row, row: Row, sentence: str, output: str, where: str) -> None:
    """One finding of a line for its failure, with the last lines of what it printed. A failure again while
    that finding is open is a comment on it, not a new one."""
    tail, took = _tail(output), _took(row)
    if line['finding'] and _is_open(store, project, line['finding']):
        tickets.note(
            store,
            project,
            line['finding'],
            'comment',
            f'It failed again on {where}, {took}: {sentence}\n\n{tail}',
            KAIROS,
        )
        return
    given = row['payload']
    commit = (given.get('result') or {}).get('commit', '')
    stopped = _where_stopped(output)
    title = f'{line["name"]} failed' + (f': {stopped}' if stopped else '')
    body = (
        f'{sentence}\n\nIt ran on {given["branch"]} at {commit[:12] or "(no commit)"}, on {where},'
        f' {took}.\n\n'
        f'Steps, in order, stopping at the first that fails: {"; ".join(given["steps"])}\n\n'
        f'Its last lines:\n{tail}'
    )
    found = tickets_write.add(store, KAIROS, project, title, type='finding', body=body[:4000])
    store.set('schedule', {'project': project, 'id': line['id']}, finding=found['key'])


def _is_open(store: Store, project: str, key: str) -> bool:
    row = store.one('SELECT state FROM tickets WHERE project = ? AND key = ?', project, key)
    if row is None:
        return False
    closed = {s['id'] for s in projects.get(store, project)['settings']['states'] if s['column'] == 'closed'}
    return row['state'] not in closed


def last_of(store: Store, line: Row) -> Row | None:
    """The newest run of a command line, for the page: when it started, how long it took, and what came of
    it."""
    for row in store.all("SELECT * FROM jobs WHERE kind = 'command' ORDER BY rowid DESC LIMIT 200"):
        given = row['payload']
        if given.get('line') != line['id'] or given.get('project') != line['project']:
            continue
        result = given.get('result') or {}
        started = row['taken'] or row['created']
        return {
            'id': row['id'],
            'command': True,
            'machine': machine_name(store, row['machine']),
            'started': started,
            'seconds': round((row['finished'] or now()) - started),
            'outcome': result.get('outcome', ''),
            'sentence': result.get('sentence', ''),
            'pending': given.get('verdict') == 'pending',
            'finding': line['finding'] if result.get('outcome') not in (None, 'success') else '',
            'output': _tail(result.get('output', '')).splitlines()[-TAIL_LINES:],
            'reached': '',
            'late': None,
        }
    return None


def kept(store: Store, project: str) -> list[Row]:
    """The hours kept for the command lines of a project: from the start of each run for its minutes, the
    newest first, and the runs still open. At most 30."""
    return _kept(store, project)[:30]


def kept_by_machine(store: Store, who: Who) -> dict[str, list[Row]]:
    """The hours kept on each machine by the command lines of every project this viewer sees, as `kept` says
    them, 30 at most a machine. A machine that keeps none is not in it."""
    out: dict[str, list[Row]] = {}
    for one in _kept(store, None):
        if not who.sees(one['project']):
            continue
        shown = out.setdefault(one['machine_id'], [])
        if len(shown) < 30:
            shown.append(one)
    return out


def _kept(store: Store, project: str | None) -> list[Row]:
    """The kept hours of the command lines of one project, or of every project when none is named: the runs
    still open, and those that finished within the day, the newest first."""
    names = {p['id']: p['name'] for p in store.all('SELECT id, name FROM projects')}
    open_states = (*hearing.OFFERED, *hearing.IN_HAND)
    marks = ', '.join('?' * len(open_states))
    rows = store.all(
        f"SELECT * FROM jobs WHERE kind = 'command' AND (state IN ({marks}) OR finished >= ?)"  # noqa: S608
        ' ORDER BY rowid DESC',
        *open_states,
        now() - 86400,
    )
    out = []
    for row in rows:
        given = row['payload']
        if 'line' not in given or (project is not None and given.get('project') != project):
            continue
        out.append(
            {
                'machine_id': row['machine'],
                'machine': machine_name(store, row['machine']),
                'project': given.get('project', ''),
                'project_name': names.get(given.get('project', ''), ''),
                'line': given.get('name', ''),
                'started': row['taken'] or row['created'],
                'minutes': given.get('minutes', 0),
                'open': row['state'] in open_states,
            }
        )
    return out
