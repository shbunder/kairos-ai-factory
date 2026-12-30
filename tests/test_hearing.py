"""The table of hearing.py, whole: each state words can be in, with each thing that can happen to them.

First as the hub keeps it, with a machine played by the test. Then with a runner and programs that run."""

import contextlib
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, until

from kairos import asks, hearing, projects, spoken, tickets, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.runner import session as session_module
from kairos.runner.agents import Heard, Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.run import Runner
from kairos.store import Row, Store
from kairos.who import KAIROS, OWNER, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
WORDS = 'Paint it red'


class Case:
    """One session, the orchestrator's or a ticket's, and the words on their way to it: those it starts with,
    or a message while it is there."""

    def __init__(self, store: Store, who: str, kind: str) -> None:
        self.store, self.who, self.kind = store, who, kind
        floor_sessions.hello(store, 'box', BOX)
        if who == 'ticket':
            tickets_write.add(store, OWNER, 'thing', 'Something', key='T-1')
        self.id = self.begin(WORDS if kind == 'start' else 'Hello')
        if kind == 'say':
            self.does()
            self.sign()
            self.talk(WORDS)

    def begin(self, words: str) -> str:
        if self.who == 'lead':
            floor_orchestrator.talk(self.store, OWNER, 'thing', words)
            return (floor_orchestrator.orchestrator(self.store, 'thing') or {})['id']
        return floor_sessions.start(self.store, OWNER, 'thing', 'T-1', words=words)['id']

    def talk(self, words: str) -> None:
        floor_orchestrator.say(self.store, OWNER, self.id, words)

    def takes(self) -> list[Row]:
        return floor_jobs.take(self.store, 'box')

    def does(self) -> list[Row]:
        jobs = self.takes()
        for job in jobs:
            floor_sessions.heard(self.store, 'box', job['session'], {'state': 'working', 'took': []})
            floor_jobs.finished(self.store, 'box', job['id'])
        return jobs

    def sign(self) -> None:
        """The agent did something after all it was given."""
        given = [job['id'] for job in hearing.of_session(self.store, self.id)]
        floor_sessions.heard(
            self.store, 'box', self.id, {'lines': [{'kind': 'tool', 'text': 'x'}], 'took': given}
        )

    @property
    def job(self) -> Row:
        return hearing.of_session(self.store, self.id)[-1]

    def told(self, jobs: list[Row], id: str) -> str:
        """How the words stand in what this session is given: as new, as maybe told before, or not."""
        words = [job for job in jobs if job['session'] == id and job['kind'] != 'stop']
        found = {self._how(job.get('prompt') or job['text']) for job in words}
        found.discard('')
        assert len(found) < 2
        return found.pop() if found else ''

    def _how(self, text: str) -> str:
        if self.who == 'lead':
            parts = [part for part in text.partition(spoken.OWNERS)[2].split('\n\n[') if WORDS in part]
            new = [part for part in parts if '] Earlier.' not in part]
            assert len(new) < 2 and len(parts) < 2
            return '' if not new else 'maybe' if '] Maybe told before.' in new[0] else 'new'
        before, there, _ = text.partition(WORDS)
        assert text.count(WORDS) < 2
        marks = (shared.TOLD_AGAIN, shared.MAYBE_HEARD, shared.UNHEARD)
        last = max(marks, key=before.rfind)
        return '' if not there else 'maybe' if last in before and last != shared.UNHEARD else 'new'


# The states, as a machine brings them about


def waits(case: Case) -> None:
    pass


def taken(case: Case) -> None:
    case.takes()


def passed_on(case: Case) -> None:
    case.does()


def again(case: Case) -> None:
    case.takes()
    floor_sessions.hello(case.store, 'box', BOX)


def again_taken(case: Case) -> None:
    again(case)
    case.takes()


def again_passed_on(case: Case) -> None:
    again(case)
    case.does()


def heard(case: Case) -> None:
    case.does()
    case.sign()


def heard_not_reported(case: Case) -> None:
    """The report that the job is done got lost."""
    case.takes()
    case.sign()


def missed(case: Case) -> None:
    """Its machine could not give it, so that session failed."""
    case.takes()
    job_fails(case)


def maybe(case: Case) -> None:
    case.does()
    dies(case)


# What can happen


def nothing(case: Case) -> None:
    pass


def stop(case: Case) -> None:
    floor_sessions.stop(case.store, OWNER, case.id)


def restart(case: Case) -> None:
    floor_sessions.hello(case.store, 'box', BOX)


def stop_restart(case: Case) -> None:
    stop(case)
    restart(case)


def restart_stop(case: Case) -> None:
    restart(case)
    stop(case)


def dies(case: Case) -> None:
    floor_sessions.heard(case.store, 'box', case.id, {'state': 'failed', 'waiting': 'exit 1', 'took': []})


def job_fails(case: Case) -> None:
    for job in hearing.of_session(case.store, case.id, hearing.IN_HAND):
        floor_jobs.finished(case.store, 'box', job['id'], 'no network')


def stop_then_job_fails(case: Case) -> None:
    """Stop while its program is being opened: it gets no key any more."""
    stop(case)
    job_fails(case)


def job_lost(case: Case) -> None:
    """The answer of the hub to the machine got lost, so it asks again."""
    case.store.run('UPDATE jobs SET taken = taken - ?', floor_jobs.AGAIN + 30)


def machine_leaves(case: Case) -> None:
    floor_sessions.leave(case.store, 'box')


def not_started(case: Case) -> None:
    """The runner is over before a program of the job would start, and says so: nobody was given the words."""
    for job in hearing.of_session(case.store, case.id, hearing.IN_HAND):
        floor_jobs.finished(case.store, 'box', job['id'], left=job['taken'])


