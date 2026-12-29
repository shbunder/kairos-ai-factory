"""A branch that moved outside the flow (KAI-320).

A project that lists its branches names which of them a step moves: the `to` of a command in a phase and the
`moves` of a line of the schedule, shown with an arrow. Kairos never moves a branch itself; it keeps each
commit that such a step was seen to put the branch at (`commands.moved`), and the first one it saw the branch
at. When the machines see the branch at any other commit, while no step that moves it is open, it moved in
another way: by hand, or by a command that pushed more than it proved. The owner is told so once for each
such commit, on the board and with a card that only wants *Seen*. A project with one branch sees nothing of
this.
"""

from kairos import asks, hearing, projects, tickets
from kairos.floor import commands
from kairos.floor.shared import apart
from kairos.store import Row, Store, now
from kairos.who import KAIROS


def tell_outside(store: Store) -> None:
    """One round of the clock: each branch with an arrow of each project that lists its branches."""
    for row in store.all('SELECT id FROM projects WHERE archived = 0 ORDER BY id'):
        with apart(row['id']):
            settings = projects.get(store, row['id'])['settings']
            if not settings['branches']:
                continue
            for branch in sorted(moved_by_steps(store, row['id'], settings)):
                with store.change():
                    _look(store, row['id'], branch)


def moved_by_steps(store: Store, project: str, settings: Row) -> set[str]:
    """The branches a step of this project moves: an arrow on the page."""
    out = {
        step['to']
        for spec in settings['phases'].values()
        for step in projects.steps_of(spec)
        if step['kind'] == 'command' and step.get('to')
    }
    lines = store.all("SELECT moves FROM schedule WHERE project = ? AND moves != ''", project)
    return out | {line['moves'] for line in lines}


def _look(store: Store, project: str, branch: str) -> None:
    tip = commands.head_of(store, project, branch)
    if not tip or _moving(store, project, branch):
        return
    rows = store.all('SELECT commit_sha FROM flow_tips WHERE project = ? AND branch = ?', project, branch)
    known = {row['commit_sha'] for row in rows}
    first = not known
    keys = ('project', 'branch', 'commit_sha')
    store.put('flow_tips', keys, project=project, branch=branch, commit_sha=tip, at=now())
    if first or tip in known:
        return  # the first sight of it is where the flow found it
    text = (
        f'{branch} moved outside the flow: it is at commit {tip[:12]}, and no step of the flow put it there.'
        f' Only a step with an arrow to {branch} is meant to move it.'
    )
    tickets.note(store, project, None, 'run_trouble', text, KAIROS)
    asks.add(
        store, KAIROS, project, text,
        f'See who moved it, and whether what is on {branch} now was proven. Kairos changes nothing of it.',
        ['Seen'], says='outside',
    )  # fmt: skip


def _moving(store: Store, project: str, branch: str) -> bool:
    """Whether a command that moves this branch is open: given, at work, or over and waiting to be judged."""
    states = (*hearing.OFFERED, *hearing.IN_HAND)
    marks = ', '.join('?' * len(states))
    rows = store.all(
        f"SELECT payload FROM jobs WHERE kind = 'command' AND (state IN ({marks})"  # noqa: S608
        " OR (state = 'done' AND json_extract(payload, '$.verdict') = 'pending'))",
        *states,
    )
    return any(r['payload'].get('project') == project and r['payload'].get('to') == branch for r in rows)
