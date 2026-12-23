"""A command of a project, run by a machine as a step, with no Claude session (KAI-315).

The owner asks for it (`ask`). It is a job of kind `command` for one machine, that takes the project's
repository and is up to date: a machine is never a place outside one. The machine runs the command in a fresh
checkout of the project's branch, with a time limit the owner gave, and no key of Kairos. It says one result
back (`finished`): success, failed, or could not run. The hub keeps the rules here: a command that could not
run three times in a row is not run again, and a command is never given to a runner of another protocol (the
number is checked by `machines.refusal`, before a machine is on the list at all).

What a machine holds while it runs a command is work under way: `running` names it, so an install waits.
"""

from typing import Any

from kairos import projects
from kairos.errors import Refused
from kairos.floor.machines import machines
from kairos.floor.shared import _job
from kairos.store import Row, Store, now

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
    if type(told) is not dict or set(told) != {'outcome', 'sentence', 'output', 'commit'}:
        raise Refused('A result of a command is not what it should be.', 400)
    if told['outcome'] not in OUTCOMES:
        raise Refused('A result of a command names no known outcome.', 400)
    return {
        'outcome': told['outcome'],
        'sentence': _text(told['sentence'], SENTENCE, 'The sentence of a result'),
        'output': _text(told['output'], OUTPUT, 'The output of a result'),
        'commit': _text(told['commit'], 64, 'The commit of a result'),
    }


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
    """The first machine, by name, that is on, takes the repository, is up to date, and is not under an
    install. No other place is looked at."""
    if mine := fitting(store, one):
        return mine
    raise Refused(
        'No machine can run this command now: one must be on, take this repository, have the same version '
        'as the factory, and not be under an install.'
    )


def fitting(store: Store, one: Row, words: tuple[str, ...] = ()) -> Row | None:
    """The first machine, by name, that can run a command of this project: on, taking its repository, the same
    version as the factory, not under an install, and with every need in `words`. None when there is none."""
    for mine in machines(store):
        told = mine['report'].get('repos')
        if not mine['on'] or mine['refused'] or mine['installing'] or told is None:
            continue
        if not projects.allowed(one['repo'], told) or not set(words) <= set(mine['report'].get('has') or []):
            continue
        return mine
    return None


def _could_not_run_in_a_row(store: Store, project: str, command: str) -> int:
    count = 0
    for row in store.all(
        "SELECT payload FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed') ORDER BY rowid DESC"
        ' LIMIT 50'
    ):
        given = row['payload']
        if given.get('project') != project or given.get('command') != command:
            continue
        if (given.get('result') or {}).get('outcome') != 'could not run':
            break
        count += 1
    return count


def finished(store: Store, row: Row, result: Row | None, error: str = '') -> None:
    """What the machine says came of its command. Only success is done; the rest is failed, with its sentence.
    A machine that says no outcome, or fails before one, gives could not run, with what it said."""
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
            payload={**row['payload'], 'result': result},
        )
    store.tell(row['payload'].get('project', ''), 'jobs')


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
        if given.get('project') != project:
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