# What the same session is told after it, and what the next one is told once that session is over.
SAME = ('new', 'maybe')  # it gets them now; without a sign of it, the next one hears that this may be so
MARKED = ('maybe', 'maybe')
NEW, MAYBE, NOTHING = ('', 'new'), ('', 'maybe'), ('', '')
TABLE: dict[Callable[[Case], None], dict[Callable[[Case], None], tuple[str, str]]] = {
    waits: {
        nothing: SAME, stop: NEW, restart: SAME, stop_restart: NEW, restart_stop: NEW, dies: NEW,
        job_fails: SAME, stop_then_job_fails: NEW, job_lost: SAME, machine_leaves: NEW, not_started: SAME,
    },
    taken: {
        nothing: MAYBE, stop: MAYBE, restart: MARKED, stop_restart: MAYBE, restart_stop: MAYBE, dies: MAYBE,
        job_fails: NEW, stop_then_job_fails: NEW, job_lost: SAME, machine_leaves: MAYBE, not_started: SAME,
    },
    passed_on: {
        nothing: MAYBE, stop: MAYBE, restart: MARKED, stop_restart: MAYBE, restart_stop: MAYBE, dies: MAYBE,
        job_fails: MAYBE, stop_then_job_fails: MAYBE, job_lost: MAYBE, machine_leaves: MAYBE,
        not_started: MAYBE,
    },
    again: {
        nothing: MARKED, stop: MAYBE, restart: MARKED, stop_restart: MAYBE, restart_stop: MAYBE, dies: MAYBE,
        job_fails: MARKED, stop_then_job_fails: MAYBE, job_lost: MARKED, machine_leaves: MAYBE,
        not_started: MARKED,
    },
    again_taken: {
        nothing: MAYBE, stop: MAYBE, restart: MARKED, stop_restart: MAYBE, restart_stop: MAYBE, dies: MAYBE,
        job_fails: MAYBE, stop_then_job_fails: MAYBE, job_lost: MARKED, machine_leaves: MAYBE,
        not_started: MARKED,
    },
    again_passed_on: {
        nothing: MAYBE, stop: MAYBE, restart: MARKED, stop_restart: MAYBE, restart_stop: MAYBE, dies: MAYBE,
        job_fails: MAYBE, stop_then_job_fails: MAYBE, job_lost: MAYBE, machine_leaves: MAYBE,
        not_started: MAYBE,
    },
    heard: {
        nothing: NOTHING, stop: NOTHING, restart: NOTHING, stop_restart: NOTHING, restart_stop: NOTHING,
        dies: NOTHING, job_fails: NOTHING, stop_then_job_fails: NOTHING, job_lost: NOTHING,
        machine_leaves: NOTHING, not_started: NOTHING,
    },
    heard_not_reported: {
        nothing: NOTHING, stop: NOTHING, restart: NOTHING, stop_restart: NOTHING, restart_stop: NOTHING,
        dies: NOTHING, job_fails: NOTHING, stop_then_job_fails: NOTHING, job_lost: NOTHING,
        machine_leaves: NOTHING, not_started: NOTHING,
    },
    missed: {
        nothing: NEW, stop: NEW, restart: NEW, stop_restart: NEW, restart_stop: NEW, dies: NEW,
        job_fails: NEW, stop_then_job_fails: NEW, job_lost: NEW, machine_leaves: NEW, not_started: NEW,
    },
    maybe: {
        nothing: MAYBE, stop: MAYBE, restart: MAYBE, stop_restart: MAYBE, restart_stop: MAYBE, dies: MAYBE,
        job_fails: MAYBE, stop_then_job_fails: MAYBE, job_lost: MAYBE, machine_leaves: MAYBE,
        not_started: MAYBE,
    },
}  # fmt: skip


@pytest.mark.parametrize('who', ['lead', 'ticket'])
@pytest.mark.parametrize('kind', ['start', 'say'])
@pytest.mark.parametrize(
    ('state', 'event'),
    [(state, event) for state, row in TABLE.items() for event in row],
    ids=lambda one: one.__name__,
)
def test_each_state_with_each_event(
    store: Store,
    project: str,
    who: str,
    kind: str,
    state: Callable[[Case], None],
    event: Callable[[Case], None],
) -> None:
    case = Case(store, who, kind)
    state(case)
    event(case)
    same, next_one = TABLE[state][event]
    jobs = case.does()
    assert case.told(jobs, case.id) == same
    if 'stop' in event.__name__:  # it is opened for nothing more
        assert {job['kind'] for job in jobs} <= {'stop'}
    floor_sessions.end(store, case.id, 'ended')
    fresh = case.begin('And the door')
    jobs = case.does()
    assert case.told(jobs, fresh) == next_one and case.told(jobs, case.id) == ''
    # That one took them, or there was nothing to take: nobody after it is told.
    case.id = fresh
    case.sign()
    floor_sessions.end(store, fresh, 'ended')
    after = case.begin('The last')
    assert case.told(case.does(), after) == ''


def test_the_table_knows_every_state_and_event() -> None:
    assert len({frozenset(row) for row in TABLE.values()}) == 1
    named = {state for row in hearing.WORDS.values() for pair in row.items() for state in pair}
    assert named == set(hearing.STATES)


def test_a_stop_the_runner_leaves_is_offered_again(store: Store, project: str) -> None:
    """A job that is no words: a runner over before it starts it says so, and it waits for the next runner."""
    case = Case(store, 'ticket', 'start')
    case.takes()
    floor_sessions.stop(store, OWNER, case.id)
    (stop,) = [job for job in case.takes() if job['kind'] == 'stop']
    floor_jobs.finished(store, 'box', stop['id'], left=stop['taken'])
    assert [job['id'] for job in case.takes() if job['kind'] == 'stop'] == [stop['id']]


