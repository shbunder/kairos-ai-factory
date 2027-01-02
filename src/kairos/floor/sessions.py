"""Sessions: start, say, stop and end; what a machine reports of them; what they hear back.

A failed session has one reason (`FAILED_FOR`): `sign_in` (Claude Code signed out), `plan` (the Claude plan
used up), `setting` (a setting refuses the work), `program` (its machine lacks a program it said it has),
`machine` (the notes of the session were lost), `restart`, `crash`, or `other`. The owner's *Try again* is
there for `machine`, `restart` and `crash` (`RETRY_PASSES`); what Kairos tries again by itself is in rules.py.
The wording for each is in WHAT_TO_DO. A session whose machine lacks a program ends with `MISSING`: it did
not fail, and its ticket gets the program as a need (see `src/kairos/needs.py`).
"""

import re
import uuid
from typing import Any

from kairos import SILENT, asks, crew, hearing, needs, projects, spoken, tickets, tickets_claim, tickets_group
from kairos.errors import Refused
from kairos.floor import checks, commands, handin, phases, results
from kairos.floor import found as floor_found
from kairos.floor.ceilings import _check_day, _check_room
from kairos.floor.machines import BEFORE, _kept, _see_branches, could_call, machines, one_machine, seen_again
from kairos.floor.place import _add_session, _check_agent, _place_at, _placed, broke_off, let_on
from kairos.floor.rules import FREE, _count_wake, _plan_holds, why_not
from kairos.floor.runs import _note_run
from kairos.floor.scene import NO_TICKET, Scene, Wish
from kairos.floor.shared import (
    AT_WORK,
    AWAY,
    FAILED_FOR,
    FINDINGS,
    FOLDER,
    LAGS,
    LOG,
    MISSING,
    NAME,
    OVER,
    RESTARTED,
    RETRY_PASSES,
    SEEN,
    _cut_to,
    _fits,
    _job,
    _keep,
    _log,
    _named,
    _short,
    _words,
    is_lead,
    leaving,
    session,
)
from kairos.floor.words import _kept_words, _role_for, _tell, _ticket_prompt
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, OWNER, Who, make_key, revoke, who_has

LEFT_BEHIND = (
    'The session before you on this ticket, a {role}, ended without a result. It may have left work that is'
    ' in no commit, or in commits that are not pushed. Look first, with `git status` and `git log`: keep what'
    ' is good, go on from it, and throw nothing away unread.'
)

WHAT_TO_DO = {  # said under the reason, so they do not say it again
    'sign_in': 'Not tried again. Sign Claude Code in on that machine, then start the ticket again.',
    'plan': 'Not tried again. Start the ticket again when the Claude plan has room.',
    'setting': 'Not tried again. Change the setting named above, then start the ticket again.',
    'program': 'Not tried again. Put the program on that machine, then start the ticket again.',
    'other': 'Kairos starts one more by itself, where it hands out the work. When that one ends without a'
    ' result too, read the log of the session, then start the ticket again if that is right.',
}


def busy(store: Store, name: str) -> list[str]:
    """The names of the sessions this machine runs that are in a turn now: what an install waits for. One that
    waits for a person holds nothing up, so it is not in this list. Nor is one that is not at work and only
    has words no runner took yet: an install keeps those back, so the two would wait for each other."""
    rows = store.all(
        'SELECT id, name, state FROM sessions WHERE machine = ? AND ours = 1'
        " AND state IN ('queued', 'starting', 'working') ORDER BY started",
        name,
    )
    at_work = [row['name'] or 'a session' for row in rows if _in_turn(store, row)]
    return at_work[:SEEN] + commands.running(store, name)


def _in_turn(store: Store, one: Row) -> bool:
    """Whether this session, one of AT_WORK, is in a turn, or its runner has words in hand that begin one. The
    runner says `working` before it gives words to the program, so a session that is not `working` and has
    words waiting is in a turn only while others are in hand."""
    if one['state'] == 'working' or hearing.of_session(store, one['id'], hearing.IN_HAND):
        return True
    return not hearing.waits(store, one['id'])


def hello(store: Store, name: str, told: Row) -> None:
    """A runner starts, and nothing of the one before it runs there any more. What that one took and never
    finished is offered again; who was at work goes on."""
    kept = _kept(told)
    with store.change():
        seen_again(store, name)
        # It knows no word when it starts, so what it says now answers none.
        store.put(
            'machines', ('id',), id=name, seen=now(), report=kept, words_asked=[], words_answered=[]
        )  # fmt: skip
        hearing.restart(store, name)
        for cut_off in store.all(
            'SELECT id, project, state, lead_of FROM sessions WHERE machine = ? AND ours = 1 AND away = 0'
            " AND (state IN ('working', 'held', 'starting', 'queued')"
            " OR id IN (SELECT session FROM asks WHERE kind = 'permission' AND answered IS NULL))",
            name,
        ):
            unheard = asks.unheard(store, cut_off['id'])  # answers its program never took
            # Held, it was about to hear that it may, and the program that asked is gone. Starting, it was
            # given its words, and nothing was heard of it since. Unless it still gets words now.
            if cut_off['state'] in ('held', 'starting', 'queued') and hearing.waits(store, cut_off['id']):
                _restart_words(store, name, cut_off, unheard, restarted=False)  # what it never had goes along
                continue
            _forget_permissions(store, cut_off, 'The machine restarted')
            if leaving(store, cut_off['id']):
                continue  # it only has to hear that it stops
            _restart_words(store, name, cut_off, unheard, restarted=True)
            state = 'held' if cut_off['state'] in ('waiting', 'held') else 'starting'
            store.set('sessions', {'id': cut_off['id']}, state=state, waiting='', updated=now())
        # Work that goes on elsewhere was not cut off: the runner only has to look at it again.
        for one in store.all(
            "SELECT id FROM sessions WHERE machine = ? AND away = 1 AND state NOT IN ('ended', 'failed')",
            name,
        ):
            _job(store, name, 'look', one['id'], {})
    store.tell('', 'machines')


