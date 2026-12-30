"""Jobs: the work a machine takes, and what it hands back when it finishes."""

from collections.abc import Callable, Iterable

from kairos import crew, hearing, projects, screens, spoken, tickets
from kairos.errors import missing
from kairos.floor import commands, phases
from kairos.floor.machines import is_installing, machines, refused_by, seen_again
from kairos.floor.place import _running_agent, let_on
from kairos.floor.runs import RUN_RULE
from kairos.floor.sessions import _over, _said_after, cleared, end
from kairos.floor.shared import OVER, _cut_to, _job, _log, is_lead, leaving, session, stop_failed
from kairos.floor.words import _given, role_text
from kairos.store import Row, Store, now
from kairos.who import READ_ONLY

AGAIN = 30.0  # a job taken this many seconds ago, and not finished, is offered again


JOB_ERROR = 4000  # signs of why a job failed: kept with the job, and told with its session


def take(
    store: Store,
    name: str,
    mine: Callable[[], bool] = lambda: True,
    commands_held: Iterable[str] | None = None,
) -> list[Row]:
    """The jobs for this machine, in order, each with what its session needs. One it took and said nothing
    about is offered again: the answer may have got lost on the way. A runner does each job once. `mine` says
    whether the call asking still counts; when it does not, it takes none. `commands_held`: the commands the
    runner says it holds (None: it says nothing). A command it does not hold, that it took and said nothing
    about, is offered again (hearing.offered)."""
    out = []
    with store.change():
        if not mine():
            return out
        seen_again(store, name)
        store.set('machines', {'id': name}, seen=now())  # whoever asks for work is on
        let_on(store, name)
        held = is_installing(store, name)  # an install holds it: nothing new starts there until it is done
        refused = bool(refused_by(store, name))  # its last report is of another protocol: no command for it
        for job in hearing.offered(store, name, now() - AGAIN, commands_held):
            if job['kind'] == 'command' and (held or refused):
                continue  # an install holds the machine, or it is refused: the command waits for it
            # One in hand is offered again also while an install holds the machine: the runner starts
            # nothing of it then, and says what came of it, or leaves it. Else it would hold the install up.
            kept_back = held and job['state'] not in hearing.IN_HAND
            if job['kind'] in ('start', 'say') and (kept_back or not _may_hear(store, job['session'])):
                continue
            taken = now()  # the take this is: a machine that leaves it says so by this stamp
            if not job['session']:
                hearing.happens(store, 'take', [job], taken=taken)
                out.append({'id': job['id'], 'kind': job['kind'], 'taken': taken, **job['payload']})
                continue
            one = session(store, job['session'])
            try:
                details = {} if job['kind'] == 'stop' else _details(store, one)
                payload = _given(store, one, job)
            except Exception as problem:  # such as a role that was removed: the other jobs go on
                hearing.happens(store, 'take', [job], taken=taken)
                finished(store, name, job['id'], f'This could not be handed to its machine: {problem}')
                continue
            hearing.happens(store, 'take', [job], taken=taken)
            entry = {'id': job['id'], 'kind': job['kind'], 'taken': taken, 'session': one['id']}
            out.append({**entry, **details, **payload})
    return out


def _may_hear(store: Store, id: str) -> bool:
    """Whether words go to this session now. One that is over or has to stop is never opened for them, and one
    that is held waits for a place.

    There are never two orchestrators at work in one project: a fresh one starts only when the one before it
    is over. When that one's machine is off nobody can stop it now, so it is over for the hub: its key is
    dead, and its program is stopped as soon as that machine is back."""
    one = session(store, id)
    if one['state'] in (*OVER, 'held') or leaving(store, id):
        return False
    if not is_lead(one) or not hearing.waits(store, id, 'start'):
        return True
    others = store.all(
        'SELECT id, machine FROM sessions WHERE project = ? AND role = ? AND id != ? AND ours = 1'
        " AND lead_of = '' AND state NOT IN ('ended', 'failed')",
        one['project'],
        one['role'],
        id,
    )
    failed = {other['id'] for other in others if stop_failed(store, other['id'])}
    for other in others:  # its stop failed: it is over for the hub now, as when its machine is off for good
        if other['id'] in failed:
            end(store, other['id'], 'ended', 'Its stop failed, so the factory no longer waits for it.')
            _job(store, other['machine'], 'stop', other['id'], {'owner': False, 'away': False})
    others = [other for other in others if other['id'] not in failed]
    on = {m['id'] for m in machines(store) if m['on']} if others else set()
    if any(other['machine'] in on for other in others):
        return False
    for other in others:
        if not leaving(store, other['id']):
            _job(store, other['machine'], 'stop', other['id'], {'owner': False, 'away': False})
        end(store, other['id'], 'ended', 'Its machine was off when a fresh one started.')
    return True


