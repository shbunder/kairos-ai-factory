"""What the page and the tool say of upkeep: the jobs a project can turn on, and what came of those that are
on. A job that is on is an ordinary line of the schedule (schedule.py); nothing is kept here."""

from kairos import catalogue, projects
from kairos.floor import place
from kairos.store import Row, Store

RUNS = 10  # the last sessions of a line that its counts look at


def offered(store: Store, project: str) -> list[Row]:
    """The catalogue for this project. `why`: why it cannot be turned on here, empty when it can."""
    one = projects.get(store, project)
    asked = {job['id']: tuple(job['needs']) for job in catalogue.jobs().values()}
    lacks = {words: place.lacking(store, one, words) for words in set(asked.values())}
    return [{**job, 'why': lacks[asked[job['id']]]} for job in catalogue.jobs().values()]


def counts(store: Store, project: str) -> dict[str, Row]:
    """Of each line, by its id, over its last sessions: how many `runs`, the findings they `added`, and of
    those the `taken` up and the `dropped`. The others still wait. `last`: what its newest session added.
    Dropped: it stands in the state for what is given up, whoever put it there. Taken up: it left the first
    state, or somebody wrote on it, as in `rules.nobody_took_up`."""
    states = projects.get(store, project)['settings']['states']
    dropped = {state['id'] for state in [s for s in states if s['column'] == 'closed'][1:]}
    out: dict[str, Row] = {}
    for row in store.all(
        'SELECT r.schedule AS line, t.state, EXISTS (SELECT 1 FROM activity a WHERE a.project = t.project'
        " AND a.ticket = t.key AND a.kind != 'new') AS touched, r.n"
        ' FROM (SELECT id, schedule, ROW_NUMBER() OVER (PARTITION BY schedule ORDER BY started DESC, rowid'
        ' DESC) AS n FROM sessions WHERE project = ? AND schedule IS NOT NULL) r'
        ' LEFT JOIN tickets t ON t.found_by = r.id AND t.project = ? WHERE r.n <= ?',
        project, project, RUNS,
    ):  # fmt: skip
        one = out.setdefault(row['line'], {'runs': 0, 'added': 0, 'last': 0, 'taken': 0, 'dropped': 0})
        one['runs'] = max(one['runs'], row['n'])
        if row['state'] is None:  # a session that added nothing
            continue
        one['added'] += 1
        one['last'] += row['n'] == 1
        if row['state'] in dropped:
            one['dropped'] += 1
        elif row['state'] != states[0]['id'] or row['touched']:
            one['taken'] += 1
    return out
