"""Whether a ticket's work is on the main branch, or on another branch the project lists, as the machines see
it.

The hub has no code and calls no machine. Each runner tells every few seconds what it sees of each branch,
and this compares what they told: `landed` says whether it is on the main branch, and `on_branches` whether
it is on each other branch the project lists (KAI-320).
"""

from kairos import projects
from kairos.store import Row, Store


def differences(store: Store, project: str, ticket: Row, onto: str = '') -> list[str]:
    """Why its work does not count as on the main branch, in words for people. Empty when all of it is there.
    A ticket without a branch has nothing to compare. `onto`: the branch it must be on, when not the main one
    (a command that names the branch it moves, KAI-321)."""
    its, branch = projects.get(store, project), ticket['branch']
    main = onto or its['settings']['branch']
    other = '' if main == its['settings']['branch'] else main
    if not branch or not its['repo']:
        return []
    if branch == main:
        return [f'Its branch is {branch}, the main branch itself: that does not show what was done.']
    rows = store.all(
        "SELECT b.data, COALESCE(json_extract(m.report, '$.name'), b.machine) AS called FROM branches b"
        ' LEFT JOIN machines m ON m.id = b.machine WHERE b.project = ? AND b.name = ?',
        project,
        branch,
    )
    if not rows:
        return [f'No machine sees its branch {branch}.']
    seen = [{**one, 'on': row['called']} for row in rows for one in _commits(row['data'])]
    # The same commit may be on a machine that looked at the main branch longer ago.
    landed = {_id(one) for one in seen if _is_in(one, other)}
    # And what a machine saw on the server before somebody pushed more is of then. Only commits on the
    # server count here: one only on a machine's disk, however new its clock, says nothing of what was pushed.
    newest = max((one.get('at', 0) for one in seen if _on_server(one)), default=0)
    out = []
    for one in seen:
        if one.get('dirty'):  # a folder's changes are not in any commit, so no later push makes them old
            out.append(f'The folder of {branch} on {one["on"]} has changes that are not committed.')
        if _on_server(one) and one.get('at', 0) < newest:
            continue
        if _id(one) not in landed:
            n = one.get('ahead', 0)
            where = ' on the server' if one.get('server') else ''
            if other:  # `ahead` counts what is not on the main branch
                out.append(f'The work of {branch}{where} is not on {main}, as {one["on"]} sees it.')
                continue
            out.append(
                f'{projects.counted(n, "commit")} of {branch}{where} not on {main}, as {one["on"]} sees it.'
            )
    return out


def is_on(store: Store, project: str, ticket: Row, onto: str) -> bool:
    """Whether all of the ticket's work is on the branch `onto`, as the machines see it: a ticket with no
    branch, or nothing seen of it, is not."""
    if not ticket['branch'] or not store.one(
        'SELECT 1 FROM branches WHERE project = ? AND name = ?', project, ticket['branch']
    ):
        return False
    return not differences(store, project, ticket, onto)


def reports(store: Store, project: str, branch: str) -> list[Row]:
    """Per machine that has this branch: the commits it sees of it, and when it last reported. Where it has
    none of its own, `seen` is 0: it has not reported at all."""
    rows = store.all(
        'SELECT b.data, COALESCE(m.seen, 0) AS seen FROM branches b LEFT JOIN machines m ON m.id = b.machine'
        ' WHERE b.project = ? AND b.name = ?',
        project,
        branch,
    )
    return [
        {
            'seen': row['seen'],
            'commits': {one['commit'] for one in _commits(row['data']) if one.get('commit')},
        }
        for row in rows
    ]


def stays_known(data: Row) -> bool:
    """Whether a branch that is gone still proves its work: a machine saw all of it on the main branch, or on
    another branch the project lists."""
    if data.get('dirty'):
        return False
    ones = _commits(data)
    return all(_is_in(one) for one in ones) or any(
        all(_is_in(one, name) for one in ones) for name in (data.get('on_branches') or {})
    )


def _commits(data: Row) -> list[Row]:
    """What a machine sees of a branch: its own commit, and the server's when that is another."""
    there = data.get('there')
    return [data, {**there, 'pushed': True, 'server': True}] if there else [data]


def _id(one: Row) -> object:
    return one.get('commit') or one.get('at')


def _on_server(one: Row) -> bool:
    """Whether the commit was on the server at the machine's last fetch. An older runner says `remote`."""
    return bool(one.get('pushed', one.get('remote')))


def _is_in(one: Row, other: str = '') -> bool:
    """`landed` also knows work that came there as other commits. A runner from before that counts them.
    `other`: a branch the project lists beside the main one, of which the runner says it in `on_branches`."""
    if other:
        return bool((one.get('on_branches') or {}).get(other))
    return bool(one.get('landed', one.get('ahead') == 0))
