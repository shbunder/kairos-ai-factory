"""The places on a machine: a session that waits for a person leaves its own, and gets one back."""

import pytest
from conftest import Hub

from kairos import asks, tickets_write
from kairos.errors import Refused
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines, orchestrator, sessions, shared
from kairos.store import Row, Store
from kairos.who import OWNER, Who, make_key

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 2}


def begin(store: Store, *keys: str) -> list[str]:
    """A session at work on each of these tickets."""
    if not machines.machines(store):  # a second hello is a restart
        sessions.hello(store, 'box', BOX)
    ids = []
    for key in keys:
        tickets_write.add(store, OWNER, 'thing', 'Work', key=key, state='ready')
        ids.append(sessions.start(store, OWNER, 'thing', key)['id'])
        jobs(store)
        sessions.heard(store, 'box', ids[-1], {'state': 'working'})
    return ids


def jobs(store: Store) -> list[tuple[str, str]]:
    """The runner takes what there is, and did it."""
    taken = floor_jobs.take(store, 'box')
    for job in taken:
        floor_jobs.finished(store, 'box', job['id'])
    return [(job['kind'], job['session']) for job in taken]


def wait(store: Store, *ids: str) -> None:
    """Each asks the owner something, and its turn is over."""
    for id in ids:
        asks.add(store, Who('agent', 'b', 'thing', id), 'thing', 'Which colour?')
        assert sessions.heard(store, 'box', id, {'state': 'turn'}) == 'waiting'


def answer(hub: Hub, id: str, text: str = 'Blue') -> None:
    ask = next(a for a in asks.waiting(hub.store, OWNER) if a['session'] == id)
    hub.web.post(f'/api/asks/{ask["id"]}', json={'answer': text}).raise_for_status()


def state(store: Store, id: str) -> str:
    return shared.session(store, id)['state']


def may_it(hub: Hub, id: str) -> tuple[Row, dict[str, str]]:
    """A session wants to do something it may not decide itself."""
    key = {'Authorization': f'Bearer {make_key(hub.store, "agent", "b", "thing", id)}'}
    told = {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}
    return hub.web.post('/api/hook/permission', json=told, headers=key).raise_for_status().json(), key


def test_a_ready_ticket_starts_when_every_place_is_taken_by_one_that_waits(
    store: Store, project: str
) -> None:
    ids = begin(store, 'T-1', 'T-2')
    tickets_write.add(store, OWNER, project, 'Work', key='T-3', state='ready')
    with pytest.raises(Refused, match='Box is full'):
        sessions.start(store, OWNER, project, 'T-3')
    wait(store, *ids)
    assert sessions.start(store, OWNER, project, 'T-3')['state'] == 'queued'


def test_no_more_wait_for_free_than_the_machine_has_places(store: Store, project: str) -> None:
    wait(store, *begin(store, 'T-1', 'T-2'))
    wait(store, *begin(store, 'T-3', 'T-4'))  # two wait for free, two keep the places
    tickets_write.add(store, OWNER, project, 'Work', key='T-5', state='ready')
    with pytest.raises(Refused, match='Box is full'):
        sessions.start(store, OWNER, project, 'T-5')


def test_an_answer_waits_for_a_place_and_goes_before_a_new_ticket(hub: Hub, project: str) -> None:
    store = hub.store
    first, second = begin(store, 'T-1', 'T-2')
    wait(store, first, second)
    third, fourth = begin(store, 'T-3', 'T-4')
    answer(hub, second)
    answer(hub, first)
    orchestrator.say(store, OWNER, second, 'Light blue')  # does not put it at the end of the line
    assert jobs(store) == []
    assert sessions.heard(store, 'box', second, {'state': 'working'}) == 'held'  # late news takes no place
    sessions.hello(store, 'box', BOX)  # a restart loses nothing either; the two at work go on
    assert jobs(store) == [('say', third), ('say', fourth)]
    sessions.end(store, third, 'ended')
    tickets_write.add(store, OWNER, project, 'Work', key='T-5', state='ready')
    with pytest.raises(Refused, match='Box is full'):
        sessions.start(store, OWNER, project, 'T-5')
    assert jobs(store) == [('say', second), ('say', second)]
    assert (state(store, second), state(store, first)) == ('starting', 'held')
    sessions.end(store, fourth, 'ended')
    assert jobs(store) == [('say', first)]


def test_an_answer_goes_at_once_when_there_is_a_place(hub: Hub, project: str) -> None:
    (id,) = begin(hub.store, 'T-1')
    wait(hub.store, id)
    answer(hub, id)
    assert state(hub.store, id) == 'starting'
    assert jobs(hub.store) == [('say', id)]


