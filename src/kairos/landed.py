"""Whether a ticket's work is on the main branch, as the machines see it.

The hub has no code and calls no machine. Each runner tells every few seconds what it sees of each branch,
and this compares what they told.
"""

from kairos import projects
from kairos.store import Row, Store


def differences(store: Store, project: str, ticket: Row, onto: str = '') -> list[str]:
    """Why its work does not count as on the main branch, in words for people. Empty when all of it is there.
    A ticket without a branch has nothing to compare. `onto`: the branch it must be on, when not the main one
    (a command that names the branch it moves, KAI-321)."""
    its, branch = projects.get(store, project), ticket['branch']
    main = onto or its['settings']['branch']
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
    landed = {_id(one) for one in seen if _is_in(one)}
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
            out.append(
                f'{projects.counted(n, "commit")} of {branch}{where} not on {main}, as {one["on"]} sees it.'
            )
    return out


def on_server_since(store: Store, project: str, branch: str, onto: str, since: float) -> list[str] | None:
    """Whether the work of `branch` is on `onto` on the server, as the machines that fetched from it after
    `since` saw it (KAI-382). None when no machine has fetched since then: a machine that is off, or has not
    looked yet, says nothing of what was pushed after its last look. Empty when one of them saw all of it on
    `onto`; else why not, in words for people. Only the server counts: a machine's own folder does not."""
    rows = store.all(
        "SELECT b.data, m.report, COALESCE(json_extract(m.report, '$.name'), b.machine) AS called"
        ' FROM branches b JOIN machines m ON m.id = b.machine WHERE b.project = ? AND b.name = ?',
        project,
        branch,
    )
    fresh = [row for row in rows if fetched(row, project) > since]
    if not fresh:
        return None
    out = []
    for row in fresh:
        data = row['data']
        there = data.get('there') or (data if _on_server(data) else None)
        if there is None:
            out.append(f'{branch} is not on the server, as {row["called"]} sees it.')
        elif _is_in(there):
            return []
        else:
            n = there.get('ahead', 0)
            out.append(
                f'{projects.counted(n, "commit")} of {branch} on the server not on {onto},'
                f' as {row["called"]} sees it.'
            )
    return out


def fetched(row: Row, project: str) -> float:
    """When the machine last fetched the project from its server, by the hub's clock (`fetched`, which the
    hub writes in from what its report says, `floor/machines.py`). 0 when it does not say: a runner before
    KAI-382, or one whose fetches fail."""
    setup = ((row['report'] or {}).get('setup') or {}).get(project) or {}
    at = setup.get('fetched')
    return float(at) if type(at) in (int, float) else 0.0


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
    """Whether a branch that is gone still proves its work: a machine saw all of it on the main branch."""
    return not data.get('dirty') and all(_is_in(one) for one in _commits(data))


def _commits(data: Row) -> list[Row]:
    """What a machine sees of a branch: its own commit, and the server's when that is another."""
    there = data.get('there')
    return [data, {**there, 'pushed': True, 'server': True}] if there else [data]


def _id(one: Row) -> object:
    return one.get('commit') or one.get('at')


def _on_server(one: Row) -> bool:
    """Whether the commit was on the server at the machine's last fetch. An older runner says `remote`."""
    return bool(one.get('pushed', one.get('remote')))


def _is_in(one: Row) -> bool:
    """`landed` also knows work that came there as other commits. A runner from before that counts them."""
    return bool(one.get('landed', one.get('ahead') == 0))
