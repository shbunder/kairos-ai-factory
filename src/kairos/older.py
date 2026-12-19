"""What an older version left on its way to a session: put in the states of hearing.py, with its words.

An older version kept a job's text and whether a machine had it, but not who said what in it, nor whether the
agent read it. Its jobs are told by their `entries`: `null`. So this also holds for jobs it made after a
newer version was there for a while. The hub does this when it starts, before anybody calls.

What that version counted as told stays told, unless its session is in the middle of a turn, or never did or
said anything after it got the words and no other came after it. Then nobody knows, and it is told, marked.
"""

from typing import Any

from kairos import crew, floor, hearing, projects, spoken
from kairos.store import Row, Store
from kairos.who import KAIROS, OWNER

RECENT = 3600.0  # of what a session got in this time before its machine was last seen, all is in doubt
# Who worked in a project that never said so, before there were more leads than the orchestrator.
AGENTS = ('orchestrator', 'builder', 'reviewer', 'tester', 'lander')
STARTER = '\n\nFrom whoever started you: '


def take_in(store: Store) -> None:
    with store.change():
        _keep_agents(store)
        # There was one lead, the orchestrator, and it was the owner's.
        store.run(
            "UPDATE sessions SET lead_of = '' WHERE ours = 1 AND role = ? AND lead_of IS NULL",
            crew.ORCHESTRATOR,
        )
        left = store.all(
            "SELECT * FROM jobs WHERE entries = 'null' AND kind IN ('start', 'say') ORDER BY rowid"
        )
        for id in dict.fromkeys(job['session'] for job in left):
            one = store.one('SELECT * FROM sessions WHERE id = ?', id)
            jobs = [job for job in left if job['session'] == id]
            for job in jobs:
                state, kind = _stands(store, one, job, jobs) if one else (hearing.HEARD, job['kind'])
                settled = one is None or state == hearing.HEARD
                entries = [] if one is None or settled else _words(store, one, job)
                store.set('jobs', {'id': job['id']}, state=state, kind=kind, entries=entries)
        store.run("UPDATE jobs SET entries = '[]' WHERE entries = 'null'")
        _one_lead_each(store)


def _keep_agents(store: Store) -> None:
    """A project without a list of agents had the standard one. It is written down as it was, so that a newer
    standard adds nobody: that is for the owner to do."""
    were = [one for one in projects.DEFAULTS['agents'] if one['id'] in AGENTS]
    for row in store.all('SELECT id, settings FROM projects'):
        if 'agents' not in row['settings']:
            store.set('projects', {'id': row['id']}, settings={**row['settings'], 'agents': were})


def _one_lead_each(store: Store) -> None:
    """An answer to a question of a lead that was over woke it up beside the one that took its place. Only the
    newest of a conversation hears what is said, so the others stop."""
    for one in store.all(
        "SELECT * FROM sessions WHERE ours = 1 AND lead_of IS NOT NULL AND state NOT IN ('ended', 'failed')"
    ):
        there = floor.lead_now(store, floor.Talk(one['project'], one['role'], one['lead_of']))
        if there and there['id'] != one['id'] and not floor.leaving(store, one['id']):
            floor.stop(store, KAIROS, one['id'])


def _stands(store: Store, one: Row, job: Row, jobs: list[Row]) -> tuple[str, str]:
    """The state and the kind of this job. `jobs`: all that brought words to its session."""
    kind, state = job['kind'], job['state']
    over = one['state'] in floor.OVER
    on_its_way = state in (hearing.WAITING, hearing.TAKEN)
    if on_its_way and (over or _behind_a_stop(store, job)):  # that version let it run into the stop
        return (hearing.MISSED if state == hearing.WAITING else hearing.MAYBE), 'kept'
    if on_its_way:
        return state, kind
    done = [other for other in jobs if other['state'] == 'done']
    if state in ('dropped', 'failed'):  # it counted these as told, though nobody heard them
        gone_by = _another_came(store, one) or any(jobs.index(other) > jobs.index(job) for other in done)
        unheard = hearing.MISSED if state == 'dropped' else hearing.MAYBE
        return (hearing.HEARD if gone_by else unheard), kind
    if over:
        doubt = job is done[-1] and not _did_something(store, job) and not _another_came(store, one)
        return (hearing.MAYBE if doubt else hearing.HEARD), kind
    seen = store.one('SELECT seen FROM machines WHERE id = ?', one['machine']) or {'seen': 0}
    late = job is done[-1] or (job['taken'] or 0) > seen['seen'] - RECENT
    return (hearing.GIVEN if late and _in_a_turn(store, one) else hearing.HEARD), kind


