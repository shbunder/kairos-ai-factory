"""The pictures of a question to the owner (KAI-373). A session puts each in as any picture (bring.py) and
names it in its question. They stay in the hub, for whoever is in the project, and are taken out when nobody
needs them any more (`tidy`).

A picture shows the ticket's branch at one commit. Whether that branch has moved on since is judged where the
branches are known: `are_old` in floor/cards.py.
"""

import re
from typing import Any

from kairos import screens, sdk, tickets
from kairos.errors import Refused
from kairos.given import Shape
from kairos.store import Row, Store, now

MOST = 4
LARGEST = 1024 * 1024
NAME, WORDS = 40, 200  # characters: what stands under it, and the sentence for who cannot see it
KEPT = 30 * 86400.0  # seconds after its ticket closed, or after the answer when it has no ticket
SHAPE: Shape = {'file': str, 'name': str, 'words': str}  # what the tool takes for one picture
COMMIT = re.compile(r'[0-9a-f]{7,40}')


def check(store: Store, project: str, given: list[Row], ticket: str | None, commit: str) -> list[Row]:
    """The pictures of a question as they are kept, or why they are refused."""
    kept = each(store, project, given)
    branch = tickets.get(store, project, ticket)['branch'] if ticket else ''
    if kept and branch and not COMMIT.fullmatch(commit):
        raise Refused(
            f'Say in `commit` which commit of {branch} the pictures show, as git writes it: when the branch'
            ' moves on, the card says that they are old.'
        )
    return kept


def each(store: Store, project: str, given: list[Row]) -> list[Row]:
    """The pictures as they are kept, whatever commit they show: with a result, Kairos knows it itself."""
    if len(given) > MOST:
        raise Refused(f'A question has at most {MOST} pictures, and these are {len(given)}.')
    return [_one(store, project, one) for one in given]


def _one(store: Store, project: str, given: Row) -> Row:
    name, words = (' '.join(str(given.get(part) or '').split()) for part in ('name', 'words'))
    if not name or len(name) > NAME:
        raise Refused(f'Each picture has a `name` of at most {NAME} characters, such as "New, dark".')
    if not words or len(words) > WORDS:
        raise Refused(
            f'The picture "{name}" has no `words`: one sentence of at most {WORDS} characters that says what'
            ' it shows, for who cannot see it.'
        )
    row = store.one('SELECT * FROM files WHERE id = ? AND project = ?', given.get('file'), project)
    if row is None:
        raise Refused(
            f'The picture "{name}" is not in this project. Put it in first, with the address of the tool'
            ' `upload_address`, and give the id that comes back as `file`.'
        )
    if row['size'] > LARGEST:
        raise Refused(
            f'The picture "{name}" is {row["size"] / LARGEST:.1f} MB, and 1 MB is the most for a question.'
            ' Make it smaller and put it in again.'
        )
    return {'file': row['id'], 'name': name, 'words': words}


def tidy(store: Store) -> None:
    """Takes out the pictures of questions, and of results, whose ticket closed KEPT ago. One that a page of
    the project shows, or another question or result still has, stays there."""
    held = [{**ask, 'of': ('asks', 'id')} for ask in store.all("SELECT * FROM asks WHERE pictures != '[]'")]
    held += [
        {**one, 'of': ('results', 'session')}
        for one in store.all("SELECT * FROM results WHERE pictures != '[]'")
    ]
    over = [_is_over(store, one) for one in held]
    gone = [one for one, ended in zip(held, over, strict=True) if ended]
    if not gone:
        return
    still = {
        shot['file'] for one, ended in zip(held, over, strict=True) if not ended for shot in one['pictures']
    }
    for ask in gone:
        shown = still | _on_pages(store, ask['project'])
        files = {one['file'] for one in ask['pictures']} - shown
        with store.change():
            table, id = ask['of']
            store.set(table, {id: ask[id]}, pictures=[])
            for file in files:
                store.run('DELETE FROM files WHERE id = ?', file)
        for file in files:
            (store.files / file).unlink(missing_ok=True)


def _is_over(store: Store, ask: Row) -> bool:
    if not ask['ticket']:
        return ask['answered'] is not None and ask['answered'] < now() - KEPT
    if ask['ticket'] not in tickets.closed_keys(store, ask['project']):
        return False
    moved = store.one(
        "SELECT MAX(at) AS at FROM activity WHERE project = ? AND ticket = ? AND kind = 'move'",
        ask['project'],
        ask['ticket'],
    )
    closed: Any = (moved or {}).get('at') or tickets.get(store, ask['project'], ask['ticket'])['updated']
    return closed < now() - KEPT


def _on_pages(store: Store, project: str) -> set[str]:
    rows = store.all('SELECT content FROM screens WHERE project = ? AND kind = ?', project, screens.PANELS)
    return {file for row in rows if row['content'] for file in sdk.files(row['content'])}