def _details(store: Store, one: Row) -> Row:
    project = projects.get(store, one['project'])
    settings = project['settings']
    ticket = tickets.get(store, one['project'], one['ticket']) if one['ticket'] else None
    return {
        'project': project['id'],
        'repo': project['repo'],
        # what it is told and compared with (`.claude`, the memory): the main branch, the proven one
        'base': settings['branch'],
        # where a new branch of a ticket starts: may be another branch of the project (KAI-320)
        'start': projects.start_of(settings),
        'role': one['role'],
        'lead': is_lead(one),
        'reads_only': one['role'] in READ_ONLY,  # it reads, and its tools say so
        'builds': _builds(settings, one['role'], ticket),  # its folder refuses a push to the main branch
        'role_text': role_text(store, project['id'], one['role'])
        + (f'\n\n{spoken.RULE}' if is_lead(one) else '')
        + (f'\n\n{RUN_RULE}' if one['schedule'] is not None else _keeps(store, one)),
        'scheduled': one['schedule'] is not None,
        'most_cost': max(0.01, one['most']['cost'] - one['cost']) if one['most'].get('cost') else 0,
        'name': one['name'],
        'called': crew.called(project, one),
        'ticket': one['ticket'],
        'branch': one['branch'],
        'model': crew.agent(settings, one['role'])['model'],
        'effort': crew.agent(settings, one['role'])['effort'],
        'agent': _running_agent(store, one, settings),
        'permission_mode': settings['permission_mode'],
    }


def _builds(settings: Row, role: str, ticket: Row | None) -> bool:
    """Whether this agent is here to build. One that also has a later state, such as the review, does not
    build while the ticket stands there."""
    if ticket is None or role not in tickets.builder_roles(settings):
        return False
    return ticket['state'] in ('ready', 'building') or crew.by_state(settings, ticket) != role


def _keeps(store: Store, one: Row) -> str:
    """Only the ids of its pages: other agents wrote the rest, and nobody but the owner says what an agent is
    told."""
    if not (kept := screens.kept_by(store, one['project'], one['role'])):
        return ''
    return (
        f'\n\n## Pages you keep\n\nYou keep these screens of the project in Kairos: {", ".join(kept)}.'
        ' `project_screens` says what each is for and when it changes. Keep them true with `save_screen` and'
        ' `post_to_screen`, and take away what no longer holds with `remove_from_screen` and `remove_screen`.'
    )


def _job_left(store: Store, row: Row, stamp: float) -> None:
    """A machine leaves a job of the take at `stamp`. A job taken again since has another stamp: it stands."""
    with store.change():
        if row['taken'] == stamp:
            hearing.happens(store, 'leave', [row])


def _went_through(store: Store, one: Row, row: Row, error: str) -> None:
    """A start that went through: a refusal for a setting that stands on the page is cleared."""
    if not error and row['kind'] == 'start':
        cleared(store, one)


