"""Makes the databases of older versions in this folder, with the code of that version:

    git archive <commit> src | tar -x -C <folder>
    PYTHONPATH=<folder>/src python tests/older/make.py tests/older/<commit>.sql

Each project in it is one situation that words were in when that version was replaced, once for the
orchestrator and once for the session of a ticket. test_older.py says what has to become of them.
"""

import sqlite3
import sys
import tempfile
from pathlib import Path

from kairos import floor, projects, tickets
from kairos.store import Store
from kairos.who import OWNER

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 99, 'runner': 'old'}
KEYS = {'L': 'lead', 'T': 'ticket'}


class Made:
    """One session, and the words `Paint it red` on their way to it."""

    def __init__(self, store: Store, project: str, who: str, words: str) -> None:
        self.store, self.project, self.who = store, project, who
        self.box = f'box-{project}'
        floor.hello(store, self.box, BOX)
        projects.create(store, OWNER, project, project.title(), settings={'prefix': 'T', 'machine': self.box})
        if who == 'ticket':
            tickets.add(store, OWNER, project, 'Something', key='T-1', state='ready')
            self.id = floor.start(store, OWNER, project, 'T-1', words=words)['id']
        else:
            self.talk(words)
            self.id = (floor.orchestrator(store, project) or {})['id']

    def talk(self, words: str) -> None:
        if self.who == 'lead':
            floor.talk(self.store, OWNER, self.project, words)
        else:
            floor.say(self.store, OWNER, self.id, words)

    def take(self) -> list[dict]:
        return floor.take(self.store, self.box)

    def hears(self, **news: object) -> None:
        floor.heard(self.store, self.box, self.id, news)

    def does(self) -> None:
        for job in self.take():
            self.hears(state='starting')
            floor.finished(self.store, self.box, job['id'])
            self.hears(state='working')

    def ready(self) -> None:
        self.does()
        self.hears(lines=[{'kind': 'said', 'text': 'I look'}])
        self.hears(state='idle' if self.who == 'lead' else 'working')


def said(store: Store, who: str, how: str) -> None:
    """A message to a session that is there."""
    one = Made(store, f'{who}-{how}', who, 'Hello')
    one.ready()
    if how in ('stopped', 'stopping'):
        floor.stop(store, OWNER, one.id)
        one.take() if how == 'stopping' else None
    one.talk('Paint it red')
    if how == 'before':
        floor.stop(store, OWNER, one.id)
    if how in ('given', 'told'):
        one.does()
    if how == 'told':
        one.hears(lines=[{'kind': 'said', 'text': 'Painted it'}], state='idle')
    if how in ('taken', 'failed'):
        jobs = one.take()
    if how in ('dropped', 'failed'):
        floor.end(store, one.id, 'ended')
    if how == 'failed':
        floor.finished(store, one.box, jobs[0]['id'], 'That session is over')


def make(store: Store) -> None:
    for who in ('lead', 'ticket'):
        for how in ('waits', 'stopped', 'stopping', 'before', 'taken', 'given', 'failed', 'dropped', 'told'):
            said(store, who, how)
        for how in ('waits', 'taken', 'given'):
            one = Made(store, f'{who}-start-{how}', who, 'Paint it red')
            one.take() if how == 'taken' else one.does() if how == 'given' else None


def main(to: str) -> None:
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder))
        make(store)
        store.run('DROP TABLE search')  # the newer version makes it again
        store.close()
        base = sqlite3.connect(Path(folder) / 'kairos.sqlite')
        lines = [line for line in base.iterdump() if not line.startswith('INSERT INTO "keys"')]
        Path(to).write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main(sys.argv[1])
