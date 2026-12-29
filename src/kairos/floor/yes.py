"""The yes of a person in a ticket's phase: whom it is asked of, about which commit, and what they said.

Two things of a phase wait for one: a step that is a person (KAI-378), and a landing that changes a file the
owner named (KAI-318). Both ask with the same card (KAI-373). An answer counts for the step it was asked for
(`of_step`), one commit (`pictures_of`), one person (`asked`) and whether it was about a look: when one of
these differs, it is another question. Who may answer is in asks.py, `may_answer`: the owner, and the person
the step names; never a session.

When it is asked and what the answer does to the ticket is in phases.py. No session waits for an answer.
"""

from dataclasses import dataclass

from kairos import asks, crew, projects
from kairos.store import Row, Store, now
from kairos.who import KAIROS

YES, NO = 'Yes', 'No'  # the answers; those of a question about a look are in asks.py


@dataclass(frozen=True)
class Wanted:
    """A yes that the current step of a ticket waits for."""

    of: str  # the state and the place of the step in its phase, `building/1`
    commit: str
    asked: str = ''  # `@` and the id of the person the step names; '' is the owner
    look: bool = False
    files: tuple[str, ...] = ()  # of a landing: what it changes of the files the owner named


def named(store: Store, asked: str) -> str:
    """Whom the step names, in a sentence."""
    return 'the owner' if asked in ('', projects.THE_OWNER) else crew.holder(store, {}, asked)['name']


def latest(store: Store, project: str, key: str, wanted: Wanted, before: Row) -> Row | None:
    """The newest question for exactly this yes. `before`: what a version before KAI-378 kept on the ticket of
    its question about a landing, so that a yes given then still counts, and a no is not used again."""
    row = store.one(
        'SELECT * FROM asks WHERE project = ? AND ticket = ? AND of_step = ? AND pictures_of = ?'
        ' AND asked = ? AND look = ? ORDER BY rowid DESC LIMIT 1',
        project,
        key,
        wanted.of,
        wanted.commit,
        wanted.asked,
        int(wanted.look),
    )
    if row is None and wanted.files and before.get('commit') == wanted.commit:
        row = store.one('SELECT * FROM asks WHERE id = ?', before.get('ask'))
        if row and before.get('judged'):
            row['acted'] = row['answered']
    return row


def said(row: Row | None) -> tuple[str, str]:
    """YES or NO, with the words of a no; empty while it is not answered. A no from before it had words gives
    none."""
    if row is None or not row['answer']:
        return '', ''
    if words := asks.words_of(row):
        return NO, words
    return (YES if row['answer'] in (YES, asks.GOOD) else NO), ''


def used(store: Store, row: Row) -> None:
    """The no of this question sends its ticket back now. Kept on the question, as what the ticket holds after
    a send-back is written over by the next failure of any phase."""
    store.set('asks', {'id': row['id']}, acted=now())


def right_since(store: Store, row: Row) -> bool:
    """Whether an agent handed in success on the ticket after the no of this question sent it back."""
    if not row['acted']:
        return False
    found = store.one(
        "SELECT 1 FROM results WHERE project = ? AND ticket = ? AND outcome = 'success' AND counted = 1"
        ' AND at > ?',
        row['project'],
        row['ticket'],
        row['acted'],
    )
    return found is not None


def who_said(row: Row) -> str:
    return row['answered_by'] if row['invited'] else 'The owner'


def ask(
    store: Store, project: str, key: str, wanted: Wanted, question: str, advice: str, to: tuple[str, str],
    shown: list[Row],
) -> None:  # fmt: skip
    """`to`: what a yes does and what a no does. `shown`: the pictures, of the commit it is about."""
    options, worded = ([asks.GOOD, asks.CHANGE], asks.CHANGE) if wanted.look else ([YES, NO], NO)
    row = asks.add(
        store, KAIROS, project, question, advice, options, ticket=key, worded=worded, explains=list(to)
    )
    store.set(
        'asks', {'id': row['id']}, of_step=wanted.of, asked=wanted.asked, look=int(wanted.look),
        pictures=shown, pictures_of=wanted.commit, pictures_seen=wanted.commit,
    )  # fmt: skip


def pictures_of(store: Store, project: str, key: str, commit: str) -> list[Row]:
    """The pictures an agent handed in with its result on this commit of the ticket, the newest."""
    row = store.one(
        'SELECT pictures FROM results WHERE project = ? AND ticket = ? AND commit_sha = ?'
        " AND commit_sha != '' AND pictures != '[]' ORDER BY at DESC, rowid DESC LIMIT 1",
        project,
        key,
        commit,
    )
    return row['pictures'] if row else []


def open_ones(store: Store) -> list[Row]:
    """Every open question of a step, of the projects that are not archived."""
    return store.all(
        "SELECT a.* FROM asks a JOIN projects p ON p.id = a.project WHERE a.of_step != ''"
        ' AND a.answered IS NULL AND p.archived = 0'
    )


def is_for(row: Row, wanted: Wanted | None) -> bool:
    kept = (row['of_step'], row['pictures_of'], row['asked'], bool(row['look']))
    return wanted is not None and kept == (wanted.of, wanted.commit, wanted.asked, wanted.look)


def take_away(store: Store, row: Row) -> None:
    """A question that no longer holds is gone, and nothing is answered for it. One answered meanwhile stays:
    its answer counts for the commit it was about, and for no other."""
    store.run('DELETE FROM asks WHERE id = ? AND answered IS NULL', row['id'])
    store.tell(row['project'], 'asks')


def rounds(store: Store, project: str, key: str, of: str) -> list[Row]:
    """The answered questions of this step on the ticket, in order."""
    return store.all(
        'SELECT * FROM asks WHERE project = ? AND ticket = ? AND of_step = ? AND answered IS NOT NULL'
        ' ORDER BY answered, rowid',
        project,
        key,
        of,
    )