def test_a_leave_of_an_earlier_take_changes_nothing(store: Store, project: str) -> None:
    """The runner that took a job before a restart leaves it late: the job is taken again since, and that take
    stands. Else the words would be offered to a second runner while the first has them."""
    case = Case(store, 'ticket', 'start')
    (first,) = case.takes()
    floor_sessions.hello(store, 'box', BOX)  # the restart: the job is offered again, with the note
    (second,) = case.takes()
    floor_jobs.finished(store, 'box', first['id'], left=first['taken'])
    assert hearing.of_session(store, case.id, [hearing.RETAKEN])[0]['id'] == second['id']
    floor_jobs.finished(store, 'box', second['id'])
    assert hearing.of_session(store, case.id, [hearing.GIVEN])[0]['id'] == second['id']


def test_only_the_table_changes_the_state_of_a_job() -> None:
    source = Path(hearing.__file__).parent
    writes = re.compile(r"""set\('jobs'[^)]*\}[^)]*state=|UPDATE jobs SET[^"']*state""")
    found = [file.name for file in source.rglob('*.py') for _ in writes.findall(file.read_text())]
    assert found == ['hearing.py']


@pytest.mark.parametrize('who', ['lead', 'ticket'])
def test_words_that_went_along_share_the_fate_of_that_job(store: Store, project: str, who: str) -> None:
    projects.update(store, OWNER, project, settings={'builder_starts_per_ticket': 20})
    case = Case(store, who, 'start')
    floor_sessions.end(store, case.id, 'ended')  # missed: nobody can have heard them
    for given, expected in ((False, 'new'), (False, 'new'), (True, 'new'), (True, 'maybe'), (False, 'maybe')):
        case.id = case.begin('Next')
        jobs = case.does() if given else case.takes()
        assert case.told(jobs, case.id) == expected
        if not given:  # this one never gets them either
            job_fails(case)
        floor_sessions.end(store, case.id, 'ended')
    case.id = case.begin('Next')
    assert case.told(case.does(), case.id) == 'maybe'
    case.sign()
    floor_sessions.end(store, case.id, 'ended')
    fresh = case.begin('Next')
    assert case.told(case.does(), fresh) == ''


def test_words_for_one_ticket_are_not_told_on_another(store: Store, project: str) -> None:
    case = Case(store, 'ticket', 'start')
    floor_sessions.end(store, case.id, 'ended')  # missed: they are for the next one on T-1
    tickets_write.add(store, OWNER, project, 'Something else', key='T-2')
    other = floor_sessions.start(store, OWNER, project, 'T-2', words='Next')['id']
    assert case.told(case.does(), other) == ''
    fresh = case.begin('Next')
    assert case.told(case.does(), fresh) == 'new'


def test_what_is_marked_stands_in_the_order_it_was_said(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'start')
    case.does()
    case.talk('No, blue')
    stop(case)
    case.does()
    floor_sessions.end(store, case.id, 'ended')
    case.begin('And the door')
    (job,) = case.takes()
    above, _, owners = job['prompt'].partition(spoken.OWNERS)
    assert f'Kairos | {spoken.SAYS["maybe"]}\n' in above and '| maybe told before' in above
    assert [part.split('.')[0] for part in owners.split('\n\n') if part.startswith('[')] == [
        '[1] Maybe told before', '[2] New', '[3] New',
    ]  # fmt: skip
    assert owners.index(WORDS) < owners.index('No, blue') < owners.index('And the door')
    assert spoken.MAYBE in spoken.RULE


def test_that_the_machine_restarted_is_no_news_to_the_next(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'say')
    case.does()
    restart(case)
    assert spoken.SAYS['restarted'] in case.does()[-1]['text']
    floor_sessions.end(store, case.id, 'ended')
    case.begin('And the door')
    (job,) = case.takes()
    assert spoken.SAYS['restarted'] not in job['prompt'] and 'Hello' in job['prompt']


def test_a_job_offered_twice_is_the_same_job(store: Store, project: str) -> None:
    """Its machine does it once. What was said meanwhile would be lost in the second copy."""
    old = Case(store, 'ticket', 'start')
    old.does()
    old.sign()
    floor_sessions.end(store, old.id, 'ended')
    case = Case.__new__(Case)
    case.store, case.who, case.id = store, 'ticket', old.begin('Next')
    (first,) = case.takes()
    shared._job(store, 'box', 'kept', old.id, {}, hearing.said([WORDS]), hearing.MISSED)
    job_lost(case)
    assert [job['id'] for job in case.takes()] == [first['id']]  # the same job, taken again
    floor_sessions.end(store, case.id, 'ended')
    fresh = case.begin('The last')
    assert case.told(case.takes(), fresh) == 'new'


def test_what_a_session_elsewhere_was_given_is_not_in_doubt_after_a_restart(
    store: Store, project: str
) -> None:
    """What follows it there goes on, so it is not told again."""
    case = Case(store, 'ticket', 'say')
    case.does()
    store.run('UPDATE sessions SET away = 1')
    restart(case)
    assert case.job['state'] == hearing.GIVEN and [job['kind'] for job in case.takes()] == ['look']


def test_late_news_of_a_job_does_not_take_it_from_the_new_runner(store: Store, project: str) -> None:
    case = Case(store, 'ticket', 'say')
    (job,) = case.takes()
    restart(case)
    floor_jobs.finished(store, 'box', job['id'])
    assert case.told(case.takes(), case.id) == 'maybe'


