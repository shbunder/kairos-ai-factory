"""Kairos hands out the work: where the owner switched it on, a free place goes to the ticket nearest to
done, one of each project in a round. Every rule on starting still holds, and the orchestrator is woken only
for what needs it."""

import ast
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO, Hub, People
from test_boundaries import call

from kairos import asks, floor, projects, proven, tickets, tickets_claim, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import board as floor_board
from kairos.floor import handout, rules, shared
from kairos.floor import jobs as floor_jobs
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import sessions as floor_sessions
from kairos.hub import _tick
from kairos.store import Row, Store, new_id, now
from kairos.who import KAIROS, OWNER, Who

DAY = 86400.0
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 9}
AGENT = Who('agent', 'a laptop')
SOURCE = Path(floor.__file__).parent.parent  # the package kairos


def box(store: Store, room: int = 9, **more: object) -> None:
    floor_sessions.hello(store, 'box', {**BOX, 'room': room, **more})


def on(store: Store, project: str = 'thing', **more: object) -> None:
    """The owner switches on that Kairos hands out the work. What is there by then is not news."""
    projects.update(store, OWNER, project, settings={'coordinator': True, **more})
    floor_orchestrator.wake(store)


def add(store: Store, key: str, state: str = 'ready', project: str = 'thing', **more: Any) -> None:
    tickets_write.add(store, OWNER, project, f'Work {key}', key=key, state=state, **more)


def why(store: Store, key: str, project: str = 'thing') -> Row | None:
    return next(t for t in floor_board.board(store, OWNER, project) if t['key'] == key)['why']


def sessions(store: Store) -> list[tuple[str, str]]:
    """The ticket and the role of each session, the first one first."""
    return [(row['ticket'], row['role']) for row in store.all('SELECT * FROM sessions ORDER BY rowid')]


def had(store: Store, number: int, key: str | None, project: str = 'thing') -> None:
    """Sessions of before, which are over."""
    for _ in range(number):
        store.add(
            'sessions', id=new_id(), ours=1, ticket=key, role='builder', project=project, machine='box',
            state='ended', started=now(), updated=now(),
        )  # fmt: skip


def at_work(store: Store, project: str = 'thing', machine: str = 'box') -> None:
    """A session that takes a place, on no ticket."""
    store.add(
        'sessions', id=new_id(), ours=1, role='builder', project=project, machine=machine, state='working',
        started=now() - 2 * DAY, updated=now(),
    )  # fmt: skip


def rounds(store: Store, number: int) -> list[str]:
    """What that many rounds start, in the order they start it."""
    return [one for _ in range(number) for one in handout.hand_out(store)]


def told(store: Store, project: str = 'thing') -> list[str]:
    return [m['text'] for m in floor_orchestrator.thread(store, OWNER, project) if m['who'] == 'Kairos']


def answer(store: Store, project: str = 'thing') -> None:
    """The orchestrator did its turn, and was told long enough ago."""
    for job in floor_jobs.take(store, 'box'):
        floor_jobs.finished(store, 'box', job['id'])
    if one := floor_orchestrator.orchestrator(store, project):
        floor_sessions.heard(store, 'box', one['id'], {'state': 'idle'})
    store.run("UPDATE messages SET at = ? WHERE who = 'Kairos'", now() - floor_orchestrator.QUIET - 1)


# 1. Only where the owner switched it on


