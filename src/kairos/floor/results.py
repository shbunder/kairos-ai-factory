"""Results: what a session on a ticket hands in with `finish`, and what Kairos writes for a session that ends
without one. A session has one result, for its own ticket only, and every result of a ticket is kept. One that
is woken up after it ended may hand in a new one: the one before was judged at that end, and stays (`_kept`).
"""

import json
import re
from typing import Any

from kairos import pictures, projects, tickets
from kairos.errors import Refused
from kairos.floor import yes
from kairos.floor.shared import OVER, _cut_to, _short, session
from kairos.store import Row, Store, now
from kairos.who import Who

SUCCESS, FAILED, COULD_NOT_RUN = 'success', 'failed', 'could_not_run'
HANDED = (SUCCESS, FAILED)  # what a session hands in; `could_not_run` is written by Kairos alone
SUMMARY = 300  # signs of the one sentence a result says
REPORT = 20000  # signs of the report a result keeps
NO_REASON = 'No reason was given.'
COMMIT = re.compile(r'[0-9a-f]{7,40}')  # a commit as a machine reports it
NO_COMMIT = 'the commit of its branch is not known to the machine.'
NO_SUMMARY = 'its result has no summary sentence.'


def commit_of(store: Store, project: str, machine: str, branch: str) -> str:
    """The commit of the session's branch on its machine, as the machine last reported it. Empty when none."""
    if not branch:
        return ''
    row = store.one(
        'SELECT data FROM branches WHERE project = ? AND machine = ? AND name = ?', project, machine, branch
    )
    return str(row['data'].get('commit', '')) if row else ''


def _open(store: Store, id: str) -> bool:
    """Whether this session has a result that was not judged yet: then it hands in no other."""
    return store.one('SELECT 1 FROM results WHERE session = ? AND counted = 0', id) is not None


def _kept(store: Store, id: str) -> None:
    """The result of this session's earlier work makes room for a new one: it is kept as `<session>/<number>`,
    so what is under the session's own id is always its last."""
    before = store.one("SELECT COUNT(*) AS n FROM results WHERE session LIKE ? || '/%'", id) or {'n': 0}
    store.run('UPDATE results SET session = ? WHERE session = ?', f'{id}/{before["n"] + 1}', id)


def _write(
    store: Store, one: Row, outcome: str, summary: str, report: str, commit: str = '',
    shown: list[Row] | None = None,
) -> None:  # fmt: skip
    at = now()
    sha = commit or commit_of(store, one['project'], one['machine'], one['branch'])
    ticket = store.one(
        'SELECT state FROM tickets WHERE project = ? AND key = ?', one['project'], one['ticket']
    )
    _kept(store, one['id'])
    store.add(
        'results',
        session=one['id'],
        project=one['project'],
        ticket=one['ticket'],
        role=one['role'],
        machine=one['machine'],
        outcome=outcome,
        summary=summary,
        report=report,
        commit_sha=sha,
        at=at,
        seconds=max(0.0, at - one['started']),
        state=(ticket or {}).get('state', ''),  # the state the round ran in: the page's rounds of a phase
        counted=0,  # judged when its session ends
        pictures=shown or [],
    )


def finish(
    store: Store, who: Who, outcome: str, summary: str, report: str = '', shown: list[Row] | None = None
) -> Row:
    """What a session hands in for its ticket, once each time it works. The ticket is the session's own: none
    is named. `shown`: pictures of the work, for a person that a step after it asks how it looks."""
    if not who.session or who.reads_only or who.scheduled:
        raise Refused('Only a session that works on a ticket hands in a result.')
    one = session(store, who.session)
    if not one['project'] or not one['ticket']:
        raise Refused('This session works on no ticket: it has no result to hand in.')
    if one['state'] in OVER:
        raise Refused('That session is over: its result was written by Kairos.')
    if _open(store, one['id']):
        raise Refused('This session has handed in its result already.')
    if outcome not in HANDED:
        raise Refused('The outcome is success or failed.')
    summary = ' '.join(summary.split())
    if not summary:
        raise Refused('Say the result in one sentence.')
    kept = pictures.each(store, one['project'], shown or [])
    if outcome == SUCCESS and not kept:
        _needs_pictures(store, one)
    with store.change():
        _write(store, one, outcome, _cut_to(summary, SUMMARY), _cut_to(report, REPORT), shown=kept)
    store.tell(one['project'], 'tickets')
    return {'ticket': one['ticket'], 'outcome': outcome}


def _needs_pictures(store: Store, one: Row) -> None:
    """Refuses a success without pictures where a person is asked next how it looks (KAI-378). Pictures handed
    in before do not do: the machines may still name an older commit for the branch than the one just pushed,
    so Kairos cannot know here that they show this one."""
    ticket = tickets.get(store, one['project'], one['ticket'])
    step = projects.look_after(projects.get(store, one['project'])['settings'], ticket)
    if step is None or one['crossed']:
        return
    raise Refused(
        f'After you, {yes.named(store, step["who"])} is asked how it looks, and the question shows your'
        f' pictures. Hand in one to {pictures.MOST} of them in `pictures`, of the commit you pushed: put each'
        ' in with the address of the tool `upload_address`.'
    )