def test_after_a_stop_that_failed_the_session_still_gets_what_waited(store: Store, project: str) -> None:
    case = Case(store, 'ticket', 'say')
    stop(case)
    (job,) = case.takes()
    floor_jobs.finished(store, 'box', job['id'], 'it would not')
    assert case.told(case.takes(), case.id) == 'new'


def test_a_runner_that_does_not_know_what_was_read_leaves_it_in_doubt(store: Store, project: str) -> None:
    """Its turn may have been one that the agent began by itself."""
    case = Case(store, 'ticket', 'start')
    (job,) = case.does()
    floor_sessions.heard(store, 'box', case.id, {'state': 'idle', 'given': [job['id']]})
    assert case.job['state'] == hearing.MAYBE
    fresh = case.begin('And the door')
    assert case.told(case.does(), fresh) == 'maybe'


def test_one_that_was_given_its_words_and_said_nothing_hears_of_a_restart(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'start')
    (job,) = case.takes()
    floor_jobs.finished(store, 'box', job['id'])
    assert shared.session(store, case.id)['state'] == 'queued'
    restart(case)
    assert case.told(case.does(), case.id) == 'maybe'


def test_an_answer_nobody_waits_for_is_settled_at_once(store: Store, project: str) -> None:
    one = asks.add(store, KAIROS, project, 'This project is full.', says='day_full')
    asks.answer(store, OWNER, one['id'], 'Seen')
    floor_orchestrator.tell_answers(store)
    assert asks.get(store, one['id'])['told'] == 1 and store.all('SELECT 1 FROM jobs') == []


# Never two orchestrators


def test_one_that_comes_back_is_not_opened_beside_the_fresh_one(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'say')
    key = floor_sessions.new_key(store, 'box', case.id)
    case.takes()
    stop(case)
    store.run('UPDATE machines SET seen = 0')
    floor_sessions.hello(store, 'mac', BOX)
    floor_orchestrator.talk(store, OWNER, project, 'And the door')
    (job,) = floor_jobs.take(store, 'mac')
    assert case.told([job], job['session']) == 'maybe'
    assert shared.session(store, case.id)['state'] == 'ended' and who_has(store, key) is None
    floor_sessions.hello(store, 'box', BOX)
    assert [(job['kind'], job['session']) for job in floor_jobs.take(store, 'box')] == [('stop', case.id)]


def test_a_machine_that_asks_for_work_is_on(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'start')
    case.does()
    case.sign()
    stop(case)
    floor_orchestrator.talk(store, OWNER, project, 'And the door')
    store.run('UPDATE machines SET seen = seen - 90')
    assert [job['kind'] for job in floor_jobs.take(store, 'box')] == ['stop']
    assert floor_jobs.take(store, 'box') == []


def test_a_stop_that_was_done_makes_way_also_when_that_news_got_lost(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'start')
    case.does()
    stop(case)
    floor_orchestrator.talk(store, OWNER, project, 'And the door')
    assert [job['kind'] for job in case.does()] == ['stop']
    assert [job['kind'] for job in case.does()] == ['start']


def test_a_stop_that_was_done_frees_the_ticket_also_when_that_news_got_lost(
    store: Store, project: str
) -> None:
    case = Case(store, 'ticket', 'start')
    case.does()
    key = floor_sessions.new_key(store, 'box', case.id)
    stop(case)
    assert tickets.get(store, project, 'T-1')['session'] == case.id  # no machine stopped it yet
    assert [job['kind'] for job in case.does()] == ['stop']
    assert shared.session(store, case.id)['state'] == 'ended' and who_has(store, key) is None
    assert tickets.get(store, project, 'T-1')['session'] is None
    fresh = case.begin('And the door')
    assert case.told(case.does(), fresh) == 'maybe'


def test_an_old_stop_does_not_end_one_that_was_woken_up_since(store: Store, project: str) -> None:
    """The news that it was done got lost, so the machine is offered it again and tells it late."""
    case = Case(store, 'ticket', 'start')
    case.does()
    stop(case)
    (job,) = case.takes()
    floor_sessions.heard(store, 'box', case.id, {'state': 'ended'})
    case.talk('Go on')
    floor_jobs.finished(store, 'box', job['id'])
    assert shared.session(store, case.id)['state'] == 'starting'
    assert tickets.get(store, project, 'T-1')['session'] == case.id


def test_an_old_stop_does_not_end_one_that_is_at_work_again_and_about_to_be_stopped(
    store: Store, project: str
) -> None:
    case = Case(store, 'ticket', 'start')
    case.does()
    stop(case)
    (old,) = case.takes()
    floor_sessions.heard(store, 'box', case.id, {'state': 'ended'})
    case.talk('Go on')
    case.does()
    stop(case)
    floor_jobs.finished(store, 'box', old['id'])
    assert shared.session(store, case.id)['state'] == 'working'  # its program runs: no machine took that stop
    assert tickets.get(store, project, 'T-1')['session'] == case.id
    assert [job['kind'] for job in case.does()] == ['stop']  # and this one is about the program that runs
    assert shared.session(store, case.id)['state'] == 'ended'
    assert tickets.get(store, project, 'T-1')['session'] is None


def test_an_old_stop_does_not_end_one_that_goes_on_after_the_newest_stop_failed(
    store: Store, project: str
) -> None:
    case = Case(store, 'ticket', 'start')
    case.does()
    case.talk('And the door')  # no machine took this yet
    stop(case)
    (old,) = case.takes()
    stop(case)
    (new,) = case.takes()
    floor_jobs.finished(store, 'box', new['id'], 'no such program')
    assert [job['kind'] for job in case.does()] == ['say']
    floor_jobs.finished(store, 'box', old['id'])
    assert shared.session(store, case.id)['state'] == 'working'
    assert tickets.get(store, project, 'T-1')['session'] == case.id


