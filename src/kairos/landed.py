"""Whether a ticket's work is on the main branch, as the machines see it.

The hub has no code and calls no machine. Each runner tells every few seconds what it sees of each branch,
and this compares what they told.
"""

from kairos import projects
from kairos.store import Row, Store


def difference(store: Store, project: str, ticket: Row) -> str:
    """What is not on the main branch, in words for people; nothing when all of it is. A ticket without a
    branch has nothing to compare."""
    its = projects.place(store, project, ticket['repo'])
    if ticket['branch'] in ('', its['branch']) or not its['address']:
        return ''
    branch = projects.shown_as(its['name'], ticket['branch'])
    seen = store.all(
        "SELECT b.data, COALESCE(json_extract(m.report, '$.name'), b.machine) AS called FROM branches b"
        ' LEFT JOIN machines m ON m.id = b.machine WHERE b.project = ? AND b.name = ?',
        project,
        branch,
    )
    if not seen:
        return f'No machine sees its branch {branch}.'
    for one in _that_count(seen):
        data = one['data']
        if data.get('dirty'):
            return f'The folder of {branch} on {one["called"]} has changes that are not committed.'
        # The same commit may be on a machine that looked at the main branch longer ago.
        same = [other['data'] for other in seen if other['data'].get('at') == data.get('at')]
        if not any(_is_in(other) for other in same):
            n = data.get('ahead', 0)
            many = f'{n} commit{"" if n == 1 else "s"}'
            return f'{many} of {branch} not on {its["branch"]}, as {one["called"]} sees it.'
    return ''


def _that_count(seen: list[Row]) -> list[Row]:
    """Where the branch is newest, and where it stands only on that machine: nobody else built on that."""
    newest = max(one['data'].get('at', 0) for one in seen)
    return [one for one in seen if one['data'].get('at', 0) == newest or not one['data'].get('remote')]


def _is_in(data: Row) -> bool:
    """`landed` also knows work that came there as other commits. A runner from before that counts them."""
    return bool(data.get('landed', data.get('ahead') == 0))