def _restart_words(store: Store, name: str, one: Row, unheard: list[Row], restarted: bool) -> None:
    """What a session hears of a restart of its machine: that it restarted, and the answers to its permission
    questions that its program never took. Those are words now, since the hook that was to take them is gone.
    Each answer is marked as told by this job, so the hub offers it once; the words go on to the next session
    on the ticket as any words do."""
    if not (restarted or unheard):
        return
    for ask in unheard:
        _log(
            store, one['id'], 'trouble',
            f'The machine restarted before the answer to {spoken._quoted(ask["question"])}'
            ' reached its program: the answer is given to it as words, and the request did not run.',
        )  # fmt: skip
    if is_lead(one):
        said = [spoken.by(KAIROS, 'restarted')] if restarted else []
        answers = [_answer_entry(ask) for ask in unheard]
        text: Any = spoken.build([*said, *answers])
        # What the orchestrator is told is built from these, so they are kept whole.
        kept = _kept_words(said, here=True) + _kept_words(answers)
    else:
        answers = [_answer_words(ask) for ask in unheard]
        text = '\n\n'.join([*([RESTARTED] if restarted else []), *answers])
        kept = _kept_words(answers)
    job = _job(store, name, 'say', one['id'], {'text': text}, kept)
    for ask in unheard:
        store.set('asks', {'id': ask['id']}, told=1, job=job)


def _answer_words(ask: Row) -> str:
    """A permission's answer, as words for the session that asked, which must go on without the request."""
    return (
        f'The owner answered {spoken._quoted(ask["question"])} with: {ask["answer"]}\n'
        'That answer did not reach the program that asked: the machine restarted first, so the request did'
        ' not run. Ask again if you still need it.'
    )


def _answer_entry(ask: Row) -> spoken.Entry:
    """The same for the orchestrator, which is told what its owner or member said in its own message."""
    return spoken.by(OWNER, 'answer', ask['answer'], question=ask['question'])


def leave(store: Store, name: str) -> None:
    """One of its keys ended. Only when no key of the machine is left: then its sessions lose theirs, and
    their tickets are free for another machine, and its open commands could not run. While another key is
    left, the machine and its work go on. A session opened by hand on the machine ends too: no machine of the
    factory is left to hold it."""
    if not _left(store, name):
        return
    with store.change():
        for one in store.all('SELECT id FROM sessions WHERE machine = ? AND ours = 1', name):
            revoke(store, session=one['id'])
        here = store.all(
            "SELECT id, ours FROM sessions WHERE machine = ? AND state NOT IN ('ended', 'failed')", name
        )
        for one in here:
            if one['ours']:
                _over(store, one['id'], 'ended', 'This machine no longer works for the factory.')
            else:
                end(store, one['id'], 'ended', 'This machine no longer works for the factory.')
        commands.left(store, name)
    store.tell('', 'machines')


def report(store: Store, name: str, told: Row) -> None:
    """What a machine sees: its own sessions, others on it, branches, and how full the Claude plan is."""
    before = next((m for m in machines(store) if m['id'] == name), None)
    was_on = bool(before and before['on'])
    kept = _kept(told)
    if 'sessions' in told and (type(told['sessions']) is not list or len(told['sessions']) > SEEN):
        raise Refused(f'What this machine says of its sessions is a list of at most {SEEN}, and it is not.')
    with store.change():
        answers = before['words_asked'] if before else []  # it looked for these before it told this
        seen_again(store, name)
        store.put('machines', ('id',), id=name, seen=now(), report=kept, words_answered=answers)
        if 'sessions' in told:
            looked = told.get('looked')
            looked = min(looked, now()) if type(looked) in (int, float) else now() - BEFORE
            _see_sessions(store, name, told['sessions'], looked)
        for project, found in (told.get('branches') or {}).items():
            _see_branches(store, name, project, found)
    if not was_on:
        store.tell('', 'machines')


def _see_one(store: Store, name: str, one: Row, known: dict[str, Row], looked: float) -> str | None:
    """One session of a machine's list. A session without an id or a state that is a word of NAME is left out.
    Answers the project it is on when it was put, or changed; None when nothing was."""
    id, state = _named(one.get('id'), NAME), _named(one.get('state'), NAME)
    if not id or not state:
        return None
    old = known.get(id) or store.one('SELECT * FROM sessions WHERE id = ?', id)
    if old and (old['ours'] or old['machine'] not in (name, '')):  # '': only it told about itself
        return None  # it tells its own news, or it is somebody else's
    # It belongs where its ticket is; without one, where its folder is.
    has = store.one('SELECT key, project FROM tickets WHERE session = ?', id)
    project = {'id': has['project']} if has else projects.by_repo(store, _named(one.get('repo'), FOLDER))
    if old is None and project is None:  # a trial in a scratch folder: no project, no ticket, no row
        return None
    new = {
        'name': _named(one.get('name'), NAME), 'state': state, 'waiting': _words(one.get('waiting')),
        'folder': _named(one.get('folder'), FOLDER), 'branch': _named(one.get('branch'), NAME),
        'project': project['id'] if project else (old or {}).get('project'),
    }  # fmt: skip
    if old and looked < old['told_at'] + LAGS:
        new |= {'state': old['state'], 'waiting': old['waiting']}
    if old is None or old['machine'] != name or any(old[k] != v for k, v in new.items()):
        started = one.get('started')
        started = started if type(started) in (int, float) and started else now()
        if old is None:  # it may have taken a ticket before this machine told about it
            new |= {'ticket': has['key']} if has else {}
        store.put('sessions', ('id',), id=id, machine=name, started=started, updated=now(), **new)
        return new['project'] or ''
    return None


def _see_sessions(store: Store, name: str, seen: list[Row], looked: float) -> None:
    """Sessions somebody opened by hand. The ones Kairos started report for themselves. `looked`: when the
    machine saw this. What such a session told itself after that (see byhand.py) is newer."""
    known = {r['id']: r for r in store.all('SELECT * FROM sessions WHERE machine = ?', name)}
    touched = {project for one in seen if (project := _see_one(store, name, one, known, looked)) is not None}
    here = {_named(one.get('id'), NAME) for one in seen}
    for old in known.values():
        gone = old['state'] not in OVER and old['id'] not in here and looked >= old['told_at'] + LAGS
        if not old['ours'] and gone:
            end(store, old['id'], 'ended')
    for project in touched:
        store.tell(project, 'sessions')


