"""The gates of the old way of working, ended when the hub starts."""

from kairos import landed, projects
from kairos.errors import Refused
from kairos.store import Row, Store
from kairos.tickets import get, note, passed_state
from kairos.tickets_move import _stand
from kairos.who import KAIROS

NO_GATES = 'Kairos has no gates any more.'


def end_gates(store: Store) -> int:
    """An earlier version had gates: tickets of the type `gate` over other tickets, which closed only with
    their gate after a test of what landed. Done means reviewed and on the main branch, so each ticket
    under an open gate that waited there closes, and each gate is closed and becomes a task over nothing.
    Done when the hub starts, after `end_gates` in floor/orchestrator.py ended the sessions. It says how many
    gates it ended. A fault with one gate leaves the others alone."""
    ended = 0
    for row in store.all("SELECT project, key FROM tickets WHERE type = 'gate' ORDER BY project, key"):
        try:
            with store.change():
                _end_gate(store, row['project'], row['key'])
            ended += 1
        except Exception as problem:
            print(f'kairos: the gate {row["key"]} of {row["project"]} was not ended: {problem!r}', flush=True)
    return ended


LEFT_STATES = ('landed',)  # what an earlier version kept for its gates: the state On main


LEFT_AGENTS = ('tester', 'lander')  # and the agents QA and Lander, who worked on them


def end_left_behind(store: Store) -> int:
    """An earlier version had gates, with the state On main and the agents QA and Lander. Nothing uses
    them any more, and the page cannot take them out, so the hub does, once, when it starts, after
    `end_gates`. The state goes if no ticket stands in it and no worker is on it. An agent goes if no
    state, schedule line or ticket names it. Says how many projects it changed; a second start changes
    nothing."""
    changed = 0
    for row in store.all('SELECT id, settings FROM projects ORDER BY id'):
        settings, said = _without_left_behind(store, row['id'], row['settings'])
        if said:
            with store.change():
                store.set('projects', {'id': row['id']}, settings=settings)
                for text in said:
                    note(store, row['id'], None, 'project', text, KAIROS)
            store.tell('', 'projects')
            changed += 1
    return changed


def _without_left_behind(store: Store, project: str, kept: Row) -> tuple[Row, list[str]]:
    settings = dict(kept)
    said: list[str] = []
    workers = settings.get('workers', {})
    holds = {
        row['state'] for row in store.all('SELECT DISTINCT state FROM tickets WHERE project = ?', project)
    }
    states = settings.get('states', [])
    gone = [
        s
        for s in states
        if isinstance(s, dict) and s.get('id') in LEFT_STATES and s['id'] not in holds | set(workers)
    ]
    if gone and not _keeps_every_column([s for s in states if s not in gone]):
        gone = []
    if gone:
        ids = {s['id'] for s in gone}
        settings['states'] = [s for s in states if s not in gone]
        settings['at_most'] = {k: v for k, v in settings.get('at_most', {}).items() if k not in ids}
        for s in gone:
            title = s.get('title', s['id'])
            said.append(f'The state {title} is taken out: no ticket stands in it and no worker is on it.')
    named = {*workers.values()}
    named |= {row['role'] for row in store.all('SELECT role FROM schedule WHERE project = ?', project)}
    named |= {row['assignee'] for row in store.all('SELECT assignee FROM tickets WHERE project = ?', project)}
    agents = settings.get('agents', [])
    gone_agents = [
        a for a in agents if isinstance(a, dict) and a.get('id') in LEFT_AGENTS and a['id'] not in named
    ]
    if gone_agents:
        settings['agents'] = [a for a in agents if a not in gone_agents]
        for a in gone_agents:
            name = a.get('name', a['id'])
            said.append(f'The agent {name} is taken out: no state, schedule line or ticket names it.')
    return settings, said


def _keeps_every_column(states: list[Row]) -> bool:
    try:
        projects.check_states(states)
    except Refused:
        return False
    return True


def _end_gate(store: Store, project: str, key: str) -> None:
    gate = get(store, project, key)
    settings = projects.get(store, project)['settings']
    column = {s['id']: s['column'] for s in settings['states']}
    closed = [s for s in settings['states'] if s['column'] == 'closed']
    if column.get(gate['state']) != 'closed':
        for under in gate['covers']:
            _close_reviewed(store, project, settings, under)
        target = closed[0 if column.get(gate['state']) == 'active' else -1]
        _stand(store, project, settings, gate, target)
        note(store, project, key, 'move', f'{target["title"]}: {NO_GATES}', KAIROS, state=target['title'])
    store.set('tickets', {'project': project, 'key': key}, type='task', covers=[])
    store.tell(project, 'tickets')


def _close_reviewed(store: Store, project: str, settings: Row, key: str) -> None:
    """A ticket that stood under a gate is done when it waited where no role works on it and its work is on
    the main branch. One that is not there stays, and so does one in or before a state of the owner's."""
    ticket = store.one('SELECT * FROM tickets WHERE project = ? AND key = ?', project, key)
    states = settings['states']
    ids = [s['id'] for s in states]
    if ticket is None or ticket['state'] not in ids:
        return
    here, passed = ids.index(ticket['state']), ids.index(passed_state(settings))
    if states[here]['column'] != 'active' or settings['workers'].get(ticket['state']):
        return
    if any(s.get('owner') for s in states[here : passed + 1]):
        return
    if landed.differences(store, project, ticket):
        return
    _stand(store, project, settings, ticket, states[passed])
    text = f'{states[passed]["title"]}: reviewed and on the main branch. {NO_GATES}'
    note(store, project, key, 'move', text, KAIROS, state=states[passed]['title'])
