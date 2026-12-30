"""Finished branches (KAI-208): which ones the machines may remove, and the list of what was removed.

A branch may go when all of this holds: Kairos named it, every ticket on it is closed, nobody works on it
and no command runs on it or waits to (`_held`), every commit of it, on each machine and on the server, is
itself on the main branch, and no machine has changes in its folder that are not committed (`_free`). Work
that came to main as another commit, or that is only on another branch the project lists, keeps its branch.
The runner looks at the commits and at its folders once more before it removes anything (`Workspaces.remove`
in runner/workspace.py), and only after the hub took its report: by what it reported a closed ticket stays
proven when its branch is gone.

What is gone is kept in `removed_branches` with its last commit. All of it is on main, so the commit stays,
and the branch can be made again from it. One that somebody brought back at that commit is left alone.
"""

import re

from kairos import hearing, projects, tickets
from kairos.floor.shared import OVER
from kairos.store import Row, Store, now
from kairos.who import Who

# What Kairos calls a branch: by the ticket it is for, or the first ticket of its group. A branch with a name
# that somebody chose, such as `develop`, is theirs, also when a ticket is on it.
NAMED = re.compile(r'(?:story|gate|group)/(.+)')


def for_machines(store: Store, project: str) -> tuple[list[str], list[str]]:
    """The branches whose tickets are all closed and that nobody works on, of which a machine may remove a
    clean folder that is on the server; and those it may remove whole, on the server too."""
    held, closed = _held(store, project), tickets.closed_keys(store, project)
    rows = store.all(
        "SELECT DISTINCT branch FROM tickets WHERE project = ? AND branch != '' ORDER BY branch", project
    )
    return [r['branch'] for r in rows if r['branch'] not in held], _free(store, project, held, set(closed))


def _free(store: Store, project: str, held: set[str], closed: set[str]) -> list[str]:
    seen: dict[str, list[Row]] = {}
    for row in store.all('SELECT name, data FROM branches WHERE project = ? ORDER BY name', project):
        if not row['data'].get('gone'):
            seen.setdefault(row['name'], []).append(row['data'])
    out = []
    for name, here in seen.items():
        named = NAMED.fullmatch(name)
        if named is None or named[1] not in closed or name in held or any(one.get('back') for one in here):
            continue
        # Another machine would take it from the server while somebody still works on it here.
        if any(data.get('dirty') for data in here):
            continue
        ones = [one for data in here for one in _commits(data)]
        # A machine that looked at main longer ago does not know yet that a commit is there: another one may.
        on_main = {one.get('commit') for one in ones if one.get('ahead') == 0}
        if all(one.get('commit') and one['commit'] in on_main for one in ones):
            out.append(name)
    return out


def _held(store: Store, project: str) -> set[str]:
    """The branches that stay whatever is on them: the project's own, those of a ticket that is open or that a
    session has, and those that a session, a command or a line of the schedule works on or is about to."""
    settings, closed = projects.get(store, project)['settings'], tickets.closed_keys(store, project)
    held = {settings['branch'], projects.start_of(settings), *settings['branches']}
    for row in store.all(
        "SELECT key, branch, session FROM tickets WHERE project = ? AND branch != ''", project
    ):
        if row['key'] not in closed or row['session']:
            held.add(row['branch'])
    over = hearing.marks(OVER)
    held |= {
        row['branch']
        for row in store.all(
            f'SELECT branch FROM sessions WHERE project = ? AND state NOT IN {over}',  # noqa: S608 - our own words
            project,
        )
    }
    for row in store.all('SELECT branch, moves FROM schedule WHERE project = ?', project):
        held |= {row['branch'], row['moves']}
    return held | _of_jobs(store, project)


def _of_jobs(store: Store, project: str) -> set[str]:
    """The branches of what the machines have in hand or are to take, and of a command that is over and still
    to be judged: that asks where its work is."""
    states = hearing.marks((*hearing.OFFERED, *hearing.IN_HAND))
    rows = store.all(
        f'SELECT payload FROM jobs WHERE state IN {states}'  # noqa: S608 - our own words
        " OR (state = 'done' AND json_extract(payload, '$.verdict') = 'pending')"
    )
    out: set[str] = set()
    for given in (row['payload'] for row in rows):
        if given.get('project', project) != project:
            continue
        # `branches` is the owner's own text when the owner asked for the command.
        out |= {given.get('ref', ''), given.get('to', ''), given.get('branch', '')}
        out |= set(re.split(r'[\s,]+', given.get('branches') or ''))
        out |= {one['branch'] for one in given.get('group') or []}
    return out


def _commits(data: Row) -> list[Row]:
    """What a machine sees of a branch: its own commit, and the server's when that is another."""
    return [data, data['there']] if data.get('there') else [data]


def see(store: Store, project: str, before: dict[str, Row], after: dict[str, Row]) -> None:
    """One machine's look at the branches, before it is kept: writes down each that is there no more with all
    of it on main, and marks in `after` one that is back at a commit it was gone with."""
    for name, branch in after.items():
        old = before.get(name, {})
        if (old.get('gone') or old.get('back')) and branch['commit'] in [
            o.get('commit') for o in _commits(old)
        ]:
            branch['back'] = True
    settings = projects.get(store, project)['settings']
    for name, data in before.items():
        ones = _commits(data)
        own = name == settings['branch'] or name in settings['branches']  # no longer told, and still there
        if name in after or data.get('gone') or own or not all(one.get('ahead') == 0 for one in ones):
            continue
        last = max(ones, key=lambda one: one.get('at') or 0)
        made = last.get('at') or 0
        newer = 'SELECT 1 FROM removed_branches WHERE project = ? AND name = ? AND made >= ?'
        if last.get('commit') and not store.one(newer, project, name, made):  # another machine told it
            store.put(
                'removed_branches', ('project', 'name', 'commit_sha'), project=project, name=name,
                commit_sha=last['commit'], subject=data.get('subject') or '', made=made, at=now(),
            )  # fmt: skip


def removed(store: Store, who: Who, project: str) -> list[Row]:
    """The branches that were removed, the newest first, each with its last commit and its ticket. Not one
    that a machine has at that commit now: it was brought back, or is not gone everywhere yet."""
    who.may_use(project)
    rows = store.all('SELECT name, data FROM branches WHERE project = ?', project)
    there = {
        (row['name'], one.get('commit'))
        for row in rows
        if not row['data'].get('gone')
        for one in _commits(row['data'])
    }
    of = {
        row['branch']: row['key']
        for row in store.all(
            "SELECT key, branch FROM tickets WHERE project = ? AND branch != '' ORDER BY group_of = key, key",
            project,
        )
    }
    every = 'SELECT * FROM removed_branches WHERE project = ? ORDER BY at DESC, name'
    return [
        {'name': row['name'], 'commit': row['commit_sha'], 'subject': row['subject'], 'at': row['at'],
         'ticket': of.get(row['name'])}
        for row in store.all(every, project)
        if (row['name'], row['commit_sha']) not in there
    ]  # fmt: skip