def test_where_the_owner_did_not_switch_it_on_nothing_starts(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    add(store, 'T-2', 'built')
    assert rounds(store, 3) == []
    assert sessions(store) == [] and store.all('SELECT * FROM jobs') == []
    said = why(store, 'T-1')
    assert said and said['rule'] == 'by_hand' and 'the owner starts it' in said['text']


def test_a_ready_ticket_gets_a_builder_from_kairos_with_a_note_and_a_job_for_the_machine(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    said = why(store, 'T-1')
    assert said and said['rule'] == rules.FREE and 'Kairos starts it when its turn comes' in said['text']
    assert handout.hand_out(store) == ['thing/T-1']
    (one,) = store.all('SELECT * FROM sessions')
    assert (one['ticket'], one['role'], one['state'], one['machine']) == ('T-1', 'builder', 'queued', 'box')
    ticket = tickets.get(store, project, 'T-1')
    assert (ticket['state'], ticket['session'], ticket['branch']) == ('building', one['id'], 'story/T-1')
    notes = [
        (a['kind'], a['by'], a['speaker'], a['text'])
        for a in store.all("SELECT * FROM activity WHERE kind IN ('start', 'move') ORDER BY id")
    ]
    assert notes == [
        ('move', 'Kairos', 'kairos', 'Building'),
        (
            'start',
            'Kairos',
            'kairos',
            'A builder starts. Runs on Box: it is the only one that is on and takes this.',
        ),
    ]
    (job,) = floor_jobs.take(store, 'box')
    assert (job['kind'], job['session']) == ('start', one['id'])
    assert why(store, 'T-1') is None  # somebody works on it


def test_a_built_ticket_gets_a_reviewer(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', 'built')
    on(store)
    assert handout.hand_out(store) == ['thing/T-1']
    assert sessions(store) == [('T-1', 'reviewer')]
    assert tickets.get(store, project, 'T-1')['state'] == 'built'


def test_the_round_of_the_clock_hands_out_the_work(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)

    class Once(threading.Event):
        went = 0

        def wait(self, timeout: float | None = None) -> bool:
            self.went += 1
            return self.went > 1

    _tick(store, Once(), 0)
    assert sessions(store) == [('T-1', 'builder')]
    assert told(store) == []  # and the start is no news that wakes the orchestrator


def test_switched_off_again_nothing_more_starts(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    add(store, 'T-2')
    on(store)
    assert handout.hand_out(store) == ['thing/T-1']
    projects.update(store, OWNER, project, settings={'coordinator': False})
    assert rounds(store, 2) == [] and sessions(store) == [('T-1', 'builder')]


# 2. The nearest to done first


def test_with_one_place_a_built_ticket_starts_before_a_ready_one_whatever_their_priority(
    store: Store, project: str
) -> None:
    box(store, room=1)
    add(store, 'T-1', 'ready', priority=1)
    add(store, 'T-2', 'built', priority=5)
    on(store)
    assert rounds(store, 2) == ['thing/T-2']
    assert sessions(store) == [('T-2', 'reviewer')]
    said = why(store, 'T-1')
    assert said and said['rule'] == 'room'


def test_the_state_furthest_on_goes_first_then_the_priority_then_the_place_on_the_board(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-9', 'ready', priority=2)  # the first on the board of the two with this priority
    add(store, 'T-2', 'ready', priority=2)
    add(store, 'T-3', 'ready', priority=1)
    add(store, 'T-4', 'building', priority=4)  # its session ended without moving it
    add(store, 'T-5', 'built', priority=5)
    add(store, 'T-6', 'built', priority=3)
    add(store, 'T-7', 'idea', priority=1)  # not ready: it never starts
    on(store, at_most={})
    assert rounds(store, 8) == [f'thing/T-{n}' for n in (6, 5, 4, 3, 9, 2)]
    assert sessions(store) == [
        ('T-6', 'reviewer'), ('T-5', 'reviewer'), ('T-4', 'builder'), ('T-3', 'builder'), ('T-9', 'builder'),
        ('T-2', 'builder'),
    ]  # fmt: skip


def test_the_place_on_the_board_counts_after_the_owner_moved_a_ticket_up(store: Store, project: str) -> None:
    box(store)
    for key in ('T-1', 'T-2', 'T-3'):
        add(store, key)
    tickets_write.place(store, OWNER, project, 'T-3', 'T-1')
    on(store)
    assert rounds(store, 3) == ['thing/T-3', 'thing/T-1', 'thing/T-2']


# 3. One ticket of each project in a round, the project with the fewest sessions at work first


def test_one_ticket_of_a_project_starts_in_a_round(store: Store, project: str) -> None:
    box(store)
    for key in ('T-1', 'T-2', 'T-3'):
        add(store, key)
    on(store)
    assert handout.hand_out(store) == ['thing/T-1']
    assert handout.hand_out(store) == ['thing/T-2']
    assert sessions(store) == [('T-1', 'builder'), ('T-2', 'builder')]


def two_projects(store: Store) -> None:
    """`alpha` comes first by its name, `thing` after it. One ready ticket each."""
    projects.create(
        store, OWNER, 'alpha', 'Alpha', 'Does more.', REPO.replace('thing', 'alpha'), {'prefix': 'A'}
    )
    add(store, 'A-1', project='alpha')
    add(store, 'T-1')
    on(store, 'alpha')
    on(store)


def test_each_project_gets_one_in_a_round_while_there_are_places(store: Store, project: str) -> None:
    box(store)
    two_projects(store)
    add(store, 'A-2', project='alpha')
    assert handout.hand_out(store) == ['alpha/A-1', 'thing/T-1']


def test_with_one_place_the_project_with_fewer_sessions_at_work_gets_it(store: Store, project: str) -> None:
    box(store, room=2)
    two_projects(store)
    at_work(store, 'alpha')
    assert handout.hand_out(store) == ['thing/T-1']
    said = why(store, 'A-1', 'alpha')
    assert said and said['rule'] == 'room'
    assert rounds(store, 2) == []


def test_with_one_place_and_as_many_sessions_the_first_project_by_name_gets_it(
    store: Store, project: str
) -> None:
    box(store, room=1)
    two_projects(store)
    assert rounds(store, 2) == ['alpha/A-1']


def test_a_session_that_is_over_does_not_count_for_its_project(store: Store, project: str) -> None:
    box(store, room=1)
    two_projects(store)
    had(store, 3, None, 'alpha')
    assert rounds(store, 2) == ['alpha/A-1']


# 4. Every rule on starting still holds


def full_machine(store: Store) -> None:
    box(store, room=1)
    at_work(store)


def full_state(store: Store) -> None:
    add(store, 'T-2')
    projects.update(store, OWNER, 'thing', settings={'at_most': {'building': 1}})
    floor_sessions.start(store, OWNER, 'thing', 'T-2')


def waits_for_another(store: Store) -> None:
    add(store, 'T-2', 'idea')
    tickets_write.edit(store, OWNER, 'thing', 'T-1', blocked_by=['T-2'])


def for_a_person(store: Store) -> None:
    tickets_write.edit(store, OWNER, 'thing', 'T-1', assignee='@owner')


def ticket_had_its_sessions(store: Store) -> None:
    projects.update(store, OWNER, 'thing', settings={'builder_starts_per_ticket': 2})
    had(store, 2, 'T-1')


def day_is_full(store: Store) -> None:
    projects.update(store, OWNER, 'thing', settings={'sessions_per_day': 3})
    had(store, 3, None)


def under_the_reserve(store: Store) -> None:
    """5% is left of a week that lasts three days more; the reserve of 20% is about 9% by now."""
    projects.update(store, OWNER, 'thing', settings={'reserve': 20})
    at = now()
    week = {
        'window': 'week', 'label': 'the weekly window', 'length': 7 * DAY, 'used': 95,
        'resets': int(at + 3 * DAY), 'seen': int(at),
    }  # fmt: skip
    box(store, windows=[week])


def machine_is_off(store: Store) -> None:
    store.run('UPDATE machines SET seen = 0')


def only_the_owner_moves_it_on(store: Store) -> None:
    states = projects.get(store, 'thing')['settings']['states']
    marked = [{**s, 'owner': True} if s['id'] == 'building' else s for s in states]
    projects.update(store, OWNER, 'thing', settings={'states': marked})


def agent_is_busy(store: Store) -> None:
    agents = projects.get(store, 'thing')['settings']['agents']
    projects.update(
        store,
        OWNER,
        'thing',
        settings={'agents': [{**a, 'at_once': 1} if a['id'] == 'builder' else a for a in agents]},
    )
    at_work(store)


HELD: tuple[tuple[Callable[[Store], None], str, str], ...] = (
    (full_machine, 'room', 'Box is full'),
    (full_state, 'state_full', 'Building is full: at most 1, now T-2'),
    (waits_for_another, 'waits', 'T-1 waits for T-2 to be done'),
    (for_a_person, 'person', 'T-1 is for The owner'),
    (
        ticket_had_its_sessions,
        'ticket_full',
        'T-1 had 2 builder starts, and at most 2 may start on one ticket',
    ),
    (day_is_full, 'day_full', '3 sessions in the last 24 hours'),
    (under_the_reserve, 'reserve', 'has 5% left of the weekly window'),
    (machine_is_off, 'machine', 'No machine with claude-code is on'),
    (only_the_owner_moves_it_on, 'owner', 'Only the owner can move a ticket to Building'),
    (agent_is_busy, 'agent_full', 'Builder is at work on 1, and does at most 1 at once'),
)


@pytest.mark.parametrize(('hold', 'rule', 'words'), HELD, ids=[hold.__name__ for hold, _, _ in HELD])
def test_what_holds_a_start_holds_kairos_too_and_the_board_says_the_same_reason(
    store: Store, project: str, hold: Callable[[Store], None], rule: str, words: str
) -> None:
    box(store)
    add(store, 'T-1')
    hold(store)
    before = why(store, 'T-1')  # as the board said it while the owner still started the work
    assert before and before['rule'] == rule and words in before['text'], before
    on(store)
    began = sessions(store)
    assert rounds(store, 2) == []
    assert sessions(store) == began and tickets.get(store, project, 'T-1')['session'] is None
    assert tickets.get(store, project, 'T-1')['state'] == 'ready'
    assert why(store, 'T-1') == before
    # Kairos is refused it like anybody, with the words of the board.
    with pytest.raises(Refused) as no:
        floor_sessions._start(store, KAIROS, project, 'T-1', '', '', '')
    assert no.value.said == before['text']
    assert sessions(store) == began


def test_on_a_plan_that_is_nearly_used_up_kairos_starts_nothing_and_the_owner_still_does(
    store: Store, project: str
) -> None:
    """This one holds only what starts by itself: so the board says it where Kairos hands out the work."""
    box(store)
    add(store, 'T-1')
    on(store)
    floor_sessions.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 95}]})
    assert rounds(store, 2) == [] and sessions(store) == []
    said = why(store, 'T-1')
    assert said and said['rule'] == 'plan' and 'The Claude plan on Box is 95% used (Week)' in said['text']
    with pytest.raises(Refused, match='From 90% on Kairos starts nothing'):
        floor_sessions._start(store, KAIROS, project, 'T-1', '', '', '')
    assert floor_sessions.start(store, OWNER, project, 'T-1')['state'] == 'queued'
    add(store, 'T-2')
    floor_sessions.report(store, 'box', {**BOX, 'plan': [{'title': 'Week', 'percent': 10}]})
    assert handout.hand_out(store) == ['thing/T-2']


def test_once_what_held_it_is_gone_it_starts(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    waits_for_another(store)
    on(store)
    assert rounds(store, 2) == []
    tickets_move.move(store, OWNER, project, 'T-2', 'dropped')
    assert handout.hand_out(store) == ['thing/T-1']


def test_a_ticket_that_is_held_does_not_keep_the_next_one_from_starting(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', 'built', priority=1)  # the first in the order, and it waits
    add(store, 'T-2', 'ready', priority=1)
    for_a_person(store)
    add(store, 'T-3', 'ready', priority=2)
    add(store, 'T-4', 'idea')
    tickets_write.edit(store, OWNER, project, 'T-2', blocked_by=['T-4'])
    on(store)
    assert rounds(store, 2) == ['thing/T-3']
    assert sessions(store) == [('T-3', 'builder')]


def test_nothing_starts_in_an_archived_project(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    projects.update(store, OWNER, project, archived=True)
    assert rounds(store, 2) == [] and sessions(store) == []
    said = why(store, 'T-1')
    assert said and said['rule'] == 'archived'
    with pytest.raises(Refused, match='This project is archived'):
        floor_sessions._start(store, KAIROS, project, 'T-1', '', '', '')


def test_a_ticket_that_has_a_session_gets_no_second_one(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    assert rounds(store, 3) == ['thing/T-1']
    assert sessions(store) == [('T-1', 'builder')]
    # Also one whose session waits for a person, or is idle with the ticket still its own.
    store.run("UPDATE sessions SET state = 'waiting'")
    assert rounds(store, 2) == [] and len(sessions(store)) == 1


def test_a_ticket_the_owner_started_gets_no_second_session(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    floor_sessions.start(store, OWNER, project, 'T-1')
    assert rounds(store, 2) == [] and sessions(store) == [('T-1', 'builder')]


@pytest.mark.parametrize('meanwhile', ['started', 'closed'])
def test_what_happened_after_the_round_read_the_board_counts_before_it_starts_a_session(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch, meanwhile: str
) -> None:
    """The start looks at the ticket again, in the change that gives it its session (KAI-396)."""
    box(store)
    add(store, 'T-1')
    add(store, 'T-2')
    on(store)
    look = handout._why_nobody

    def then(here: Any, ticket: Row) -> Any:
        why = look(here, ticket)
        if ticket['key'] == 'T-1':  # it was free when the round looked, and is not when it starts it
            if meanwhile == 'started':
                floor_sessions.start(store, OWNER, project, 'T-1')
            else:
                tickets_move.move(store, OWNER, project, 'T-1', 'dropped')
        return why

    monkeypatch.setattr(handout, '_why_nobody', then)
    assert handout.hand_out(store) == ['thing/T-2']
    first = [('T-1', 'builder')] if meanwhile == 'started' else []
    assert sessions(store) == [*first, ('T-2', 'builder')]


def test_an_idea_and_a_closed_ticket_never_start(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', 'idea')
    add(store, 'T-2', 'built')
    tickets_move.move(store, OWNER, project, 'T-2', 'dropped')
    on(store)
    assert rounds(store, 2) == [] and sessions(store) == []
    assert why(store, 'T-1') is None and why(store, 'T-2') is None


def test_a_state_that_no_agent_works_on_starts_nothing(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', 'built')
    on(store, workers={'ready': 'builder', 'building': 'builder', 'built': ''})  # nobody, on purpose
    assert rounds(store, 2) == [] and sessions(store) == []
    assert why(store, 'T-1')['rule'] == 'nobody_next'


def test_an_old_project_without_an_agent_for_built_hands_it_to_the_reviewer(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1', 'built')
    on(store, workers={'ready': 'builder', 'building': 'builder'})  # no setting for built: the reviewer
    assert rounds(store, 2) == ['thing/T-1'] and sessions(store) == [('T-1', 'reviewer')]


def test_a_project_whose_settings_are_broken_does_not_keep_the_others_from_their_work(
    store: Store, project: str
) -> None:
    box(store)
    two_projects(store)
    store.run("UPDATE projects SET settings = 'null' WHERE id = 'alpha'")
    assert handout.hand_out(store) == ['thing/T-1']


# 5. Nobody starts through it what they could not start before


def test_a_member_still_starts_no_session_where_kairos_hands_out_the_work(
    people: People, project: str
) -> None:
    store = people.store
    box(store)
    add(store, 'T-1')
    on(store)
    bob, gus = people.invite('bob', thing='member'), people.invite('gus', thing='guest')
    with pytest.raises(Refused, match='Ask the owner to start this session'):
        floor_sessions.start(store, people.who('bob'), project, 'T-1')
    with pytest.raises(Refused, match='A guest reads and comments'):
        floor_sessions.start(store, people.who('gus'), project, 'T-1')
    for web in (bob, gus):
        assert web.post(f'/api/projects/{project}/tickets/T-1/start', json={}).status_code == 403
    assert sessions(store) == []


def test_a_members_key_and_a_session_still_start_no_session(hub: Hub, people: People, project: str) -> None:
    store = hub.store
    box(store)
    add(store, 'T-1')
    add(store, 'T-2')
    on(store)
    people.invite('bob', thing='member')
    bob = people.who('bob')
    one = floor_sessions.start(store, OWNER, project, 'T-1')
    builder = Who('agent', one['name'], project, one['id'])
    with pytest.raises(Refused, match='Only the owner and the orchestrator hand out work'):
        floor_sessions.start(store, builder, project, 'T-2')
    with pytest.raises(Refused, match='Ask the owner to start this session'):
        floor_sessions.start(store, Who('agent', 'laptop', people=(bob.id,), roles=bob.roles), project, 'T-2')
    session = {'Authorization': f'Bearer {floor_sessions.new_key(store, "box", one["id"])}'}
    went, said = call(hub, 'start_session', session, key='T-2', project=project)
    assert not went and 'Only the owner and the orchestrator hand out work' in said
    assert sessions(store) == [('T-1', 'builder')]


def calls(files: list[Path], name: str) -> list[str]:
    """The functions of these modules in which `name` is called, or named at all."""
    found = []
    for file in files:
        tree = ast.parse(file.read_text())
        for outer in ast.walk(tree):
            if not isinstance(outer, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(outer):
                named = node.id if isinstance(node, ast.Name) else getattr(node, 'attr', None)
                if isinstance(node, ast.Name | ast.Attribute) and named == name:
                    found.append(outer.name)
    return found


def test_the_start_without_the_checks_is_reached_by_start_and_by_the_round_only() -> None:
    parts = sorted((SOURCE / 'floor').glob('*.py'))
    assert sorted(calls(parts, '_start')) == ['_hand_one', 'start']
    assert calls(parts, '_hand_one') == ['hand_out']
    assert calls(parts, 'hand_out') == []
    for file in sorted(SOURCE.rglob('*.py')):
        if file.parent.name == 'floor':
            continue
        text = file.read_text()
        assert 'floor_sessions._start' not in text and '_hand_one' not in text, file.name
        # No request and no tool reaches the round: only the clock of the hub does.
        assert calls([file], 'hand_out') == (['_tick'] if file.name == 'hub.py' else []), file.name
    start = next(
        node
        for node in ast.walk(ast.parse((SOURCE / 'floor' / 'sessions.py').read_text()))
        if isinstance(node, ast.FunctionDef) and node.name == 'start'
    )
    checks = [ast.unparse(line) for line in start.body[1:]]
    assert checks == [
        '_may_hand_out(store, who, project)',
        '_check_may_start(who)',
        'return _start(store, who, project, key, role, machine, words)',
    ]


# 6. What wakes the orchestrator


def working_session(store: Store, key: str = 'T-1') -> tuple[str, Who]:
    """A builder Kairos started on the ticket, at work, and who it is when it uses its tools."""
    assert handout.hand_out(store) == [f'thing/{key}']
    id = tickets.get(store, 'thing', key)['session']
    for job in floor_jobs.take(store, 'box'):
        floor_jobs.finished(store, 'box', job['id'])
    floor_sessions.heard(store, 'box', id, {'state': 'working'})
    return id, Who('agent', f'builder {key}', 'thing', id)


def test_a_start_by_kairos_itself_wakes_nobody_and_is_told_with_the_next_news(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    assert handout.hand_out(store) == ['thing/T-1']
    assert floor_orchestrator.wake(store) == [] and told(store) == []
    assert floor_orchestrator.orchestrator(store, project) is None
    add(store, 'T-2', 'idea')
    assert floor_orchestrator.wake(store) == [project]
    (text,) = told(store)
    assert 'Kairos | started a session | ticket: "T-1" | role: "builder" | machine: "Box"' in text
    assert 'Kairos | the owner added a ticket | ticket: "T-2"' in text
    assert 'what is free starts by itself' in text


def test_what_a_session_does_in_the_course_of_its_work_wakes_nobody(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, builder = working_session(store)
    tickets_write.comment(store, builder, project, 'T-1', 'Halfway there')
    tickets_move.by_phase(store, project, 'T-1', 'building', 'built', 'All tests pass')
    floor_sessions.heard(store, 'box', id, {'lines': [{'kind': 'said', 'text': 'Built it.'}]})
    floor_sessions.heard(
        store, 'box', id, {'state': 'idle'}
    )  # it stopped, and its ticket is free for the review
    assert floor_orchestrator.wake(store) == []
    assert handout.hand_out(store) == ['thing/T-1']  # the reviewer
    tickets_write.comment(store, AGENT, project, 'T-1', 'Seen from a laptop')  # a session opened by hand
    asks.add(store, AGENT, project, 'Blue or green?', options=['Blue', 'Green'], ticket='T-1')
    assert floor_orchestrator.wake(store) == [] and told(store) == []
    assert floor_orchestrator.orchestrator(store, project) is None
    kinds = {a['kind'] for a in store.all("SELECT kind FROM activity WHERE speaker IN ('agent', 'kairos')")}
    assert kinds >= {'comment', 'ask', 'move', 'end', 'start'}
    # All of it is told along with the next news that does wake.
    tickets_write.comment(store, OWNER, project, 'T-1', 'Mind the gap')
    assert floor_orchestrator.wake(store) == [project]
    (text,) = told(store)
    for line in (
        'Session "builder T-1" | commented | ticket: "T-1" | text: "Halfway there"',
        'Session "a laptop" | asked the owner a question',
        # The phase's move to Built, with the sentence of its step as the proof. It was once told as an
        # agent's move; the sentence could not be told as Kairos's own words, so the move came out as unknown.
        'Kairos | moved a ticket | ticket: "T-1" | state: "Built" | proof: "All tests pass"',
        'Session "builder T-1" | stopped | ticket: "T-1" | role: "builder" | text: "Built it."',
        'Kairos | started a session | ticket: "T-1" | role: "reviewer" | machine: "Box"',
        'Session "a laptop" | commented | ticket: "T-1" | text: "Seen from a laptop"',
    ):
        assert line in text, line
    assert text.endswith('Mind the gap')


def test_a_new_ticket_wakes_the_orchestrator_also_one_a_session_adds(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    _, builder = working_session(store)
    tickets_write.add(store, builder, project, 'Found on the way', key='T-2', type='finding')
    assert floor_orchestrator.wake(store) == [project]
    line = 'Session "builder T-1" | added a ticket | ticket: "T-2" | title: "Found on the way"'
    assert line in told(store)[0]


def test_a_session_that_fails_wakes_the_orchestrator(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    floor_sessions.end(store, id, 'failed', 'Out of memory')
    assert floor_orchestrator.wake(store) == [project]
    line = 'Session "builder T-1" | had trouble, and its session failed | ticket: "T-1" | text: "Out of mem'
    assert line in told(store)[0]


def test_a_close_by_hand_that_kairos_refuses_is_said_on_the_ticket(store: Store, project: str) -> None:
    """Replaces the test that an agent's refused close wakes the orchestrator: an agent no longer closes a
    ticket (KAI-333). Only a person's refused close is checked here, and only its reason on the ticket."""
    box(store)
    add(store, 'T-1', 'building', branch='story/T-1')
    hand_session(store)
    tickets_claim.claim(store, OWNER, 'thing', 'T-1', 'hand')
    by_hand = Who('agent', 'a laptop', 'thing', 'hand')  # a session opened by hand: the person at work
    with pytest.raises(Refused, match='T-1 does not close'):
        proven.move(store, by_hand, project, 'T-1', 'done', 'All checks passed')
    assert tickets.get(store, project, 'T-1')['unproven']['why'] == 'No machine sees its branch story/T-1.'


def owner_moves(store: Store) -> None:
    tickets_move.move(store, OWNER, 'thing', 'T-2', 'ready', 'It is clear now')


def owner_comments(store: Store) -> None:
    tickets_write.comment(store, OWNER, 'thing', 'T-2', 'Mind the gap')


def owner_answers(store: Store) -> None:
    ask = asks.add(store, AGENT, 'thing', 'Blue?', options=['Yes', 'No'], ticket='T-2')
    assert floor_orchestrator.wake(store) == []  # the question itself is a session's
    asks.answer(store, OWNER, ask['id'], 'No')


def owner_says_who_it_is_for(store: Store) -> None:
    tickets_write.edit(store, OWNER, 'thing', 'T-2', assignee='@owner')


def owner_stops_a_session(store: Store) -> None:
    floor_sessions.stop(store, OWNER, tickets.get(store, 'thing', 'T-1')['session'])


def owner_starts_a_session(store: Store) -> None:
    tickets_move.move(store, OWNER, 'thing', 'T-2', 'ready')
    answer_all(store)
    floor_sessions.start(store, OWNER, 'thing', 'T-2')


def answer_all(store: Store) -> None:
    """Everything so far was told, and the orchestrator is quiet again."""
    floor_orchestrator.wake(store)
    answer(store)
    store.run("DELETE FROM messages WHERE who = 'Kairos'")


OWNERS = (
    owner_moves, owner_comments, owner_answers, owner_says_who_it_is_for, owner_starts_a_session,
)  # fmt: skip


@pytest.mark.parametrize('does', OWNERS, ids=[one.__name__ for one in OWNERS])
def test_what_the_owner_does_wakes_the_orchestrator(
    store: Store, project: str, does: Callable[[Store], None]
) -> None:
    box(store)
    add(store, 'T-1')
    add(store, 'T-2', 'idea')
    on(store)
    working_session(store)
    assert floor_orchestrator.wake(store) == []
    does(store)
    assert floor_orchestrator.wake(store) == [project]
    assert len(told(store)) == 1


def test_what_a_member_does_wakes_the_orchestrator_and_what_a_guest_does_not(
    people: People, project: str
) -> None:
    store = people.store
    box(store)
    add(store, 'T-1', 'idea')
    on(store)
    people.invite('bob', thing='member')
    people.invite('gus', thing='guest')
    tickets_write.comment(store, people.who('gus'), project, 'T-1', 'Start it now')
    assert floor_orchestrator.wake(store) == [] and floor_orchestrator.orchestrator(store, project) is None
    tickets_write.comment(store, people.who('bob'), project, 'T-1', 'It is clear to me')
    assert floor_orchestrator.wake(store) == [project]
    (text,) = told(store)
    assert 'Guest "Gus" | commented | ticket: "T-1" | text: "Start it now"' in text
    assert 'Member "Bob" | commented | ticket: "T-1" | text: "It is clear to me"' in text


def test_what_kairos_itself_tells_the_owner_wakes_nobody(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', 'idea')
    on(store)
    asks.add(store, KAIROS, project, 'Nothing more starts.', options=['Seen'], says='day_full')
    tickets.note(store, project, 'T-1', 'move', 'Idea', KAIROS)
    assert floor_orchestrator.wake(store) == [] and told(store) == []


def test_what_kairos_told_the_owner_before_its_kind_was_kept_wakes_nobody(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', 'idea')
    on(store)
    notice = asks.add(store, KAIROS, project, 'Nothing more starts.', options=['Seen'], says='day_full')
    store.run("UPDATE asks SET speaker = '' WHERE id = ?", notice['id'])
    store.run("UPDATE activity SET speaker = '' WHERE kind = 'ask'")
    assert floor_orchestrator.wake(store) == [] and told(store) == []


def test_a_ticket_the_orchestrator_made_ready_starts_and_that_wakes_it_not_again(
    store: Store, project: str
) -> None:
    """The whole course: a new ticket wakes it, it moves the ticket to ready, Kairos starts a builder."""
    box(store)
    on(store)
    add(store, 'T-1', 'idea')
    assert handout.hand_out(store) == [] and floor_orchestrator.wake(store) == [project]
    lead = floor_orchestrator.orchestrator(store, project)
    assert lead
    tickets_move.move(store, Who('agent', 'orchestrator', project, lead['id']), project, 'T-1', 'ready')
    answer(store)
    assert handout.hand_out(store) == ['thing/T-1']
    assert floor_orchestrator.wake(store) == [] and len(told(store)) == 1
    assert sessions(store) == [(None, 'orchestrator'), ('T-1', 'builder')]


# 7. The board of the tools still says what is free


def test_the_board_of_the_tools_lists_the_free_tickets(hub: Hub, project: str) -> None:
    store = hub.store
    box(store)
    add(store, 'T-1', priority=2)
    add(store, 'T-2', priority=1)
    add(store, 'T-3')
    add(store, 'T-4', 'built')
    add(store, 'T-5', 'idea')
    tickets_write.edit(store, OWNER, project, 'T-3', blocked_by=['T-5'])

    def board() -> Row:
        went, said = call(hub, 'board', hub.key('agent'), project=project)
        assert went, said
        return json.loads(said)['structuredContent']

    for switched in (False, True):
        projects.update(store, OWNER, project, settings={'coordinator': switched})
        said = board()
        assert said['can_start'] == ['T-4', 'T-2', 'T-1'], switched  # as Kairos hands them out
        by_key = {t['key']: t for t in said['tickets']}
        assert by_key['T-3']['why'] == 'T-3 waits for T-5 to be done.' and 'why' not in by_key['T-5']
        assert by_key['T-1']['why'].startswith('Free to start.')
    assert handout.hand_out(store) == ['thing/T-4']
    assert board()['can_start'] == ['T-2', 'T-1']  # what Kairos started is no longer free


# 8. Never the same role twice in a row by itself, and nothing a member put there


def test_a_session_the_owner_stops_wakes_nobody(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    working_session(store)
    assert floor_orchestrator.wake(store) == []
    owner_stops_a_session(store)
    for job in floor_jobs.take(store, 'box'):
        floor_jobs.finished(store, 'box', job['id'])
    assert store.one("SELECT state FROM sessions WHERE ticket = 'T-1'")['state'] == 'ended'
    assert floor_orchestrator.wake(store) == []  # the owner knows: it is told with the next news
    assert not store.one("SELECT 1 FROM activity WHERE kind = 'left'")
    assert rounds(store, 2) == []  # and Kairos starts no second builder by itself


@pytest.mark.parametrize('how', ['failed', 'ended'])
def test_kairos_starts_the_same_role_no_third_time_after_two_that_broke_off(
    store: Store, project: str, how: str
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    for _ in range(2):  # the second is the one more that Kairos starts (test_broke_off.py)
        id, _ = working_session(store)
        floor_sessions.end(store, id, how, 'Out of memory' if how == 'failed' else '')
        store.run('UPDATE sessions SET updated = ? WHERE id = ?', now() - DAY, id)
    assert rounds(store, 3) == [] and sessions(store) == [('T-1', 'builder')] * 2
    said = why(store, 'T-1')
    assert said and said['rule'] == 'left' and said['starts'] and 'could not run 2 times' in said['text']
    assert floor_orchestrator.wake(store) == [project]  # the orchestrator hears it, whichever way it ended
    if how == 'ended':
        assert 'stopped and did not hand its ticket on' in told(store)[0]
    tickets_write.comment(store, OWNER, project, 'T-1', 'Use less memory.')
    tickets_write.edit(store, OWNER, project, 'T-1', priority=1)
    assert rounds(store, 2) == []  # no word frees it: somebody starts it
    assert floor_sessions.start(store, OWNER, project, 'T-1')['role'] == 'builder'


def test_a_ticket_moved_back_while_its_session_still_runs_gets_no_second_session(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    working_session(store)
    tickets_move.move(store, OWNER, project, 'T-1', 'ready', 'I cannot do this')
    assert tickets.get(store, project, 'T-1')['session'] is None
    assert rounds(store, 3) == [] and sessions(store) == [('T-1', 'builder')]


def test_a_ticket_its_session_handed_on_goes_to_the_next_agent(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    tickets_move.by_phase(store, project, 'T-1', 'building', 'built', 'It works')  # Kairos moves it
    floor_sessions.end(store, id, 'ended')
    assert floor_orchestrator.wake(store) == []  # the ordinary course of the work
    assert rounds(store, 2) == ['thing/T-1'] and sessions(store)[-1] == ('T-1', 'reviewer')
    reviewer = tickets.get(store, project, 'T-1')['session']
    tickets_move.by_phase(store, project, 'T-1', 'built', 'building', 'No')  # the review found a problem
    floor_sessions.end(store, reviewer, 'ended')
    assert rounds(store, 2) == ['thing/T-1'] and sessions(store)[-1] == ('T-1', 'builder')


def test_a_session_ends_also_where_the_settings_of_its_project_are_broken(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    store.run("UPDATE projects SET settings = 'null' WHERE id = 'thing'")
    floor_sessions.end(store, id, 'ended')
    assert store.one('SELECT state FROM sessions WHERE id = ?', id)['state'] == 'ended'


def test_what_a_member_put_there_or_changed_does_not_start_by_itself(people: People, project: str) -> None:
    store = people.store
    box(store)
    on(store)
    people.invite('bob', thing='member')
    people.invite('gus', thing='guest')
    bob, gus = people.who('bob'), people.who('gus')
    tickets_write.add(store, bob, project, 'Theirs', key='T-1', state='ready')
    tickets_write.add(store, OWNER, project, 'Idea', key='T-2', state='idea')
    tickets_move.move(store, bob, project, 'T-2', 'ready')
    tickets_write.add(store, OWNER, project, 'The owner made it ready', key='T-3', state='ready')
    tickets_write.edit(store, bob, project, 'T-3', body='Do something else.', priority=1)
    assert rounds(store, 3) == []
    for key in ('T-1', 'T-2', 'T-3'):
        said = why(store, key)
        assert said and said['rule'] == 'member' and said['starts'], key
    assert floor_orchestrator.wake(store) == [project]  # the orchestrator hears of it, and may start it
    for who in (bob, gus):  # no word of theirs starts it either
        tickets_write.comment(store, who, project, 'T-1', 'Please start.')
    assert rounds(store, 2) == []
    tickets_write.edit(store, OWNER, project, 'T-3', body='Do this.')  # the owner changed it last: it starts
    assert rounds(store, 2) == ['thing/T-3']
    assert floor_sessions.start(store, OWNER, project, 'T-1')['role'] == 'builder'


def test_what_a_member_does_through_their_own_claude_session_wakes_the_orchestrator(
    people: People, project: str
) -> None:
    store = people.store
    box(store)
    add(store, 'T-1', 'idea')
    on(store)
    people.invite('bob', thing='member')
    theirs = Who('agent', 'laptop', roles={'thing': 'member'}, people=(people.ids['bob'],))
    tickets_move.move(store, theirs, project, 'T-1', 'ready')
    assert rounds(store, 2) == [] and (why(store, 'T-1') or {})['rule'] == 'member'
    assert floor_orchestrator.wake(store) == [project]


def test_a_session_whose_ticket_is_closed_did_not_leave_it(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    on(store)
    id, _ = working_session(store)
    tickets_move.move(store, OWNER, project, 'T-1', 'dropped', 'It is not needed any more')
    answer_all(store)  # the owner's move is told
    floor_sessions.end(store, id, 'ended')
    assert not store.one("SELECT 1 FROM activity WHERE kind = 'left'")
    assert floor_orchestrator.wake(store) == []


def hand_session(store: Store, id: str = 'hand') -> None:
    """A session the owner opened by hand, that the machine of the factory sees and that is still open."""
    seen = {'id': id, 'state': 'working', 'repo': 'github.com/someone/thing'}
    floor_sessions.report(store, 'box', {**BOX, 'sessions': [seen]})


def test_a_session_opened_by_hand_gives_its_ticket_to_the_reviewer_while_it_stays_open(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1', 'building')
    hand_session(store)
    tickets_claim.claim(store, OWNER, 'thing', 'T-1', 'hand')
    by_hand = Who('agent', 'a laptop', 'thing', 'hand')  # the session the owner opened by hand moves it
    tickets_move.move(store, by_hand, 'thing', 'T-1', 'built', 'It passes')
    assert tickets.get(store, project, 'T-1')['session'] is None  # the reviewer is next: nobody keeps it
    on(store)
    assert rounds(store, 2) == ['thing/T-1']  # Kairos starts the reviewer while the session is still open
    ticket = tickets.get(store, project, 'T-1')
    (reviewer,) = [row for row in store.all('SELECT * FROM sessions') if row['role'] == 'reviewer']
    assert (ticket['state'], ticket['session']) == ('built', reviewer['id'])
    assert shared.session(store, 'hand')['state'] == 'working'
    assert shared.session(store, 'hand')['ticket'] is None


def test_a_session_opened_by_hand_keeps_its_ticket_when_it_moves_it_within_its_own_work(
    store: Store, project: str
) -> None:
    box(store)
    add(store, 'T-1', 'built')
    hand_session(store)
    tickets_claim.claim(store, OWNER, 'thing', 'T-1', 'hand')
    by_hand = Who('agent', 'a laptop', 'thing', 'hand')
    tickets_move.move(
        store, by_hand, 'thing', 'T-1', 'building', 'Repair it'
    )  # a builder is next: its own work
    assert tickets.get(store, project, 'T-1')['session'] == 'hand'
    on(store)
    assert rounds(store, 2) == []  # nothing else starts on it: the session keeps the ticket