# The kind of the line a runner tells when it ended a program that stayed silent after its input was closed.
SILENCED = 'silenced'
SAID_LINE = 300  # signs of the last line of what a session said, in a list: its own page has the rest
WAITING_SHOWN = 600  # signs of why a session waits or failed, in a list
LISTED_ENDED = 20  # the last sessions that ended, a list shows as many as this ...
LISTED_SINCE = 3 * 86400.0  # ... and that ended this long ago, when the page's overview asks for them


def _cut_short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + '…'


def _listed(one: Row) -> Row:
    """What a list shows of a session: the last line of what it said, and the start of why it waits or failed.
    The page of the session, and the log, have all of it."""
    last = [line.strip() for line in one['said'].splitlines() if line.strip()]
    return {
        **one,
        'said': _cut_short(last[-1] if last else '', SAID_LINE),
        'waiting': _cut_short(one['waiting'], WAITING_SHOWN),
    }


def stuck(store: Store, one: Row, every: list[Row]) -> Row | None:
    """Why a session Kairos runs, at work, seems to hang, from what its runner last reported; None when it
    does not. `gone`: its machine went off with it on it (`since`: when the machine was last seen); not while
    the hub itself is back so shortly that the machine may not have called in yet. `silent`:
    it said no line for SILENT seconds (`since`: its last line, its start, or when it came back to work after
    a wait, a restart, work outside its machine, or a time its machine was off, whichever is latest). `last`:
    the step its last line shows, begun at `last_at`. It may still run, as a long check does; no runner tells
    when a step is over. One that waits for a person, or whose work goes on outside its machine, is never
    named. Being named changes nothing by itself."""
    if not one['ours'] or one['state'] != 'working' or one['away']:
        return None
    machine = next((m for m in every if m['id'] == one['machine']), None)
    if machine is None or not machine['on']:
        if not could_call(store):
            return None
        return {
            'how': 'gone',
            'since': machine['seen'] if machine else one['updated'],
            'last': '',
            'last_at': 0,
        }
    last = store.one(
        'SELECT kind, text, at, step FROM session_log WHERE session = ? ORDER BY id DESC LIMIT 1', one['id']
    )
    since = max(one['started'], one['at_work'], last['at'] if last else 0.0)
    if now() - since < SILENT:
        return None
    # what a step gave back is no step that may still run
    running = last and last['kind'] == 'tool' and last['step'] not in OUTCOMES
    step = last if running else {'text': '', 'at': 0}
    return {
        'how': 'silent', 'since': since, 'last': _cut_short(step['text'], SAID_LINE), 'last_at': step['at'],
    }  # fmt: skip


def _last_ended(store: Store, who: Who, base: str, project: str, since: float, ended: int) -> list[Row]:
    """The last `ended` sessions that finished after `since` on the projects `who` sees, read in the database:
    only those rows come into memory, not every session's words."""
    names = store.all("SELECT DISTINCT project FROM sessions WHERE state IN ('ended', 'failed')")
    visible = [
        r['project'] for r in names if (not project or r['project'] == project) and who.sees(r['project'])
    ]
    if not visible:
        return []
    marks = ', '.join('?' * len(visible))
    return store.all(
        base + f" WHERE s.state IN ('ended', 'failed') AND s.updated > ? AND s.project IN ({marks})"
        ' ORDER BY s.updated DESC LIMIT ?',
        since,
        *visible,
        ended,
    )


def sessions(store: Store, who: Who, project: str = '', ended: int = 0, since: float = 0.0) -> list[Row]:
    """What is open on the project (or on every one `who` sees), and the last `ended` that finished after
    `since`. Each is listed short (see `_listed`)."""
    if project:
        who.may_use(project)
    base = (
        'SELECT s.*, t.title AS about FROM sessions s'
        ' LEFT JOIN tickets t ON t.project = s.project AND t.key = s.ticket'
    )
    rows = store.all(base + " WHERE s.state NOT IN ('ended', 'failed') ORDER BY s.updated DESC")
    done = _last_ended(store, who, base, project, since, ended) if ended else []
    every = machines(store)
    found = [r for r in rows if (not project or r['project'] == project) and who.sees(r['project'])]
    shown = [
        _placed(store, crew.shown(store, crew.as_seen(who, r)), every)
        for r in sorted([*found, *done], key=lambda r: -r['updated'])
    ]
    if who.reads_only:  # a challenger sees its own session, and no words of any session, its own included
        return [{**_listed(one), 'said': ''} for one in shown if one['id'] == who.session]
    return [{**_offer(_listed(one)), 'stuck': stuck(store, one, every)} for one in shown]


def log(store: Store, who: Who, id: str) -> list[Row]:
    project = session(store, id)['project']
    if project or who.bound:
        who.may_use(project)
    return store.all(
        'SELECT * FROM (SELECT * FROM session_log WHERE session = ? ORDER BY id DESC LIMIT 400) ORDER BY id',
        id,
    )


def one_session(store: Store, who: Who, id: str) -> Row:
    said = log(store, who, id)  # first: it says no to whoever may not see this session
    every = machines(store)
    one = _placed(store, crew.shown(store, crew.as_seen(who, session(store, id))), every)
    ticket = one['ticket'] and store.one(
        'SELECT title FROM tickets WHERE project = ? AND key = ?', one['project'], one['ticket']
    )
    about = ticket['title'] if ticket else ''  # the title of its ticket, as in the list (`sessions`)
    return {**_offer(one), 'about': about, 'log': said, 'stuck': stuck(store, one, every)}


def _check_may_start(who: Who) -> None:
    """A session works on somebody's machine, on their Claude plan. Kairos does not know yet which machines
    are there for the members too, so it refuses. The owner starts it, or the orchestrator does."""
    if who.bound:
        raise Refused(
            'Kairos cannot tell yet which machines a member may use. Ask the owner to start this session.',
            403,
        )


