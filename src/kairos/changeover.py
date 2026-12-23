"""The change-over of a project from its old rules to phases of steps (KAI-335).

A project that was there before phases of steps is carried over by a table: each of its states becomes which
phase it has, who works there, and what a ticket standing there does next. `table` writes that table down,
and the owner sees it first. `switch` makes the change on the table the owner was shown, by its digest, and
`undo` takes it back: the phases the project had before are put back, so nothing is lost. A project added now
starts on steps and has no change-over (`projects.create`).

Sessions that run at the switch keep the old rules until they end: each is marked `crossed` (results.py,
rules.py), so ending without a result is no 'could not run' and no second session starts beside it.
`_check_seen_since` in tickets_move.py stays as it is.

What the table does not do yet: a Ready ticket that a worker starts on is not moved by a phase (phases hold
only active states), so somebody moves it on by hand, as the table says.
"""

import hashlib
import json

from kairos import projects
from kairos.errors import Refused
from kairos.store import Row, Store, new_id, now
from kairos.who import Who

OLD, STEPS = projects.OLD_FLOW, projects.STEPS_FLOW  # what `projects.flow` says
LIVE, UNDONE = 'live', 'undone'  # what a change-over says
AGENT = {'kind': 'agent'}


def table(store: Store, project: str) -> Row:
    """The change-over of a project as it would be made now: one row a state, the phases it gives, and a
    digest of all of it. The switch is made only on the digest the owner was shown. `problem`: why the table
    does not hold, when the phases would not check; the switch then does not go on."""
    row = projects.get(store, project)
    settings = row['settings']
    rows = _rows(settings)
    phases = {one['state']: one['phase'] for one in rows if one['phase']}
    try:
        projects._check_phases({**settings, 'phases': phases})
        problem = ''
    except Refused as refused:
        problem = str(refused)
    notes = []
    if phases:
        notes.append(
            'A done ticket is no longer checked to be on the main branch: a project with phases of steps is'
            ' not held to it. Its landing, if it has one, is a step.'
        )
    body = {'project': project, 'rows': rows, 'phases': phases}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return {**body, 'flow': row['flow'], 'problem': problem, 'notes': notes, 'digest': digest}


def _rows(settings: Row) -> list[Row]:
    states = settings['states']
    workers = settings['workers']
    out = []
    back = ''  # the last state in progress that has a worker: where a failure of this one goes back to
    for n, state in enumerate(states):
        who = workers.get(state['id']) or ''
        base = {'state': state['id'], 'title': state['title'], 'column': state['column'], 'who': who}
        if state['column'] == 'closed':
            out.append(
                {**base, 'phase': None, 'passes_to': '', 'back_to': '', 'does': 'Nothing: it is closed.'}
            )
            continue
        if state['column'] == 'backlog' or not who:
            nobody = 'Nobody moves it on: a person or the orchestrator does.'
            says = f'{who} works on it. {nobody}' if who else nobody
            out.append({**base, 'phase': None, 'passes_to': '', 'back_to': '', 'does': says})
            continue
        passes = states[n + 1]['id'] if n + 1 < len(states) else ''
        here = back or state['id']  # the first one in progress goes back to itself: its agent works it again
        back = state['id']
        title = {s['id']: s['title'] for s in states}
        out.append(
            {
                **base,
                'phase': {'steps': [AGENT], 'back': here},
                'passes_to': passes,
                'back_to': here,
                'does': f'{who} works on it. Success moves it to {title.get(passes, "nothing")};'
                f' a failure sends it back to {title[here]}.',
            }
        )
    return out


def switch(store: Store, who: Who, project: str, shown: str) -> Row:
    """The project goes over to phases of steps, on the table it was shown (`shown`: its digest). Refused when
    the table has changed since, or does not hold, or when the project is on steps already."""
    who.only_owner('change a project over to phases of steps')
    with store.change():
        one = projects.get(store, project)
        if one['flow'] != OLD:
            raise Refused(f'{one["name"]} is on phases of steps already.', 409)
        current = table(store, project)
        if not shown or shown != current['digest']:
            raise Refused(
                'The table of the change-over is not the one you were shown, or it has changed since: look at'
                ' it again, then switch on it.',
                409,
            )
        if current['problem']:
            raise Refused(f'The table does not hold: {current["problem"]}', 409)
        projects.update(store, who, project, settings={'phases': current['phases']})
        store.set('projects', {'id': project}, flow=STEPS)
        store.add(
            'changeovers', id=new_id(), project=project, state=LIVE, at=now(), by=who.name,
            shown_table={'rows': current['rows'], 'phases': current['phases']},
            phases_before=one['settings']['phases'],
        )  # fmt: skip
        _cross(store, project)
        _note(store, who, project, 'The flow changed over to phases of steps, by its table.')
    return table(store, project)


def undo(store: Store, who: Who, project: str) -> Row:
    """Takes the change-over back: the phases the project had before are put back, and its open sessions keep
    the old rules until they end, as at the switch."""
    who.only_owner('take a change-over back')
    with store.change():
        one = projects.get(store, project)
        if one['flow'] != STEPS:
            raise Refused(f'{one["name"]} has its old rules: there is no change-over to take back.', 409)
        row = store.one(
            'SELECT * FROM changeovers WHERE project = ? AND state = ? ORDER BY at DESC LIMIT 1',
            project,
            LIVE,
        )
        if row is None:
            raise Refused(f'There is no change-over of {one["name"]} to take back.', 409)
        projects.update(store, who, project, settings={'phases': row['phases_before']})
        store.set('projects', {'id': project}, flow=OLD)
        store.set('changeovers', {'id': row['id']}, state=UNDONE)
        _cross(store, project)
        _note(store, who, project, 'The change-over to phases of steps was taken back.')
    return table(store, project)


def _cross(store: Store, project: str) -> None:
    """Every session of the project that is open now ran through the switch: it keeps the old rules until it
    ends. Each is written through `Store.set`, so the clock keeps its time (clock.around)."""
    open_now = store.all(
        "SELECT id FROM sessions WHERE project = ? AND state NOT IN ('ended', 'failed')", project
    )  # the states of OVER in floor/shared.py
    for row in open_now:
        store.set('sessions', {'id': row['id']}, crossed=1)


def _note(store: Store, who: Who, project: str, text: str) -> None:
    store.add('activity', project=project, kind='project', text=text, by=who.name, speaker=who.kind, at=now())
    store.tell(project, 'activity')
    store.tell('', 'projects')