def test_no_key_for_one_that_is_being_stopped(store: Store, project: str) -> None:
    case = Case(store, 'ticket', 'start')
    case.takes()
    stop(case)
    with pytest.raises(Refused, match='being stopped'):
        floor_sessions.new_key(store, 'box', case.id)
    job_fails(case)
    assert shared.session(store, case.id)['state'] == 'queued'  # not failed: the stop ends it
    floor_sessions.heard(store, 'box', case.id, {'state': 'ended'})
    assert shared.session(store, case.id)['state'] == 'ended'


def test_stop_of_one_whose_start_a_machine_has_is_sent_to_that_machine(store: Store, project: str) -> None:
    case = Case(store, 'lead', 'start')
    case.takes()
    case.talk('And the door')  # waits, while the machine opens it
    stop(case)
    assert [job['kind'] for job in case.takes()] == ['stop']


class Place:
    """A machine in a few lines: which programs are open there, and which jobs it has in hand."""

    def __init__(self, store: Store, name: str) -> None:
        self.store, self.name, self.on = store, name, True
        self.open: dict[str, list[Row]] = {}  # by session: what its program was given
        self.keys: dict[str, str] = {}
        self.hand: list[Row] = []
        self.given: list[str] = []
        floor_sessions.hello(store, name, {**BOX, 'name': name})

    def take(self) -> None:
        self.hand += floor_jobs.take(self.store, self.name)

    def work(self, how: str) -> None:
        if not self.hand:
            return
        job, error = self.hand.pop(0), ''
        id = job['session']
        if job['kind'] == 'stop':
            self.open.pop(id, None)
            floor_sessions.heard(self.store, self.name, id, {'state': 'ended'})
        else:
            try:
                if how == 'broken':
                    raise Refused('no network')
                if id not in self.open:
                    self.keys[id] = floor_sessions.new_key(self.store, self.name, id)
                    self.open[id] = []
                floor_sessions.heard(self.store, self.name, id, {'state': 'working', 'took': []})
                self.open[id].append(job)
                self.given.append(job.get('prompt') or job['text'])
            except Refused as no:
                error = no.said
        if how != 'lost':
            floor_jobs.finished(self.store, self.name, job['id'], error)

    def sign(self, heard: list[str]) -> None:
        for id, jobs in self.open.items():
            heard += [job.get('prompt') or job['text'] for job in jobs]
            floor_sessions.heard(
                self.store, self.name, id, {'state': 'turn', 'took': [job['id'] for job in jobs]}
            )

    def die(self) -> None:
        for id in list(self.open)[:1]:
            del self.open[id]
            floor_sessions.heard(
                self.store, self.name, id, {'state': 'failed', 'waiting': 'exit 1', 'took': []}
            )

    def restart(self) -> None:
        self.open, self.hand, self.on = {}, [], True
        floor_sessions.hello(self.store, self.name, {**BOX, 'name': self.name})

    def off(self) -> None:
        self.on = False
        self.store.run('UPDATE machines SET seen = 0 WHERE id = ?', self.name)


class Days:
    """Two machines and an owner, and whatever may happen between them."""

    def __init__(self, store: Store, seed: int) -> None:
        self.store, self.dice = store, random.Random(seed)  # noqa: S311 - no secret
        self.places = [Place(store, 'box'), Place(store, 'mac')]
        self.said: list[str] = []
        self.heard: list[str] = []

    def talk(self) -> None:
        word = f'<word {len(self.said)}>'
        try:
            floor_orchestrator.talk(self.store, OWNER, 'thing', word)
        except Refused:
            assert not any(place.on for place in self.places)
        else:
            self.said.append(word)

    def stop(self) -> None:
        if one := floor_orchestrator.orchestrator(self.store, 'thing'):
            floor_sessions.stop(self.store, OWNER, one['id'])

    def hub_restarts(self) -> None:
        """The machines go on, and call the new one."""
        self.store.close()
        self.store = Store(self.store.folder)
        for place in self.places:
            place.store = self.store

    def move(self) -> None:
        place = self.dice.choice(self.places)
        moves = ['take'] * 4 + ['well'] * 4 + ['broken', 'lost', 'sign', 'sign', 'die', 'restart', 'off']
        what = self.dice.choice(moves) if place.on else 'restart'
        if what in ('well', 'broken', 'lost'):
            place.work(what)
        elif what == 'sign':
            place.sign(self.heard)
        else:
            getattr(place, what)()

    def one_at_work(self) -> None:
        """One that has a key can do something. Nobody can look on a machine that is off, so there only that
        counts."""
        able = [id for place in self.places for id in place.open if who_has(self.store, place.keys[id])]
        assert len(able) < 2
        assert len([id for place in self.places if place.on for id in place.open]) < 2

    def all_goes_well(self) -> None:
        for place in self.places:
            place.restart()
        self.talk()
        for _ in range(6):
            for place in self.places:
                place.take()
                while place.hand:
                    place.work('well')
                place.sign(self.heard)
                self.one_at_work()


