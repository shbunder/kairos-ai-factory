"""Words on their way when Kairos is replaced by a newer version: none is lost, and none told twice as new.

The databases were made by the versions themselves: see older/make.py."""

import json
import sqlite3
from collections.abc import Generator
from pathlib import Path

import pytest

from kairos import docs, floor, hearing, older, schedule, spoken, tickets
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Row, Store, now
from kairos.who import KAIROS, OWNER

MADE = Path(__file__).parent / 'older'
# The one from before it was kept who speaks, the first one that is put on the server, and the newest one
# that does not know what became of words; and one from just before sessions on a schedule.
VERSIONS = ('2f1d521', 'c5886e0', 'ac04a2f', '1ecd732')
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 99}
WORDS = 'Paint it red'


@pytest.fixture(params=VERSIONS)
def left(request: pytest.FixtureRequest, tmp_path: Path) -> Generator[Store]:
    """What that version left, opened by a hub of this one."""
    folder = tmp_path / 'data'
    folder.mkdir()
    base = sqlite3.connect(folder / 'kairos.sqlite')
    base.executescript((MADE / f'{request.param}.sql').read_text())
    base.close()
    store = Store(folder)
    make_hub(Settings(data=folder), store)
    yield store
    store.close()


def how(text: str) -> str:
    """How the words stand in what a session is told: new, maybe told before, or not at all."""
    if WORDS not in text:
        return ''
    if not text.startswith(('Kairos | ', 'Unknown | ')):
        before = text.partition(WORDS)[0]
        last = max((floor.UNHEARD, floor.MAYBE_HEARD, floor.TOLD_AGAIN), key=before.rfind)
        return 'maybe' if last in before and last != floor.UNHEARD else 'new'
    above, _, owners = text.partition(spoken.OWNERS)
    _, _, now = above.rpartition(spoken.SAYS['so_far'])
    parts = [*now.splitlines(), *(part for part in owners.split('\n\n[') if '] Earlier.' not in part)]
    parts = [part for part in parts if WORDS in part]
    assert len(parts) < 2
    return '' if not parts else 'maybe' if spoken.MAYBE in parts[0].lower() else 'new'


class Left:
    """The session of one situation, and its machine."""

    def __init__(self, store: Store, who: str, situation: str) -> None:
        self.store, self.who, self.project = store, who, f'{who}-{situation}'
        self.box = f'box-{self.project}'
        (one,) = store.all('SELECT id FROM sessions WHERE project = ?', self.project)
        self.id = one['id']

    def told(self, id: str) -> str:
        """It does all its jobs, and this is how the words come to this session."""
        found = set()
        for _ in range(3):
            for job in floor.take(self.store, self.box):
                if job['session'] == id and job['kind'] != 'stop':
                    found.add(how(job.get('prompt') or job['text']))
                floor.finished(self.store, self.box, job['id'])
                if job['kind'] == 'stop':
                    floor.heard(self.store, self.box, job['session'], {'state': 'ended'})
        found.discard('')
        assert len(found) < 2
        return found.pop() if found else ''

    def next_one(self) -> str:
        if self.who == 'lead':
            floor.talk(self.store, OWNER, self.project, 'And the door')
            return (floor.orchestrator(self.store, self.project) or {})['id']
        if tickets.get(self.store, self.project, 'T-1')['state'] != 'ready':
            tickets.move(self.store, OWNER, self.project, 'T-1', 'ready')
        return floor.start(self.store, OWNER, self.project, 'T-1')['id']


# What the same session is told, and then what the next one is told: after the machine restarted with the new
# version, and after somebody pressed Stop first.
TABLE = {
    'waits': (('new', 'maybe'), ('', 'new')),
    'stopped': (('', 'new'), ('', 'new')),
    'stopping': (('', 'new'), ('', 'new')),
    'before': (('', 'new'), ('', 'new')),
    'taken': (('maybe', 'maybe'), ('', 'maybe')),
    'given': (('maybe', 'maybe'), ('', 'maybe')),
    'failed': (('', 'maybe'), ('', 'maybe')),
    'dropped': (('', 'new'), ('', 'new')),
    'told': (('', ''), ('', '')),
    'start-waits': (('new', 'maybe'), ('', 'new')),
    'start-taken': (('maybe', 'maybe'), ('', 'maybe')),
    'start-given': (('maybe', 'maybe'), ('', 'maybe')),
}