def _behind_a_stop(store: Store, job: Row) -> bool:
    return bool(
        store.one(
            "SELECT 1 FROM jobs WHERE session = ? AND kind = 'stop' AND state IN ('waiting', 'taken')"
            ' AND rowid < (SELECT rowid FROM jobs WHERE id = ?)',
            job['session'],
            job['id'],
        )
    )


def _another_came(store: Store, one: Row) -> bool:
    """A later session on this ticket; for a lead, a later one in its conversation."""
    return bool(
        store.one(
            'SELECT 1 FROM sessions WHERE project = ? AND ticket IS ? AND (ticket IS NOT NULL OR role = ?)'
            ' AND lead_of IS ? AND ours = 1 AND id != ? AND started > ?',
            one['project'],
            one['ticket'],
            one['role'],
            one['lead_of'],
            one['id'],
            one['started'],
        )
    )


def _did_something(store: Store, job: Row) -> bool:
    return bool(
        store.one(
            "SELECT 1 FROM session_log WHERE session = ? AND kind IN ('said', 'tool') AND at > ?",
            job['session'],
            job['taken'] or job['created'],
        )
    )


def _in_a_turn(store: Store, one: Row) -> bool:
    asks = "SELECT 1 FROM asks WHERE session = ? AND kind = 'permission' AND answered IS NULL"
    return one['state'] in (*floor.AT_WORK, 'held') or one['away'] or bool(store.one(asks, one['id']))


# Who said what in it


def _words(store: Store, one: Row, job: Row) -> list[Row]:
    text = job['payload'].get('prompt') or job['payload'].get('text') or ''
    restarted = [spoken.by(KAIROS, 'restarted')]
    if text in (floor.RESTARTED, spoken.build(restarted)):  # for this session only
        return hearing.said(spoken.kept(restarted) if floor.is_lead(one) else [], here=True)
    if floor.is_lead(one):
        return hearing.said(_said_to_a_lead(store, one, job, text))
    if job['kind'] == 'start' or 'prompt' in job['payload']:
        # The words stand last. What is above them in the text cannot be mistaken for the line before them.
        above, line, rest = text.rpartition('\n\nStates a ticket goes through: ')
        words = (line + rest if line else above + rest).partition(STARTER)[2]
        return hearing.said([words] if words else [])
    asked = 'You asked: '
    return hearing.said([f'{one["name"]} asked: {text[len(asked) :]}' if text.startswith(asked) else text])


def _said_to_a_lead(store: Store, one: Row, job: Row, text: str) -> list[Any]:
    """The conversation keeps it, just before the job was made. What is not there is read from the text."""
    for message in store.all(
        "SELECT * FROM messages WHERE project = ? AND who != 'orchestrator' AND job = ''"
        ' AND at BETWEEN ? AND ? ORDER BY id DESC',
        one['project'],
        job['created'] - 5,
        job['created'],
    ):
        entries = spoken.again(message)
        whole = (spoken.build(entries), message['text'])
        if text in whole or (job['kind'] == 'start' and all(entry.text in text for entry in _typed(entries))):
            store.set('messages', {'id': message['id']}, job=job['id'])
            return spoken.kept(entries)
    if not job['payload'].get('built'):
        return spoken.kept([spoken.unmarked(text)])
    above, line, owners = text.partition(f'\n\n{spoken.OWNERS}\n\n')
    if not line:
        return spoken.kept([spoken.unmarked(above)])
    message = [spoken.by(OWNER, 'wrote', owners.partition(':\n')[2])]
    if spoken.build(message) == text:
        return spoken.kept(message)
    return spoken.kept([spoken.unmarked(above), spoken.by(OWNER, 'wrote', owners)])


def _typed(entries: list[spoken.Entry]) -> list[spoken.Entry]:
    """Those whose words stand in the text as they are; others are written out on one line."""
    return [entry for entry in entries if entry.kind in ('owner', 'older')]