@pytest.mark.parametrize('seed', range(40))
def test_whatever_happens_nothing_is_lost_and_there_is_one_orchestrator(
    store: Store, project: str, seed: int
) -> None:
    projects.update(store, OWNER, project, settings={'sessions_per_day': 10000})
    days = Days(store, seed)
    for _ in range(150):
        days.dice.choice([days.talk, days.stop, *[days.move] * 4])()
        if days.dice.random() < 0.05:
            days.hub_restarts()
        days.one_at_work()
    days.all_goes_well()

    # Each word was surely heard by somebody.
    def parts(texts: list[str]) -> list[str]:
        return [part for text in texts for part in text.partition(spoken.OWNERS)[2].split('\n\n[')]

    told, given = parts(days.heard), parts([text for place in days.places for text in place.given])
    for word in days.said:
        assert any(word in part and '] Earlier.' not in part for part in told), word
        # And given to no second program without the mark that it may have been told before.
        assert len([part for part in given if word in part and '] New.' in part]) < 2, word
    assert len(days.said) > 5
    ended = (hearing.HEARD, hearing.PASSED)
    left = [job for job in days.store.all('SELECT state, entries FROM jobs') if job['state'] not in ended]
    assert not [job for job in left if any(not item['here'] for item in job['entries'])]
    days.store.close()


class Stops:
    """One ticket and one machine, whose reports get lost, come late and come twice. The machine does as
    runner/run.py: each job once, one after the other, and of one it is offered again it tells what came of
    it."""

    def __init__(self, store: Store, seed: int) -> None:
        self.store, self.dice = store, random.Random(seed)  # noqa: S311 - no secret
        self.ids: list[str] = []
        self.open: set[str] = set()  # whose program runs
        self.hand: list[Row] = []
        self.came: dict[str, str | None] = {}  # of each job; None while it is in hand
        self.sent: list[tuple[str, str]] = []  # reports of jobs: each may arrive later, or once more
        self.good = False  # nothing gets lost any more
        floor_sessions.hello(store, 'box', BOX)
        tickets_write.add(store, OWNER, 'thing', 'Something', key='T-1')

    def chance(self, of: float) -> bool:
        return not self.good and self.dice.random() < of

    # The owner

    def start(self) -> None:
        if tickets.get(self.store, 'thing', 'T-1')['session'] is None:
            self.ids.append(floor_sessions.start(self.store, OWNER, 'thing', 'T-1')['id'])

    def say(self) -> None:
        if self.ids:
            with contextlib.suppress(Refused):  # it is being stopped, or another has the ticket
                floor_orchestrator.say(self.store, OWNER, self.dice.choice(self.ids[-2:]), 'Go on')

    def stop(self) -> None:
        if self.ids:
            floor_sessions.stop(self.store, OWNER, self.ids[-1])

    # The machine

    def take(self) -> None:
        for job in floor_jobs.take(self.store, 'box'):
            if job['id'] not in self.came:
                self.came[job['id']] = None
                self.hand.append(job)
            elif self.came[job['id']] is not None:
                self.report(job['id'])

    def report(self, job: str) -> None:
        self.sent.append((job, self.came[job] or ''))
        # That words could not be given arrives at once: what it does when it is late is not about a stop.
        if self.came[job] or not self.chance(0.4):
            floor_jobs.finished(self.store, 'box', *self.sent[-1])

    def late(self) -> None:
        if self.sent:
            floor_jobs.finished(self.store, 'box', *self.dice.choice(self.sent[-5:]))

    def tell(self, id: str, state: str) -> str:
        return '' if self.chance(0.4) else floor_sessions.heard(self.store, 'box', id, {'state': state})

    def work(self) -> None:
        if not self.hand:
            return
        job, error = self.hand.pop(0), ''
        id = job['session']
        if job['kind'] == 'stop':
            self.open.discard(id)
            if self.tell(id, 'ended') and self.chance(0.3):  # the answer got lost, so it tells it again
                self.dice.choice([self.say, self.stop, self.start])()
                self.tell(id, 'ended')
        else:
            try:
                if id not in self.open:
                    if self.chance(0.1):
                        raise Refused('no network')
                    floor_sessions.new_key(self.store, 'box', id)
                    self.tell(id, 'starting')
                if self.tell(id, 'working') in shared.OVER:
                    raise Refused('It is over.')
                self.open.add(id)
            except Refused as no:
                error = no.said
        self.came[job['id']] = error
        self.report(job['id'])

    def turn(self) -> None:
        for id in list(self.open):
            if floor_sessions.heard(self.store, 'box', id, {'state': 'turn'}) == 'closing':
                self.open.discard(id)
                floor_sessions.heard(self.store, 'box', id, {'state': 'idle'})

    def time_passes(self) -> None:
        self.store.run('UPDATE jobs SET taken = taken - ?', floor_jobs.AGAIN + 30)

    def restart(self) -> None:
        self.open, self.hand, self.came = set(), [], {}
        floor_sessions.hello(self.store, 'box', BOX)

    # What must hold

    def check(self) -> None:
        has = tickets.get(self.store, 'thing', 'T-1')['session']
        for id in self.ids:
            over = shared.session(self.store, id)['state'] in shared.OVER
            assert not (over and id in self.open), 'its program runs, and it is called over'
            assert over == (has != id), 'it has its ticket as long as it is not over'

    def calms_down(self) -> None:
        self.good = True
        for _ in range(6):
            self.time_passes()
            self.take()
            while self.hand:
                self.work()
        self.good = False
        self.check()
        at_work = {id for id in self.ids if shared.session(self.store, id)['state'] not in shared.OVER}
        assert at_work == self.open, 'one whose program is gone is over, and its ticket is free'