def _whose(store: Store, who: Who) -> str:
    """The person this is done for: the id of somebody invited, or empty for the owner. For a session Kairos
    started that is whoever started it, and not the owner of its machine."""
    people = session(store, who.session)['people'] if who.session else who.people
    return people[0] if people else ''


def _check_not_lead(store: Store, who: Who, one: Row) -> None:
    """The orchestrator works for the owner, so nobody the owner invited tells it what to do or stops it,
    and no session of theirs."""
    if is_lead(one) and (who.bound or _whose(store, who)):
        raise Refused('Only the owner talks to the orchestrator, and stops it.', 403)


def _may_hand_out(store: Store, who: Who, project: str) -> None:
    who.may_change(project)
    if who.session is not None and session(store, who.session)['role'] != crew.ORCHESTRATOR:
        raise Refused('Only the owner and the orchestrator hand out work.', 403)


def start(
    store: Store, who: Who, project: str, key: str, role: str = '', machine: str = '', words: str = ''
) -> Row:
    """Gives a ticket to a new session."""
    _may_hand_out(store, who, project)
    _check_may_start(who)
    return _start(store, who, project, key, role, machine, words)


def _start(store: Store, who: Who, project: str, key: str, role: str, machine: str, words: str) -> Row:
    """`who`: Kairos, when it hands the ticket out itself. Then the one reason left is that it is free."""
    id = str(uuid.uuid4())
    with store.change():
        here = Scene(store, project)
        ticket = tickets.get(store, project, key)
        before = broke_off(store, project, key)  # asked before this session is one of the ticket's
        wish = Wish(ticket, who, role or _role_for(here.settings, ticket), machine)
        if (why := why_not(here, wish)) and not (who.kind == KAIROS.kind and why.rule == FREE):
            raise Refused(why.told(who), 409)
        settings, role = here.settings, wish.role
        place, agent, _, choice = _place_at(here, wish)
        branch = ticket['branch'] or f'story/{key}'
        _add_session(store, who, id, project, place, role, f'{role} {key}', branch, agent=agent)
        tickets_claim.claim(store, OWNER, project, key, id, asked=who)
        taken_up = {'stopped': 0} if role in tickets.builder_roles(settings) else {}
        for each in tickets_group.keys_of(store, project, key):
            store.set('tickets', {'project': project, 'key': each}, branch=branch, **taken_up)
        ticket = tickets.get(store, project, key)
        told = checks.told(store, here.project, ticket, role)
        left = LEFT_BEHIND.format(role=before['role']) if before else ''
        prompt = _ticket_prompt(store, ticket, settings, words, role, told, left)
        said = [words] if words.strip() else []
        _tell(store, session(store, id), 'start', prompt, said, branch=branch, folder=key)
        called = one_machine(store, place)['name']
        tickets.note(
            store, project, key, 'start', f'A {role} starts. {choice}', who, role=role, machine=called
        )
    store.tell(project, 'sessions')
    return session(store, id)


def _said_after(store: Store, job: Row) -> bool:
    """Whether its session was sent words after this job. Then an old stop says nothing of it any more."""
    return bool(
        store.one(
            "SELECT 1 FROM jobs WHERE session = ? AND kind IN ('start', 'say')"
            ' AND rowid > (SELECT rowid FROM jobs WHERE id = ?)',
            job['session'],
            job['id'],
        )
    )


def _has_now(store: Store, one: Row) -> Row | None:
    """The session Kairos runs that has the ticket of this one now, if it can hear something."""
    has = store.one(
        'SELECT s.* FROM sessions s JOIN tickets t ON t.session = s.id'
        " WHERE t.project = ? AND t.key = ? AND s.ours = 1 AND s.state NOT IN ('ended', 'failed')",
        one['project'],
        one['ticket'],
    )
    return has if has and not leaving(store, has['id']) else None


def _say(store: Store, who: Who, one: Row, text: str, by: str, said: list[Any], told: str = '') -> str:
    """`text`: as people read it. `by`: you, the orchestrator or Kairos. `said`: what the orchestrator is
    told; for any other session what the next one is told when this one does not take it. `told`: what any
    other session gets, when that is more than `text`. Answers the job."""
    id = one['id']
    with store.change():
        one = session(store, id)  # its turn may have ended just now
        if one['away'] and _left(store, one['machine']):
            raise Refused('Its machine no longer works for the factory, so nothing reaches it.', 409)
        if one['state'] in OVER:
            if one['schedule'] is not None:
                raise Refused(
                    'A session on a schedule that is over stays so. The next one comes at its time.', 409
                )
            _check_may_start(who)
            _check_day(store, one['project'])
            _check_room(store, who, one)
            _check_agent(store, one['project'], one['role'])
        elif leaving(store, id):
            raise Refused('This session is being stopped, so it hears nothing more.', 409)
        if one['state'] not in AT_WORK and (why := _plan_holds(
            Scene(store, one['project']), Wish(NO_TICKET, who, one['role'])
        )):  # fmt: skip
            raise Refused(why.text, 409)  # words that would start a turn wait for the plan, as a start does
        if one['state'] in OVER and one['ticket']:
            tickets_claim.claim(store, OWNER, one['project'], one['ticket'], id, asked=who)
        job = _tell(store, one, 'say', told or text, said)
        _count_wake(store, who, one)
        if one['state'] != 'held':  # else it keeps its turn in the line
            state = 'starting' if one['state'] in AT_WORK else 'held'
            if one['state'] == 'working':  # `starting` is only for one that is in no turn yet: see `busy`
                state = 'working'
            if not _asks_permission(store, id):  # else it hears this once that is answered
                store.set('sessions', {'id': id}, state=state, waiting='', updated=now())
        let_on(store, one['machine'])
        _log(store, id, by, text, who.name)
    store.tell(one['project'], 'sessions')
    return job