def test_one_that_ended_wakes_up_when_there_is_a_place(store: Store, project: str) -> None:
    (old,) = begin(store, 'T-1')
    sessions.end(store, old, 'ended')
    one, _ = begin(store, 'T-2', 'T-3')
    orchestrator.say(store, OWNER, old, 'Go on')
    assert jobs(store) == []
    sessions.end(store, one, 'ended')
    assert jobs(store) == [('say', old)]


def test_a_permission_is_passed_on_when_there_is_a_place(
    hub: Hub, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = hub.store
    first, second = begin(store, 'T-1', 'T-2')
    ask, key = may_it(hub, first)
    (third,) = begin(store, 'T-3')
    answer(hub, first, 'Allow')
    assert state(store, first) == 'held'
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr('kairos.hub_runner.time.monotonic', lambda: next(clock))  # it does not wait for long
    where = f'/api/hook/permission/{ask["id"]}'
    assert hub.web.get(where, headers=key).json() == {'answer': None}
    sessions.end(store, third, 'ended')
    floor_jobs.take(store, 'box')
    assert state(store, first) == 'working'
    assert hub.web.get(where, headers=key).json() == {'answer': 'Allow'}
    assert state(store, second) == 'working'


@pytest.mark.parametrize('full', [False, True])
def test_words_do_not_wake_one_whose_permission_question_is_open(hub: Hub, project: str, full: bool) -> None:
    store = hub.store
    (id,) = begin(store, 'T-1')
    may_it(hub, id)
    others = begin(store, 'T-2', 'T-3') if full else []
    orchestrator.say(store, OWNER, id, 'Use blue')
    one = shared.session(store, id)
    assert (one['state'], one['waiting']) == ('waiting', 'May builder T-1 use Bash?')
    assert jobs(store) == [('say', id)]  # it has the words, and hears them once it goes on
    assert state(store, id) == 'waiting'
    answer(hub, id, 'Allow')
    if full:
        assert state(store, id) == 'held'
        sessions.end(store, others[0], 'ended')
    assert jobs(store) == []  # told once
    assert state(store, id) == 'working'


def test_a_restart_wakes_one_whose_permission_was_not_passed_on(hub: Hub, project: str) -> None:
    store = hub.store
    first, _ = begin(store, 'T-1', 'T-2')
    may_it(hub, first)
    (third,) = begin(store, 'T-3')
    answer(hub, first, 'Allow')
    sessions.hello(store, 'box', BOX)
    assert ('say', first) not in jobs(store)
    sessions.end(store, third, 'ended')
    assert jobs(store) == [('say', first)]


def test_a_restart_does_not_run_over_the_places(hub: Hub, project: str) -> None:
    store = hub.store
    first, second = begin(store, 'T-1', 'T-2')
    may_it(hub, first)
    (third,) = begin(store, 'T-3')
    sessions.hello(store, 'box', BOX)
    assert sorted(jobs(store)) == sorted([('say', second), ('say', third)])
    assert state(store, first) == 'held'


def test_stopping_one_in_line_ends_it_for_good(hub: Hub, project: str) -> None:
    store = hub.store
    (first,) = begin(store, 'T-1')
    wait(store, first)
    second, _ = begin(store, 'T-2', 'T-3')
    answer(hub, first)
    sessions.stop(store, OWNER, first)
    assert jobs(store) == [('stop', first)]
    sessions.heard(store, 'box', first, {'state': 'ended'})
    sessions.end(store, second, 'ended')
    assert jobs(store) == []


def test_the_orchestrator_needs_no_place(store: Store, project: str) -> None:
    begin(store, 'T-1', 'T-2')
    orchestrator.talk(store, OWNER, project, 'Hello')
    boss = (orchestrator.orchestrator(store, project) or {})['id']
    jobs(store)
    sessions.heard(store, 'box', boss, {'state': 'idle'})
    orchestrator.talk(store, OWNER, project, 'And now?')
    assert jobs(store) == [('say', boss)]


def test_only_sessions_with_a_place_count_as_at_work(hub: Hub, project: str) -> None:
    store = hub.store
    first, second = begin(store, 'T-1', 'T-2')
    wait(store, first, second)
    begin(store, 'T-3', 'T-4')
    answer(hub, second)
    assert (state(store, first), state(store, second)) == ('waiting', 'held')
    assert hub.web.get('/api/overview').json()['projects'][0]['busy'] == 2