@pytest.mark.parametrize('seed', range(40))
def test_whatever_gets_lost_around_a_stop_a_session_is_over_when_its_program_is(
    store: Store, project: str, seed: int
) -> None:
    limits = {'sessions_per_day': 10000, 'builder_starts_per_ticket': 10000}
    projects.update(store, OWNER, project, settings=limits)
    days = Stops(store, seed)
    often = [days.start, days.say, days.stop, days.late, days.time_passes, days.take, days.work]
    seldom = [days.turn, days.restart, days.calms_down]
    for _ in range(150):
        days.dice.choices([*often, *seldom], [1, 4, 3, 6, 1, 8, 8, 0.2, 0.2, 0.5])[0]()
        days.check()
    days.calms_down()


# With a machine that really runs


def begin(it: Floor, words: str) -> str:
    floor_orchestrator.talk(it.store, OWNER, 'thing', words)
    return (floor_orchestrator.orchestrator(it.store, 'thing') or {})['id']


def owners(it: Floor, id: str) -> str:
    """What the stand-in says it heard of the owner."""
    return '\n'.join(it.lines(id)).partition(f'\n{spoken.OWNERS}\n')[2]


@pytest.mark.parametrize('moment', ['before its key', 'with its key'])
def test_stop_while_its_program_is_being_opened(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    it = go()
    opening: list[str] = []
    open_, post = Runner._open, Runner.post

    def slow() -> None:
        if not opening:
            opening.append('now')
            until(lambda: len(opening) > 1)

    def slow_open(self: Runner, job: Row, first: str = '') -> session_module.Running:
        if moment == 'before its key':
            slow()
        return open_(self, job, first)

    def slow_post(self: Runner, path: str, told: Row, **more: object) -> object:
        if path.startswith('jobs/') and told['error']:
            time.sleep(0.5)  # the stop that comes after it waits for this
        answer = post(self, path, told, **more)
        if path.endswith('/key') and moment == 'with its key':
            slow()
        return answer

    monkeypatch.setattr(Runner, '_open', slow_open)
    monkeypatch.setattr(Runner, 'post', slow_post)
    old = begin(it, WORDS)
    until(lambda: opening)
    floor_sessions.stop(it.store, OWNER, old)
    fresh = begin(it, 'And the door')
    opening.append('go on')
    it.reaches(fresh, 'idle')
    heard = owners(it, fresh)
    if moment == 'before its key':
        assert f'[1] New. The owner wrote to you:\n{WORDS}' in heard and len(it.started()) == 1
    else:  # it may have read them just before it was killed, or had said so already
        assert WORDS in owners(it, old) or f'Maybe told before. The owner wrote to you:\n{WORDS}' in heard
    assert '] New. The owner wrote to you:\nAnd the door' in heard
    assert it.session(old)['state'] == 'ended' and list(it.runner.running) == [fresh]


def test_a_runner_that_stops_while_it_hands_over_words_fails_nothing(
    go: Callable[..., Floor], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next one is offered them again."""
    it, gives = go(), session_module.Running.say
    said: list[bool] = []

    def cut_off(self: session_module.Running, text: str, job: str = '') -> bool:
        if not said:
            it.runner.over.set()
            until(lambda: self._process.poll() is not None)
        said.append(gives(self, text, job))
        return said[-1]

    monkeypatch.setattr(session_module.Running, 'say', cut_off)
    id = begin(it, WORDS)
    until(lambda: said and not it.runner._turns[id].locked())
    (job,) = hearing.of_session(it.store, id)
    assert (said, job['state'], it.session(id)['state']) == ([False], hearing.TAKEN, 'starting')
    it = go()
    # In one process the old runner's open question may still take it. Then it is offered after a while.
    until(lambda: hearing.of_session(it.store, id, [hearing.RETAKEN]) or it.session(id)['state'] == 'idle')
    it.store.run('UPDATE jobs SET taken = taken - ?', floor_jobs.AGAIN + 30)
    it.store.tell('', 'jobs')
    it.reaches(id, 'idle')
    assert re_told(owners(it, id), WORDS)


def test_a_program_that_dies_at_its_start_heard_nothing(go: Callable[..., Floor], tmp_path: Path) -> None:
    it = go()
    program = tmp_path / 'bin' / 'claude'
    good = program.read_text()
    program.write_text('#!/bin/sh\necho "no such model" >&2\nexit 1\n')
    old = begin(it, WORDS)
    assert 'no such model' in it.reaches(old, 'failed')['waiting']
    program.write_text(good)
    fresh = begin(it, 'And the door')
    it.reaches(fresh, 'idle')
    assert re_told(owners(it, fresh), WORDS)
    assert it.store.all("SELECT 1 FROM jobs WHERE state NOT IN ('heard', 'passed') AND entries != '[]'") == []


def re_told(heard: str, words: str) -> bool:
    return any(f'] {how}. The owner wrote to you:\n{words}' in heard for how in ('New', 'Maybe told before'))


def test_a_program_that_a_killed_runner_left_is_gone_before_the_next_one_begins(
    go: Callable[..., Floor], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notes = tmp_path / 'kairos' / 'sessions' / 'abcd-1234'
    notes.mkdir(parents=True)
    script = 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN);'
    script += "print('up', flush=True); time.sleep(99)"
    left = subprocess.Popen(
        [sys.executable, '-c', script, notes.name], start_new_session=True, stdout=subprocess.PIPE
    )
    assert left.stdout and left.stdout.readline()
    other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(99)'], start_new_session=True)
    monkeypatch.setattr(session_module, 'PATIENCE', 0.5)
    (notes / 'program').write_text(str(left.pid))
    (notes / 'begun').write_text('{"agent": "claude-code", "folder": "x", "first": ""}')
    another = notes.with_name('efgh-5678')
    another.mkdir()
    (another / 'program').write_text(str(other.pid))  # the number is of another program by now
    try:
        go()
        assert left.wait(5) == -signal.SIGKILL and other.poll() is None
        assert not list(notes.parent.glob('*/program'))
    finally:
        for one in (left, other):
            if one.poll() is None:
                os.killpg(one.pid, signal.SIGKILL)
            one.wait()


@pytest.mark.parametrize('when', ['before', 'after'])
def test_a_program_that_removes_its_own_note_just_now_is_no_trouble(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """Before the runner that begins anew read the note, or after."""
    note = tmp_path / 'program'
    if when == 'after':
        note.write_text('123456')

    def gone(*_: str) -> str:
        note.unlink(missing_ok=True)
        return ''

    monkeypatch.setattr(session_module, 'ask', gone)
    assert session_module.end_left_behind(tmp_path) == (when == 'after') and not note.exists()


class Says:
    """A stand-in agent that does what the words of each message say, so a test says what it shows when."""

    program = 'import sys\nfor line in sys.stdin:\n id, words = line.split()\n'
    program += ' for word in words.split("+"): print(word, id, flush=True)'

    def command(self, order: object) -> list[str]:
        return [sys.executable, '-c', self.program]

    def environment(self, order: object) -> dict[str, str]:
        return {}

    def message(self, text: str, id: str) -> str:
        return f'{id} {text}'

    def beside(self, order: object) -> Callable[[], list[str]]:
        return list

    def read(self, line: str) -> Heard:
        word, id = line.split()
        kinds = {
            'nothing': Heard(),
            'read': Heard(read=[id]),
            'trouble': Heard(lines=[{'kind': 'trouble', 'text': 'x'}]),
            'did': Heard(lines=[{'kind': 'tool', 'text': 'x'}], took=True),
            'done': Heard(turn_over=True, took=True),
            'own': Heard(turn_over=True, took=True, own=True),
            'wrong': Heard(turn_over=True, lines=[{'kind': 'trouble', 'text': 'x'}]),
        }
        return kinds[word]

    def clear(self, session: str) -> None: ...

    def away(self, order: object) -> bool:
        return False


class Counts(session_module.Running):
    """One that counts the lines it is done with. `_heard` counts a line as it comes in, before the runner has
    noted what it says: whoever reads the state then may read the one from before it (KAI-400)."""

    done_with = 0

    def _hear(self, line: str) -> None:
        try:
            super()._hear(line)
        finally:
            self.done_with += 1


def says(folder: Path, prints: list[str]) -> tuple[session_module.Running, list[Row]]:
    """It was given these, showed all of it, and the runner is done with all it showed."""
    told: list[Row] = []

    def tell(_: str, news: Row) -> str:
        told.append(news)
        return ''

    order = Order('s', 'n', 'builder', 'text', folder, folder, 'http://127.0.0.1:9', 'k', {}, {})
    running = Counts(Says(), order, tell)  # type: ignore[arg-type]
    shown = 0
    for number, words in enumerate(prints, 1):
        assert running.say(words, str(number))
        shown += len(words.split('+'))
        until(lambda shown=shown: running.done_with == shown)
    return running, told


@pytest.mark.parametrize('closes', [False, True])
@pytest.mark.parametrize(
    ('prints', 'took'),
    [
        (['nothing'], []),
        (['read'], []),  # it may die before it did anything with it
        (['did'], []),
        (['read+trouble'], []),
        (['read+did'], ['1']),
        (['read+wrong'], []),  # the model was never reached
        (['read+done'], ['1']),
        (['done'], []),  # this agent does not tell what it read
        (['read+done', 'did'], ['1']),  # in a turn it began by itself, while this message came in
        (['read+done', 'own'], ['1']),
        (['read+done', 'own+did'], ['1']),
        (['read+done', 'own+read+did'], ['1', '2']),
        (['read+done', 'read+did'], ['1', '2']),
    ],
)
def test_what_is_a_sign_that_the_agent_heard_its_words(
    tmp_path: Path, prints: list[str], took: list[str], closes: bool
) -> None:
    running, told = says(tmp_path, prints)
    running.close() if closes else running.stop()
    running._reader.join(5)
    assert max((news.get('took', []) for news in told), key=len, default=[]) == took
    assert not running.say('done', 'late') and not (tmp_path / 'program').exists()


@pytest.mark.parametrize(
    ('prints', 'over'),
    [
        (['read+done'], True),
        (['done'], True),
        (['wrong'], True),  # before it could read anything
        (['read+done', 'own'], False),  # its own turn: the one of the message is still to come
        (['read+done', 'own+read+done'], True),
        (['nothing', 'done'], False),  # it does not tell whether it took both along
    ],
)
def test_a_turn_is_over_when_no_message_waits_for_one(tmp_path: Path, prints: list[str], over: bool) -> None:
    running, told = says(tmp_path, prints)
    running.stop()
    states = [news['state'] for news in told if 'state' in news]
    assert (states[-1] == 'turn') == over


def test_claude_codes_own_words_are_no_sign_of_the_model() -> None:
    line = '{"type": "assistant", "message": {"model": "%s", "content": [{"type": "text", "text": "x"}]}}'
    assert ClaudeCode().read(line % 'claude-opus').took and not ClaudeCode().read(line % '<synthetic>').took


def test_claude_code_says_which_message_it_read_and_which_turn_is_its_own() -> None:
    claude = ClaudeCode()
    given = json.loads(claude.message('Go', 'one'))
    assert claude.read(json.dumps({**given, 'isReplay': True})).read == ['one']
    assert claude.read(json.dumps(given)).read == []  # such as what a tool answered
    assert claude.read('{"type": "result", "origin": {"kind": "task-notification"}}').own
    assert not claude.read('{"type": "result", "origin": null}').own