def stop(store: Store, who: Who, id: str) -> None:
    one = session(store, id)
    if one['project'] is None or not one['ours']:
        raise Refused('Kairos did not start that session, so it does not stop it.', 409)
    _may_hand_out(store, who, one['project'])
    if not who.owner:  # who may stop what others have at work
        _check_not_lead(store, who, one)
    if gone := one['away'] and _left(store, one['machine']):  # before it is news that somebody stopped it
        who.only_owner('say that it is over: its machine no longer works for the factory')
    with store.change():
        if one['ticket'] and one['state'] not in OVER:
            tickets.note(
                store,
                one['project'],
                one['ticket'],
                'stop',
                f'Stops the {one["role"]}',
                who,
                role=one['role'],
            )
    if one['schedule'] is not None and who.kind != KAIROS.kind:
        store.set('sessions', {'id': id}, most={**one['most'], 'stopped': who.name})
    with store.change():  # while no machine has its start, there is nothing to stop
        if session(store, id)['state'] == 'queued' and hearing.waits(store, id, 'start'):
            end(store, id, 'ended')
            return
    if gone:
        end(store, id, 'ended')
        return
    # `owner`: when nobody can see whether work elsewhere is over, the owner's word counts, and no other.
    # It counts only once the owner was told that it cannot be seen.
    payload = {'owner': who.owner and one['state'] == 'waiting', 'away': bool(one['away'])}
    _job(store, one['machine'], 'stop', id, payload)


def _may_retry(row: Row) -> bool:
    """A failed session of a ticket that Kairos started, and whose reason passes."""
    return bool(
        row['state'] == 'failed'
        and row['failed_for'] in RETRY_PASSES
        and row['ticket']
        and row['ours']
        and row['lead_of'] is None
        and row['schedule'] is None
    )


def retry(store: Store, who: Who, id: str) -> Row:
    """Starts again a session that failed for a reason that passes: on the same ticket, with the same role,
    by `start`, so every limit and rule of a start holds. The ticket is taken by that start, so a second press
    finds it taken. Nothing starts a failed session by itself; a reason that does not pass is said, not
    tried."""
    who.only_owner('try a session again')  # first: a guest or a member is refused as for any other write
    one = session(store, id)
    if one['state'] != 'failed':
        raise Refused('It did not fail, so there is nothing to try again.', 409)
    if not _may_retry(one):
        if one['failed_for'] not in RETRY_PASSES and one['ours'] and one['ticket']:
            raise Refused(WHAT_TO_DO.get(one['failed_for'], WHAT_TO_DO['other']), 409)
        raise Refused('Only a session that failed on a ticket Kairos started is tried again.', 409)
    return start(store, who, one['project'], one['ticket'], role=one['role'])


def lacks(store: Store, who: Who, program: str, why: str = '') -> None:
    """A session says that its machine has no program its ticket needs, such as `docker`. The ticket gets the
    program as a need, and the session ends, not as a failure: nothing is tried again on this machine. The
    ticket is free, so Kairos starts it again on a machine that has every need, with the work so far on its
    branch. The same need on several open tickets of one area is told to the orchestrator, once."""
    one = session(store, who.session) if who.session else None
    if one is None or not one['ours'] or not one['ticket'] or one['schedule'] is not None or who.reads_only:
        raise Refused('Only a session that works on a ticket says that its machine lacks a program.', 403)
    id, project, key = one['id'], one['project'], one['ticket']
    if one['state'] in OVER:
        raise Refused('That session is over.', 409)
    if leaving(store, id):
        raise Refused('This session is being stopped, so it says nothing more.', 409)
    if one['away']:
        raise Refused(
            'Its work goes on outside its machine, so that machine is not the one that lacks it.', 409
        )
    needs.check([program])
    settings = projects.get(store, project)['settings']
    ticket = tickets.get(store, project, key)
    # A group is built on one machine: the whole of it needs the program now, each beside its own (KAI-319).
    now_needs = {
        one['key']: [w for w in dict.fromkeys([*needs.said_of(settings, one), program]) if w != needs.ANY]
        for one in tickets_group.members(store, project, key) or [ticket]
    }
    for words in now_needs.values():
        needs.check(words)
    machine = one_machine(store, one['machine'])
    if program in needs.of(settings, ticket):  # the machine was given the ticket for it: its report was wrong
        text = f'The {one["role"]} on {machine["name"]} has no {program}, which the ticket already needs.'
        text += ' Failed.'
        end(store, id, 'failed', text, reason='program')
        return
    text = (
        f'The {one["role"]} on {machine["name"]} has no {program}. The ticket needs it now, and goes on a'
        ' machine that has it.'
    )
    has = [word for word in machine['report'].get('has') or [] if word != program]
    with store.change():
        for each, words in now_needs.items():
            store.set('tickets', {'project': project, 'key': each}, needs=words)
        store.set(
            'machines', {'id': machine['id']}, report={**machine['report'], 'has': has},
            words_answered=[*machine['words_answered'], program],
        )  # fmt: skip
        tickets.note(store, project, key, 'missing', text, _itself(one), why)
        _tell_area(
            store,
            project,
            key,
            ticket['area'] or '',
            program,
            settings,
            closed=tickets.closed_keys(store, project),
        )
    end(store, id, 'ended', text, reason=MISSING)


def _tell_area(
    store: Store, project: str, key: str, area: str, program: str, settings: Row, closed: set[str]
) -> None:
    """Once per area and program: when two or more open tickets of an area need the same program, and the area
    does not, the orchestrator is told, so that it can set the need on the area."""
    if not area or program in (settings.get('areas') or {}).get(area, []):
        return
    every = store.all(
        'SELECT key, needs, group_of FROM tickets WHERE project = ? AND area = ?', project, area
    )
    need = [row for row in every if row['key'] not in closed and program in (row['needs'] or [])]
    same = [row['key'] for row in need]
    mark = f'area {area} needs {program}'
    found = {row['group_of'] or row['key'] for row in need}  # a group ran into it once, for all its tickets
    if len(found) < 2 or store.one('SELECT 1 FROM marks WHERE project = ? AND name = ?', project, mark):
        return
    store.put('marks', ('project', 'name'), project=project, name=mark, value=now())
    text = f'{len(same)} tickets of the area {area} need {program}, and the area does not: {", ".join(same)}.'
    tickets.note(store, project, key, 'area_needs', text, KAIROS)