@pytest.mark.parametrize('who', ['lead', 'ticket'])
@pytest.mark.parametrize('stop', [False, True])
def test_what_an_older_version_left_on_its_way_arrives(left: Store, who: str, stop: bool) -> None:
    wrong = {}
    for situation, expected in TABLE.items():
        it = Left(left, who, situation)
        if stop:
            floor.stop(left, OWNER, it.id)
        floor.hello(left, it.box, BOX)
        same = it.told(it.id)
        if floor.session(left, it.id)['state'] not in floor.OVER:
            floor.end(left, it.id, 'ended')
        fresh = it.next_one()
        if (found := (same, it.told(fresh))) != expected[stop]:
            wrong[situation] = found
        took = [job['id'] for job in hearing.of_session(left, fresh)]
        floor.heard(left, it.box, fresh, {'state': 'working', 'took': took})
        floor.end(left, fresh, 'ended')
        assert it.told(it.next_one()) == ''  # that one surely heard them
    assert wrong == {}


def test_every_job_is_in_a_state_the_table_knows_and_once(left: Store) -> None:
    def jobs() -> list[Row]:
        return left.all('SELECT * FROM jobs')

    before = jobs()
    assert {job['state'] for job in before if job['kind'] in hearing.KINDS} <= set(hearing.STATES)
    assert all(job['entries'] is not None for job in before)
    over = {one['id'] for one in left.all("SELECT id FROM sessions WHERE state IN ('ended', 'failed')")}
    live = (*hearing.OFFERED, *hearing.IN_HAND, hearing.GIVEN)
    assert not [
        job for job in before if job['session'] in over and job['state'] in live and job['kind'] != 'stop'
    ]
    older.take_in(left)
    assert jobs() == before


def test_the_owners_words_stay_the_owners_where_that_was_kept(left: Store) -> None:
    """An older version did not keep who speaks. Then it is nobody's."""
    it = Left(left, 'lead', 'stopped')
    (job,) = [job for job in hearing.of_session(left, it.id) if WORDS in json.dumps(job['entries'])]
    (entry,) = [item['words'] for item in job['entries']]
    known = left.one('SELECT entries FROM messages WHERE text = ? AND project = ?', WORDS, it.project) or {}
    assert entry['kind'] == ('owner' if known['entries'] else 'older') and entry['text'] == WORDS


def test_the_conversation_of_before_is_the_owners_with_the_orchestrator(left: Store) -> None:
    """With its messages, and with the orchestrator that is at work."""
    it = Left(left, 'lead', 'given')
    before = left.all('SELECT text FROM messages WHERE project = ? ORDER BY id', it.project)
    assert [m['text'] for m in floor.thread(left, OWNER, it.project)] == [m['text'] for m in before] != []
    assert (floor.orchestrator(left, it.project) or {})['id'] == it.id
    floor.hello(left, it.box, BOX)
    floor.talk(left, OWNER, it.project, 'And the door')
    assert len(left.all('SELECT id FROM sessions WHERE project = ?', it.project)) == 1
    others = left.all("SELECT * FROM sessions WHERE role != 'orchestrator' OR ours = 0")
    assert others and all(one['lead_of'] is None for one in others)