def finished(
    store: Store,
    name: str,
    job: str,
    error: str = '',
    away: bool = False,
    reason: str = '',
    left: float | None = None,
    result: Row | None = None,
    server: Row | None = None,
) -> None:
    """What came of a job, as its machine tells it. `away`: a stop that only asked for it, as the work goes on
    outside the machine: that session is over when its machine says so. `reason`: why it failed, if it did.
    `left`: the stamp of a take the machine is over for, before any program of the job would start: it is not
    started there. A stamp of another take, which a newer one has replaced, changes nothing. `server`: what
    the machine saw on the server once a command had ended (`commands.looked`): with the result of that
    command, or with a look it was asked for since (`looks.differs`)."""
    error = _cut_to(error, JOB_ERROR)  # kept with the job, and told with its session
    row = store.one('SELECT * FROM jobs WHERE id = ? AND machine = ?', job, name)
    if row is None:
        raise missing('That job')
    if row['state'] not in hearing.IN_HAND:  # told already, heard, or taken back when the runner began anew
        return
    if left is not None:  # nothing of it was said to any session: its session is as it was
        return _job_left(store, row, left)
    if row['kind'] == 'command':  # its own outcome, with the output: nothing else is said of a command
        # In one change with the move of its ticket: else the clock sees no open command on a ticket that
        # still waits for one, and gives it again (KAI-396). When it fails, the runner hands it in again.
        with store.change():
            commands.finished(store, row, result, error, server)
            phases.outcome(store, row['id'])  # a command of a ticket's phase moves the ticket (KAI-321)
        return
    if row['kind'] == 'see' and server:
        store.set('jobs', {'id': row['id']}, payload={**row['payload'], 'server': server})
    _settled(store, row, error, away, reason)


STARTING = ('queued', 'starting')  # a session whose start has not been heard as begun


def _settled(store: Store, row: Row, error: str, away: bool, reason: str) -> None:
    """What a job that is not a command does to its session, once its machine says what came of it."""
    with store.change():
        hearing.happens(store, 'fail' if error else 'done', [row], error=error, finished=now())
        if not row['session']:
            return
        one = session(store, row['session'])
        leaves = leaving(store, one['id'])  # else it was woken up since
        if error:
            stops = row['kind'] != 'look' and leaves  # its end is up to that
            # a start reported late, of a session at work already (an away one keeps its own rule)
            late = row['kind'] == 'start' and one['state'] not in STARTING and not one['away']
            if row['kind'] not in ('start', 'say', 'look') or stops or late:
                _log(store, one['id'], 'trouble', error)
            elif one['state'] not in OVER:  # else how it ended stays as it is
                _over(store, one['id'], 'failed', error, reason)
        elif (
            row['kind'] == 'stop'
            and leaves
            and not (away or one['away'] or one['state'] in OVER or _said_after(store, row))
        ):
            end(store, one['id'], 'ended')  # its program is gone, and that news got lost
        _went_through(store, one, row, error)
    if error:
        store.tell(one['project'] or '', 'sessions')


# what finished this long ago goes: the finished jobs, and the logs of sessions that ended
KEPT = 30 * 86400.0
TIDIED = 86400.0  # the clean-up runs once a day


def tidy(store: Store) -> None:
    """Once a day. A job that finished more than thirty days ago goes, and so does the log of each session
    that ended then. What a ticket shows stays: its activity, its sessions and their costs. A job that an
    answer or a message still points at stays, and so does any job of a session that is open."""
    at = now()
    last = store.one("SELECT value FROM marks WHERE project = '' AND name = 'tidied'")
    if last and last['value'] > at - TIDIED:
        return
    old = at - KEPT
    with store.change():
        store.run(
            'DELETE FROM jobs WHERE COALESCE(finished, created) < ?'
            " AND state IN ('done', 'failed', 'heard', 'passed')"
            " AND (session IS NULL OR session = '' OR session IN"
            " (SELECT id FROM sessions WHERE state IN ('ended', 'failed')))"
            " AND id NOT IN (SELECT job FROM asks WHERE job != '')"
            " AND id NOT IN (SELECT job FROM messages WHERE job != '')",
            old,
        )
        store.run(
            'DELETE FROM session_log WHERE session IN'
            " (SELECT id FROM sessions WHERE state IN ('ended', 'failed') AND updated < ?)",
            old,
        )
        store.put('marks', ('project', 'name'), project='', name='tidied', value=at)