def _offer(row: Row) -> Row:
    """For a failed session: whether Try again is offered, and else what to do. What the page shows is only
    this; the hub refuses a retry that is not offered."""
    if row['state'] != 'failed':
        return {**row, 'retry': False, 'todo': ''}
    if _may_retry(row):
        return {**row, 'retry': True, 'todo': ''}
    return {**row, 'retry': False, 'todo': WHAT_TO_DO.get(row['failed_for'], WHAT_TO_DO['other'])}


def _left(store: Store, machine: str) -> bool:
    return not store.one("SELECT 1 FROM keys WHERE kind = 'machine' AND name = ? AND revoked = 0", machine)


def _over(store: Store, id: str, state: str, why: str, reason: str = '') -> None:
    """What a machine or the hub takes for the end. While its work may go on elsewhere it is not: it keeps
    its ticket, and the owner is told that Kairos does not know."""
    one = session(store, id)
    if not one['away']:
        end(store, id, state, why, reason)
        return
    words = ' '.join(
        part for part in (_short(why), AWAY.format(where=one['address'] or 'the place it works')) if part
    )
    with store.change():
        store.set('sessions', {'id': id}, state='waiting', waiting=words, updated=now())
        _log(store, id, 'trouble', words)
    store.tell(one['project'] or '', 'sessions')


def _left_its_ticket(store: Store, one: Row) -> bool:
    """Whether a session that stops by itself leaves its ticket to the role it has itself: then nobody is
    next. Not when somebody stopped it: they know. A fault in the project keeps no session from ending."""
    try:
        ticket = tickets.get(store, one['project'], one['ticket'])
        settings = projects.get(store, one['project'])['settings']
        closed = {s['id'] for s in settings['states'] if s['column'] == 'closed'}
        newest = store.one(
            'SELECT kind FROM activity WHERE project = ? AND ticket = ? ORDER BY id DESC LIMIT 1',
            one['project'], one['ticket'],
        )  # fmt: skip
        stopped = newest is not None and newest['kind'] == 'stop'
        return not stopped and ticket['state'] not in closed and one['role'] == _role_for(settings, ticket)
    except Exception as problem:
        print(
            f'kairos: {one["project"]}: cannot tell where {one["ticket"]} was left: {problem!r}', flush=True
        )
        return False


def _refused(store: Store, one: Row, why: str) -> None:
    """A start refused for a setting: one line on the page, for the project. The same refusal again while its
    line stands is not written again, so a machine that keeps trying does not fill the page. A start that goes
    through writes `cleared` (see `cleared`)."""
    last = _last_refusal(store, one['project'])
    text = f'The start was refused for a setting. {why} {WHAT_TO_DO["setting"]}'
    if last is not None and last['kind'] == 'refused' and last['text'] == text:
        return
    tickets.note(store, one['project'], one['ticket'], 'refused', text, _itself(one), why)


def cleared(store: Store, one: Row) -> None:
    """A start went through: a refusal for a setting that stands on the page is cleared, said once."""
    last = _last_refusal(store, one['project'])
    if last is not None and last['kind'] == 'refused':
        tickets.note(
            store,
            one['project'],
            one['ticket'],
            'cleared',
            'Cleared: a start went through, so the setting refusal above no longer holds.',
            _itself(one),
        )


def _last_refusal(store: Store, project: str) -> Row | None:
    """The newest line about a refusal for a setting, or the one that cleared it. None when there is none."""
    return store.one(
        "SELECT kind, text FROM activity WHERE project = ? AND kind IN ('refused', 'cleared')"
        ' ORDER BY id DESC LIMIT 1',
        project,
    )


def _itself(one: Row) -> Who:
    return Who('agent', one['name'], one['project'], one['id'])


def end(store: Store, id: str, state: str, why: str = '', reason: str = '') -> None:
    """The session is over: its ticket is free, its key is dead, and nobody waits for its questions. A failed
    one says why, as one of FAILED_FOR; a reason it does not know is `other`."""
    one = session(store, id)
    why = _short(why)  # also for the history of its ticket, where the same words go
    failed_for = (reason if reason in FAILED_FOR else 'other') if state == 'failed' else ''
    if state == 'ended' and reason == MISSING:  # its machine lacks a need: not a failure, and `lacks` says it
        failed_for = MISSING
    # Failed while its program was not yet seen to work, and before it said anything: its start was refused.
    refused = int(state == 'failed' and one['state'] in ('queued', 'starting') and not one['said'])
    phase = (
        ''  # the state its ticket is in now: a session that could not run is tried again in the same phase
    )
    if one['project'] and one['ticket']:
        ticket = store.one(
            'SELECT state FROM tickets WHERE project = ? AND key = ?', one['project'], one['ticket']
        )
        phase = ticket['state'] if ticket else ''
    with store.change():
        store.set(
            'sessions', {'id': id}, state=state, waiting=why, away=0, updated=now(),
            failed_for=failed_for, refused=refused, phase=phase,
        )  # fmt: skip
        revoke(store, session=id)
        hearing.over(store, id)
        _forget_permissions(store, one, 'The session ended')
        if one['role'] == crew.CHALLENGER and one['state'] not in OVER:  # once: its end is told once
            _keep_finding(store, one, state, why)
        if one['schedule'] is not None and one['state'] not in OVER:
            _note_run(store, one, state, why)
        if state == 'failed' and failed_for == 'setting' and one['project']:
            _refused(store, one, why)
        if one['project'] and one['ticket']:
            results.settle(store, one, state, why, refused=bool(refused))  # a result, unless handed in
            results.at_end(store, id)  # on the commit its folder had at its end, as its machine told it
            # An agent's step of the ticket's phase is judged now (KAI-316). One that passed it handed it on.
            passed = phases.step_ended(store, one)
            tickets_claim.release(store, one['project'], one['ticket'], id)
            itself = Who('agent', one['name'], one['project'], id)
            if state == 'failed':
                if failed_for != 'setting':  # a refusal for a setting is said once, by `_refused`
                    tickets.note(
                        store,
                        one['project'],
                        one['ticket'],
                        'trouble',
                        f'The session failed: {why}',
                        itself,
                        why,
                    )
            elif one['ours'] and one['state'] not in OVER and reason != MISSING:
                last = f': {one["said"][:600]}' if one['said'] else ''
                left = not passed and _left_its_ticket(store, one)
                tickets.note(
                    store,
                    one['project'],
                    one['ticket'],
                    'left' if left else 'end',
                    f'The {one["role"]} stopped{" and did not hand the ticket on" if left else ""}{last}',
                    itself,
                    one['said'][:600],
                    role=one['role'],
                )
    store.tell(one['project'] or '', 'sessions')
    store.tell(one['project'] or '', 'asks')