def hold(store: Store, id: str, told: Any) -> None:
    """What a machine says its cloud session's last turn holds: the result in its form, with the commit the
    machine fetched, or the reason it has none. A session's machine tells it at each turn's end; only the last
    one counts, and it is written as the session's result when the session ends (`settle`)."""
    if type(told) is not dict:
        return
    commit = told.get('commit')
    summary = ' '.join(str(told.get('summary') or '').split())
    if 'missing' in told:
        kept = {'missing': _short(' '.join(str(told['missing']).split())) or NO_REASON}
    elif told.get('outcome') not in HANDED or type(commit) is not str or not COMMIT.fullmatch(commit):
        kept = {'missing': _short(NO_COMMIT)}
    elif not summary:
        kept = {'missing': _short(NO_SUMMARY)}
    else:
        kept = {
            'outcome': told['outcome'],
            'summary': _cut_to(summary, SUMMARY),
            'report': _cut_to(str(told.get('report') or ''), REPORT),
            'commit': commit,
        }
    store.set('sessions', {'id': id}, handed=json.dumps(kept))


def settle(store: Store, one: Row, state: str, why: str, refused: bool) -> None:
    """The result of a session on a ticket when it ends: what its last turn held, when that is a result, else
    Kairos's could not run, with the reason the turn gave. What a turn held is written once: a session that is
    woken up and only answers has nothing new."""
    if _open(store, one['id']):
        return
    kept = json.loads(one['handed'] or '{}')
    store.set('sessions', {'id': one['id']}, handed='')
    if 'outcome' in kept:
        last = store.one(
            'SELECT outcome, summary, report, commit_sha FROM results WHERE session = ?', one['id']
        )
        if last and tuple(last.values()) == tuple(
            kept[name] for name in ('outcome', 'summary', 'report', 'commit')
        ):
            return  # an earlier version left it with the session after it was written
        _write(store, one, kept['outcome'], kept['summary'], kept['report'], kept['commit'])
        return
    # It ran through the change-over: it keeps the old rules, and ending is no 'could not run'.
    if one['crossed']:
        return
    could_not_run(store, one, state, kept.get('missing') or why, refused)


def told_in_words(store: Store, id: str) -> Row:
    """What the machine of this session read in the last message of its turn: a result, or why it holds none.
    Empty for a session that has the tool `finish`, whose machine reads nothing."""
    row = store.one('SELECT handed FROM sessions WHERE id = ?', id)
    return json.loads((row or {}).get('handed') or '{}')


def handed_in(store: Store, id: str) -> bool:
    """Whether this session handed in a result of its own, now or before it was woken up."""
    if 'outcome' in told_in_words(store, id):
        return True
    marks = ', '.join('?' * len(HANDED))
    return bool(
        store.one(
            f"SELECT 1 FROM results WHERE (session = ? OR session LIKE ? || '/%') AND outcome IN ({marks})",  # noqa: S608 - only marks
            id,
            id,
            *HANDED,
        )
    )


def told_commit(store: Store, id: str, commit: Any) -> None:
    """The commit of the session's folder, as its machine tells it at the end of a turn. The last one told
    before the session ends is the commit its result counts for (`at_end`)."""
    if type(commit) is str and COMMIT.fullmatch(commit):
        store.set('sessions', {'id': id}, last_commit=commit)


def at_end(store: Store, id: str) -> None:
    """The session is over: its result counts for the commit its machine told at its last turn's end, not for
    the one the machine last reported of its branch, which can be older than the push (KAI-357). A session
    whose machine told none keeps the commit its result was written with."""
    row = store.one('SELECT last_commit FROM sessions WHERE id = ?', id)
    if row and row['last_commit']:
        store.run(
            'UPDATE results SET commit_sha = ? WHERE session = ? AND counted = 0', row['last_commit'], id
        )


def could_not_run(store: Store, one: Row, state: str, why: str, refused: bool) -> None:
    """Kairos's own result for a session on a ticket that ends without one: its start was refused, it failed
    (a crash), or it ended some other way. The reason is written in, so the ticket says why. Written once."""
    if store.one('SELECT 1 FROM results WHERE session = ?', one['id']) is not None:
        return
    if refused:
        lead = 'its start was refused'
    elif state == 'failed':
        lead = 'the session failed'
    else:
        lead = 'the session ended without a result'
    reason = _short(' '.join(why.split())) or NO_REASON
    summary = f'Could not run: {lead}. Reason: {reason}'
    _write(store, one, COULD_NOT_RUN, _cut_to(summary, SUMMARY), '')