@pytest.mark.parametrize('answer', [False, True])
def test_a_message_that_is_not_in_the_conversation_is_read_from_its_job(
    store: Store, project: str, answer: bool
) -> None:
    """Such as one sent to the session itself, or an answer to its question."""
    floor.hello(store, 'box', {**BOX, 'name': 'box'})
    floor.talk(store, OWNER, project, 'Hello')
    (one,) = store.all('SELECT * FROM sessions')
    store.run("UPDATE messages SET job = ''")  # said just before it, and not what is in this job
    entries = [spoken.by(OWNER, 'answer' if answer else 'wrote', WORDS)]
    payload = {'text': spoken.build(entries), 'built': True}
    store.add('jobs', id='old', machine='box', kind='say', session=one['id'], payload=payload, created=now())
    older.take_in(store)
    job = store.one("SELECT * FROM jobs WHERE id = 'old'") or {}
    owners = [item['words']['text'] for item in job['entries'] if item['words']['kind'] == 'owner']
    assert len(owners) == 1 and (WORDS in owners[0] if answer else owners[0] == WORDS)


def an_older_job(
    store: Store, project: str, words: str, state: str, over: str = '', later: bool = False
) -> str:
    """One of a ticket's session, and what this version makes of it."""
    floor.hello(store, 'box', {**BOX, 'name': 'box'})
    tickets.add(store, OWNER, project, 'Something', key='T-1')
    one = floor.start(store, OWNER, project, 'T-1')['id']
    store.run('DELETE FROM jobs')
    store.add('jobs', id='old', machine='box', kind='say', session=one, payload={'text': words}, state=state,
              created=2, taken=3)  # fmt: skip
    if over:
        floor.end(store, one, over)
    store.set('jobs', {'id': 'old'}, state=state)
    if later:
        floor.end(store, floor.start(store, OWNER, project, 'T-1')['id'], 'ended')
    older.take_in(store)
    return (store.one("SELECT state FROM jobs WHERE id = 'old'") or {})['state']


@pytest.mark.parametrize('later', [False, True])
@pytest.mark.parametrize(
    ('was', 'is_now'), [('failed', hearing.MAYBE), ('dropped', hearing.MISSED), ('done', hearing.MAYBE)]
)
def test_words_of_a_session_that_is_over_are_kept_until_another_came(
    store: Store, project: str, was: str, is_now: str, later: bool
) -> None:
    """The last words it got, after which it said nothing. An older version told these to nobody."""
    assert an_older_job(store, project, WORDS, was, 'failed', later) == (hearing.HEARD if later else is_now)


def test_that_the_machine_restarted_is_not_told_to_the_next(store: Store, project: str) -> None:
    floor.hello(store, 'box', {**BOX, 'name': 'box'})
    floor.talk(store, OWNER, project, 'Hello')
    (one,) = store.all('SELECT * FROM sessions')
    payload = {'text': spoken.build([spoken.by(KAIROS, 'restarted')]), 'built': True}
    store.add('jobs', id='old', machine='box', kind='say', session=one['id'], payload=payload, created=1)
    older.take_in(store)
    floor.end(store, one['id'], 'ended')
    floor.talk(store, OWNER, project, 'And the door')
    (job,) = floor.take(store, 'box')
    assert 'Hello' in job['prompt'] and spoken.SAYS['restarted'] not in job['prompt']


def test_an_answer_is_told_to_the_next_as_the_question_of_that_session(store: Store, project: str) -> None:
    an_older_job(store, project, 'You asked: Which colour?\nThe owner answers: Red', 'waiting')
    job = store.one("SELECT entries FROM jobs WHERE id = 'old'") or {}
    assert job['entries'][0]['words'] == 'builder T-1 asked: Which colour?\nThe owner answers: Red'


def test_a_session_on_a_schedule_starts_in_a_database_of_before(left: Store) -> None:
    it = Left(left, 'ticket', 'told')
    assert schedule.every(left, OWNER, it.project) == {'lines': [], 'a_week': 0}
    docs.save(left, OWNER, it.project, 'roles/docs-check', 'Look.')
    floor.hello(left, it.box, {**BOX, 'scheduled': True})
    schedule.add(left, OWNER, it.project, {'name': 'Docs check', 'role': 'docs-check'})
    left.run('UPDATE schedule SET due = ?', now() - 1)
    (id,) = schedule.start(left)
    assert 'Look.' in next(job for job in floor.take(left, it.box) if job['session'] == id)['role_text']
    floor.end(left, id, 'ended')
    assert len(schedule.every(left, OWNER, it.project)['lines']) == 1