def handed(store: Store, ask: Row) -> None:
    """The hub gave a permission's answer to the program that asked: so it is no longer for words."""
    if ask['kind'] == 'permission':
        store.set('asks', {'id': ask['id']}, told=1)


def _forget_permissions(store: Store, one: Row, why: str, only: list[str] | None = None) -> None:
    """Whoever asked is no longer there to hear the answer, or does not need it. `only`: these questions, and
    no other that stands open."""
    for ask in store.all(
        "SELECT id FROM asks WHERE session = ? AND kind = 'permission' AND answered IS NULL", one['id']
    ):
        if only is None or ask['id'] in only:
            store.set('asks', {'id': ask['id']}, answer=why, answered=now())
    store.tell(one['project'] or '', 'asks')


def _asks_permission(store: Store, id: str) -> str:
    """The question it cannot go on without. As long as one is open, it waits."""
    ask = store.one(
        "SELECT question FROM asks WHERE session = ? AND kind = 'permission' AND answered IS NULL"
        ' ORDER BY at',
        id,
    )
    return ask['question'] if ask else ''


def _may_go_on(store: Store, one: Row, state: str, waiting: str) -> tuple[str, str]:
    """One that says it is at work is not while a question is open, and one that is held gets on only with a
    place."""
    if state not in AT_WORK:
        return state, waiting
    if question := _asks_permission(store, one['id']):
        return ('waiting' if one['state'] != 'held' else ''), question
    return ('' if one['state'] == 'held' else state), ''


def _after_turn(store: Store, one: Row, given: list[str]) -> tuple[str, str]:
    """A session finished its turn. It waits for the owner, for a next message, or its work is over.
    `given`: the messages it had when it finished."""
    on_their_way = hearing.of_session(store, one['id'], (*hearing.OFFERED, *hearing.IN_HAND), ['say'])
    if any(job['id'] not in given for job in on_their_way):
        # In no turn until its runner gives them to the program. It may also leave the ones it has in hand,
        # and an install then keeps them back: see `busy`.
        return 'starting', ''
    asked = store.one('SELECT question FROM asks WHERE session = ? AND answered IS NULL', one['id'])
    if asked:
        return 'waiting', asked['question']
    return ('idle', '') if is_lead(one) else ('ended', '')


def _turn_over(store: Store, one: Row, news: Row) -> tuple[str, str, bool]:
    """Its turn is over, but its program may still finish something it left running. So the session is over
    only when the program is: the runner closes it and says `idle` then. The last value: whether it closes.
    A session that has no result is asked for it here, while its program is there to hear it: at `idle` it may
    be gone. One that closes is asked no more, also when its program still ends another turn."""
    state, waiting = _after_turn(store, one, news.get('given') or [])
    if state != 'ended':
        return state, waiting, False
    if handin.ask_once(store, one, well=news.get('well') is not False):
        return 'starting', '', False
    store.set('sessions', {'id': one['id']}, asked_result=1)
    return 'working', waiting, True


def heard(store: Store, name: str, id: str, news: Row) -> str:
    """What a session Kairos runs just did, told by its runner. Answers the state it is in now. Of one that is
    over only its signs, address, lines, cost and folder are kept: what late news may not change is in
    `_hear_state`."""
    one = session(store, id)
    if one['machine'] != name:
        raise Refused('That session is on another machine.', 403)
    closing = False
    with store.change():
        one = session(store, id)  # an answer may have come in just now
        was = one['state']
        _hear_signs(store, id, news)
        _hear_address(store, id, news)
        _hear_lines(store, one, news)
        state, waiting = '', ''
        if was not in OVER:  # late news wakes nobody
            state, waiting, closing = _hear_state(store, one, news)
        cost = one['cost'] + _hear_costs(store, one, news)
        at = one['updated'] if one['state'] == 'held' else now()  # it keeps its turn in the line
        folder = _named(news.get('folder'), FOLDER) or one['folder']
        store.set('sessions', {'id': id}, cost=cost, folder=folder, updated=at)
        if state in OVER:
            _over(store, id, state, waiting, news.get('reason', ''))
    store.tell(one['project'] or '', 'sessions')
    return 'closing' if closing else session(store, id)['state']


def _hear_state(store: Store, one: Row, news: Row) -> tuple[str, str, bool]:
    """What the news makes of a session that is not over; `heard` asks that, once, for all that is here.
    Answers the state, what the session waits for, and whether it closes."""
    id, was, closing = one['id'], one['state'], False
    if 'result' in news:
        # What the last turn holds, of a session with no tools: written when the session ends.
        (results if one['schedule'] is None else floor_found).hold(store, id, news['result'])
    if 'commit' in news:
        results.told_commit(store, id, news['commit'])  # what its result counts for, once it ends
    if news.get('state') in ('turn', 'idle', 'ended'):
        phases.told_past(store, one, news.get('past'))  # whether its branch is only behind it
    if news.get('settled'):
        # Questions that need no answer any more. Before its state: one whose turn is over may have waited
        # only for these.
        _forget_permissions(store, one, asks.ELSEWHERE, news['settled'])
    state, waiting = _hear_away(store, one, news), _words(news.get('waiting'))
    if state == 'turn':
        state, waiting, closing = _turn_over(store, one, news)
    elif state == 'idle':
        state, waiting = _after_turn(store, one, news.get('given') or [])
    if news.get('settled') and state not in OVER:
        one['state'] = state  # also when it was held: it is at work already, place or not
    state, waiting = _may_go_on(store, one, state, waiting)
    if state and state not in OVER:
        back = {'at_work': now()} if state == 'working' and was != 'working' else {}
        store.set('sessions', {'id': id}, state=state, waiting=waiting, **back)
    return state, waiting, closing


