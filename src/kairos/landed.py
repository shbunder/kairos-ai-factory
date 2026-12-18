"""Whether a ticket's work is on the main branch, as the machines see it.

The hub has no code and calls no machine. Each runner tells every few seconds what it sees of each branch,
and this compares what they told.
"""

from kairos import projects
from kairos.store import Row, Store


def differences(store: Store, project: str, ticket: Row) -> dict[str, str]:
    """Why its work does not count as on the main branch: each kind of difference once, in words for people.
    Empty when all of it is there. A ticket without a branch has nothing to compare."""
    its = projects.place(store, project, ticket['repo'])
    if not ticket['branch'] or not its['address']:
        return {}
    branch = projects.shown_as(its['name'], ticket['branch'])
    if ticket['branch'] == its['branch']:
        return {'main': f'Its branch is {branch}, the main branch itself: that does not show what was done.'}
    seen = store.all(
        "SELECT b.data, COALESCE(json_extract(m.report, '$.name'), b.machine) AS called FROM branches b"
        ' LEFT JOIN machines m ON m.id = b.machine WHERE b.project = ? AND b.name = ?',
        project,
        branch,
    )
    if not seen:
        return {'unseen': f'No machine sees its branch {branch}.'}
    out: dict[str, str] = {}
    for one in seen:  # also where an older commit stands: the newest may be the one on the server
        if one['data'].get('apart'):
            out['apart'] = f'{branch} is at another commit on {one["called"]} than on the server.'
    for one in _that_count(seen):
        data = one['data']
        if data.get('dirty'):
            out['dirty'] = f'The folder of {branch} on {one["called"]} has changes that are not committed.'
        # The same commit may be on a machine that looked at the main branch longer ago.
        same = [other['data'] for other in seen if other['data'].get('at') == data.get('at')]
        if not any(_is_in(other) for other in same):
            n = data.get('ahead', 0)
            many = f'{n} commit{"" if n == 1 else "s"}'
            out['ahead'] = f'{many} of {branch} not on {its["branch"]}, as {one["called"]} sees it.'
    return out


def stays_known(data: Row) -> bool:
    """Whether a branch that is gone still proves its work: a machine saw all of it on the main branch."""
    return bool(data.get('landed')) and not data.get('apart') and not data.get('dirty')


def _that_count(seen: list[Row]) -> list[Row]:
    """Where the branch is newest, and where it stands only on that machine: nobody else built on that."""
    newest = max(one['data'].get('at', 0) for one in seen)
    return [one for one in seen if one['data'].get('at', 0) == newest or not one['data'].get('remote')]


def _is_in(data: Row) -> bool:
    """`landed` also knows work that came there as other commits. A runner from before that counts them."""
    return bool(data.get('landed', data.get('ahead') == 0))
