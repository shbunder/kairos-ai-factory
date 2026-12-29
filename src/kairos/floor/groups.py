"""Tickets whose command runs once for all of them (KAI-364): what a run keeps of its group.

`phases` chooses the group when the command of a phase is free, and never waits for more tickets. The run is
one job, that names each ticket with its branch in `group`. When it is over, `split` keeps a record of it for
each ticket: a job that is over, as if the ticket had run by itself, with the others in `with` and the run in
`of`. So a ticket is judged, tried again and shown by the rules of a ticket that ran alone.
"""

from kairos import needs, projects
from kairos.store import Row, Store, new_id, now

DAYS = 30  # the runs that the owner's two numbers beside the setting are counted over


def said(keys: list[str]) -> str:
    """Tickets as people say them: `T-1`, `T-1 and T-2`, `T-1, T-2 and T-3`."""
    return ' and '.join(keys) if len(keys) <= 2 else f'{", ".join(keys[:-1])} and {keys[-1]}'


def keys_of(given: Row) -> list[str]:
    """The tickets a command of a phase is for, by its payload."""
    return [one['ticket'] for one in given.get('group') or []] or [given.get('ticket', '')]


def others(given: Row, key: str) -> list[str]:
    """The tickets that this command runs for, or ran for, together with `key`."""
    return given.get('with') or [one for one in keys_of(given) if one != key]


def needed(settings: Row, step: Row, tickets: list[Row]) -> tuple[str, ...]:
    """What one machine must have to run this step for all these tickets."""
    words = [word for ticket in tickets for word in needs.of_command(settings, ticket, step)]
    return tuple(dict.fromkeys(words))


def split(store: Store, row: Row, result: Row) -> None:
    """Keeps what came of a run for a group as a record of each of its tickets. A run that failed says nothing
    of one of them alone, so its sentence says that each is run alone next."""
    given = row['payload']
    keys = keys_of(given)
    shared = {name: value for name, value in given.items() if name not in ('group', 'waited', 'server')}
    for one in given['group']:
        with_ = [key for key in keys if key != one['ticket']]
        its = dict(result)
        if its['outcome'] == 'failed':
            its['sentence'] = f'{its["sentence"]} It ran together with {said(with_)}, so each now runs alone.'
        store.add(
            'jobs',
            id=new_id(),
            machine=row['machine'],
            kind='command',
            session='',
            payload={
                **shared, 'ticket': one['ticket'], 'tickets': one['ticket'], 'branches': one['branch'],
                'head': one['head'], 'with': with_, 'of': row['id'], 'result': its,
            },
            entries=[],
            state='done' if its['outcome'] == 'success' else 'failed',
            error='' if its['outcome'] == 'success' else its['sentence'],
            created=row['created'],
            taken=row['taken'],
            finished=now(),
        )  # fmt: skip


def records(store: Store, id: str) -> list[str]:
    """The records that `split` kept of this run, one for each ticket, in the order of the group."""
    rows = store.all(
        "SELECT id FROM jobs WHERE kind = 'command' AND json_extract(payload, '$.of') = ? ORDER BY rowid", id
    )
    return [row['id'] for row in rows]


def counted(store: Store, project: str) -> list[Row]:
    """For each command of a phase that ran in the last DAYS: how many runs were judged, the most tickets that
    waited for it at once, and how many runs failed. By these the owner sets the number that go together. A
    run that could not run judged nothing, and is not counted. A run after which the work of one of its
    tickets was not there failed too."""
    projects.get(store, project)
    rows = store.all(
        "SELECT id, payload FROM jobs WHERE kind = 'command' AND state IN ('done', 'failed')"
        " AND finished >= ? AND json_extract(payload, '$.project') = ? ORDER BY rowid",
        now() - DAYS * 86400,
        project,
    )
    bad = {_run(row) for row in rows if (row['payload'].get('result') or {}).get('outcome') == 'failed'}
    lines: dict[tuple[str, str], Row] = {}
    for row in rows:
        given = row['payload']
        if not given.get('waited') or (given.get('result') or {}).get('outcome') == 'could not run':
            continue
        state, command = given['state'], given['command']
        line = lines.setdefault(
            (state, command), {'state': state, 'command': command, 'runs': 0, 'waited': 0, 'failed': 0}
        )
        line['runs'] += 1
        line['waited'] = max(line['waited'], given['waited'])
        line['failed'] += row['id'] in bad
    return list(lines.values())


def _run(row: Row) -> str:
    """The run this row is of: itself, or the one it is a ticket's record of."""
    return row['payload'].get('of') or row['id']