def _hear_costs(store: Store, one: Row, news: Row) -> float:
    """What the turns in this news add to the session's cost, each turn once: a runner tells a turn again
    until the hub answers, and a report may come twice, so each part is counted by its mark, in the same
    transaction as the cost. A part without a mark, and a runner from before the marks, which sends one
    `cost`, are counted as they always were."""
    added = float(news.get('cost') or 0)
    for part in news.get('costs') or []:
        mark = str(part.get('mark') or '')[:100]
        if mark and store.one('SELECT 1 FROM session_costs WHERE session = ? AND mark = ?', one['id'], mark):
            continue
        if mark:
            store.run('INSERT INTO session_costs (session, mark) VALUES (?, ?)', one['id'], mark)
        added += float(part.get('amount') or 0)
    return added


def _hear_lines(store: Store, one: Row, news: Row) -> None:
    """Each line of the conversation once. A runner that comes back, or that did not hear that the hub got
    them, tells some again."""

    def known(mark: str) -> bool:
        return bool(store.one('SELECT 1 FROM session_log WHERE session = ? AND mark = ?', one['id'], mark))

    told = [
        {**line, 'mark': str(line.get('mark') or '')[:100], 'step': _step(line.get('step'))}
        for line in news.get('lines') or []
        if type(line) is dict and _fits(line.get('kind'), NAME) and type(line.get('text')) is str
    ]  # a line that is no text, or no kind, is left out
    old = {line['mark'] for line in told if line['mark'] and known(line['mark'])}
    for line in told:
        if line['mark'] not in old:
            _hear_line(store, one, line['kind'], line['text'], line['mark'], line['step'])


OUTCOMES = (
    'failed',
    'passed',
)  # the kinds of step that say what a step gave back (runner/agents/claude_code.py)


def _step(told: Any) -> str:
    """The kind of step a runner names for a line, as a word the page may know; any other word is kept, and
    the page counts it with the other steps."""
    return told if _fits(told, NAME) else ''


def _hear_line(store: Store, one: Row, kind: str, text: str, mark: str = '', step: str = '') -> None:
    _log(store, one['id'], kind, text, mark=mark, step=step)  # cut to LOG there, and it says so
    # Its runner ended its program, silent after its input was closed: its ticket says so.
    if kind == SILENCED and one['project'] and one['ticket']:
        tickets.note(store, one['project'], one['ticket'], SILENCED, _cut_to(text, LOG), _itself(one))
    if kind == 'said':
        if one['role'] == crew.CHALLENGER:  # its findings are all its words, not only the last line
            so_far = store.one('SELECT said FROM sessions WHERE id = ?', one['id'])['said']
            said = _cut_to(f'{so_far}\n\n{text}' if so_far else text, FINDINGS)
        else:
            said = _cut_to(text, LOG)
        store.set('sessions', {'id': one['id']}, said=said)
        if is_lead(one):
            _keep(store, one['project'], crew.ORCHESTRATOR, said)


def _hear_signs(store: Store, id: str, news: Row) -> None:
    """Which words the agent surely read. `took`: the jobs, as its runner saw it."""
    if took := news.get('took'):
        open = hearing.of_session(store, id, hearing.WORDS['sign'])
        hearing.happens(store, 'sign', [job for job in open if job['id'] in took])
    if lost := news.get('lost'):  # given to a program that is gone, and it gave no sign of them
        open = hearing.of_session(store, id, (*hearing.IN_HAND, hearing.GIVEN))
        hearing.happens(store, 'over', [job for job in open if job['id'] in lost])


def _hear_away(store: Store, one: Row, news: Row) -> str:
    """Whether its work goes on outside its machine. While it does, no turn of it is over. Answers the state
    the news tells of."""
    away = bool(news.get('away', one['away']))
    back = {'at_work': now()} if one['away'] and not away else {}  # the time outside is no silence
    store.set('sessions', {'id': one['id']}, away=away, **back)
    state = _named(news.get('state'), NAME)
    return 'working' if away and state in ('turn', 'idle') else state


def _hear_address(store: Store, id: str, news: Row) -> None:
    """Where the agent's own app shows this session. The owner clicks on it, so only a web address."""
    address = str(news.get('address') or '')[:500]
    if re.fullmatch(r'https://[^\s"<>\\]+', address):
        store.set('sessions', {'id': id}, address=address, seen_as=str(news.get('seen_as') or '')[:200])


def new_key(store: Store, name: str, id: str) -> str:
    """A key for one session, asked for at the moment it starts. The one it had before stops working."""
    one = session(store, id)
    if one['machine'] != name or not one['ours']:
        raise Refused('That session is not on this machine.', 403)
    if one['state'] in OVER:
        raise Refused('That session is over.', 409)
    if leaving(store, id) and not one['away']:  # nothing is opened only to be stopped
        raise Refused('That session is being stopped.', 409)
    with store.change():
        revoke(store, session=id)
        key = make_key(store, 'agent', one['name'], one['project'], id)
        who = who_has(store, key)
        if who is None:
            raise Refused('Somebody behind this session was let go, so it does not start.', 403)
        who.may_add(one['project'], reading=True)  # a challenger reads: its key is made as any session's
        return key


def _keep_finding(store: Store, one: Row, state: str, why: str) -> None:
    """What a challenger says when it is over is kept in `findings`, whole, until the orchestrator may be told
    it. A challenger that ended without findings says so, once. `_tell_waiting` tells it in the next round, so
    nothing is lost on a restart."""
    if state == 'ended' and one['said']:
        kind, words = 'challenged', one['said']
    else:
        kind, words = 'challenge_failed', ' '.join((why or 'no findings came out').split())[:600]
    row = {'id': new_id(), 'project': one['project'], 'challenger': one['name'], 'kind': kind, 'words': words}
    store.add('findings', **row, at=now(), woke=0, told=None)
