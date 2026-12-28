"""A project that stands still is said at once, and why (KAI-362): with tickets that could be worked on and no
work for half an hour, the hub says so once, on the home page and in one notice to the phone, with the cause
that frees the most tickets first. Nothing while work goes on, or with nothing left to do; again only after
work went on and stopped again. A machine that is off is named with the number of tickets that need it; the
same failure on two tickets is one fault of the flow. "I can't now" is no answer: the question stays open."""

import json
from collections.abc import Callable

import pytest
from conftest import Hub
from test_asks_stay import Browser, _overview, browser, needs_chromium  # noqa: F401 (browser is a fixture)
from test_hands_out import add, box
from test_phase_steps import COMMAND, STATES
from test_push import Pipe, subscribe

from kairos import asks, projects, push
from kairos.errors import Refused
from kairos.floor import phases, sessions, standstill
from kairos.store import Store, new_id, now
from kairos.who import OWNER, Who

LATER = standstill.STANDS_FOR + 1


def told(store: Store) -> list[dict[str, object]]:
    return store.all('SELECT * FROM standstills ORDER BY at')


def stands(store: Store, begun: float) -> None:
    """A round sees the project with nothing at work, and one half an hour later."""
    standstill.tell(store, at=begun)
    standstill.tell(store, at=begun + LATER)


def owner_asked(store: Store, key: str) -> str:
    who = Who('agent', 's1', 'thing', 's1')
    return asks.add(store, who, 'thing', 'May it go live?', '', ['Yes', 'No'], key)['id']


def chain(store: Store) -> None:
    """T-1 waits for the owner's yes; T-2, T-3 and T-4 wait for T-1. T-5 waits for nothing it is told of."""
    box(store)
    add(store, 'T-1')
    for key in ('T-2', 'T-3', 'T-4'):
        add(store, key, blocked_by=['T-1'])
    add(store, 'T-5')
    owner_asked(store, 'T-1')


def working(store: Store, key: str, machine: str = 'box') -> str:
    id = new_id()
    store.add(
        'sessions', id=id, ours=1, ticket=key, role='builder', project='thing', machine=machine,
        state='working', started=now(), updated=now(),
    )  # fmt: skip
    store.set('tickets', {'project': 'thing', 'key': key}, session=id)
    return id


def test_a_project_that_stands_still_for_half_an_hour_is_named_once_with_the_cause_that_frees_most(
    store: Store, project: str
) -> None:
    chain(store)
    begun = now()
    standstill.tell(store, at=begun)
    standstill.tell(store, at=begun + standstill.STANDS_FOR - 60)
    assert told(store) == []  # not before half an hour
    standstill.tell(store, at=begun + LATER)
    standstill.tell(store, at=begun + LATER + 60)
    (one,) = told(store)
    assert one['text'].startswith('Thing has stood still since ')
    first = one['text'].split('. ', 1)[1]
    assert first.startswith('3 tickets wait for T-1, which waits for your answer.')

    device = subscribe(store)
    pipe = Pipe()
    assert push.send_due(store, pipe, address='https://factory.example.com') == 1
    assert push.send_due(store, pipe) == 0  # one notice for one standstill
    notice = device.read(pipe.sent[0][2])['notification']
    assert notice['title'] == 'Thing: stands still'
    assert notice['body'] == one['text']
    assert notice['navigate'] == 'https://factory.example.com/'


def test_the_home_page_names_it_for_the_owner(
    hub: Hub, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(standstill, 'could_call', lambda store: True)  # the hub has only just started
    chain(hub.store)
    stands(hub.store, now())
    (shown,) = hub.web.get('/api/overview').json()['projects']
    assert shown['standstill']['text'] == told(hub.store)[0]['text']


@needs_chromium
def test_the_home_page_shows_the_standstill(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    overview = _overview([])
    words = 'Thing has stood still since 10:08. 6 tickets wait for T-1, which waits for your answer.'
    overview['projects'][0]['standstill'] = {'since': 0, 'text': words, 'at': 0, 'id': 'one'}
    page.js(f'window.load({json.dumps(overview)})')
    page.wait('!!document.querySelector(".standstill")')
    assert page.js('document.querySelector(".standstill").innerText') == words


def test_nothing_is_said_while_an_agent_works(store: Store, project: str) -> None:
    chain(store)
    working(store, 'T-5')
    stands(store, now())
    assert told(store) == []


def test_nothing_is_said_when_nothing_is_left_to_do(store: Store, project: str) -> None:
    box(store)
    projects.update(store, OWNER, 'thing', settings={'states': STATES})
    add(store, 'T-1')
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='done')
    add(store, 'T-2', state='idea')  # an idea: nobody works on it until it is ready
    stands(store, now())
    assert told(store) == []


def test_it_is_said_again_only_after_work_went_on_and_stopped_again(store: Store, project: str) -> None:
    chain(store)
    begun = now()
    stands(store, begun)
    standstill.tell(store, at=begun + 3 * LATER)
    assert len(told(store)) == 1  # still the same standstill
    id = working(store, 'T-5')
    standstill.tell(store, at=begun + 3 * LATER)
    assert told(store)[0]['over'] is not None
    sessions.end(store, id, 'ended')
    store.set('tickets', {'project': 'thing', 'key': 'T-5'}, session=None)
    later = now()
    standstill.tell(store, at=later + 60)
    assert len(told(store)) == 1  # it stopped just now
    standstill.tell(store, at=later + 60 + LATER)
    assert len(told(store)) == 2 and told(store)[1]['over'] is None
    subscribe(store)
    pipe = Pipe()
    assert push.send_due(store, pipe) == 1  # the one that is over is not sent


def test_a_machine_that_is_off_is_named_with_the_tickets_that_need_it(store: Store, project: str) -> None:
    box(store, has=['linux'])
    sessions.hello(store, 'mac', {'name': 'MacBook', 'agents': ['claude-code'], 'room': 2, 'has': ['macos']})
    store.run("UPDATE machines SET seen = 0 WHERE id = 'mac'")  # it is off
    for key in ('T-1', 'T-2', 'T-3'):
        add(store, key, needs=['macos'])
    add(store, 'T-9', state='idea')
    add(store, 'T-4', blocked_by=['T-9'])  # one ticket, that waits for an idea
    stands(store, now())
    (one,) = told(store)
    assert '3 tickets wait for a machine with macos, and MacBook is off.' in one['text']
    assert one['text'].index('MacBook is off') < one['text'].index('T-9')


FAILS = {'checking': {'steps': [COMMAND], 'back': 'building'}}


def flow_stuck(store: Store, keys: list[str], why: str = 'make: command not found') -> None:
    box(store)
    projects.update(
        store,
        OWNER,
        'thing',
        settings={'states': STATES, 'phases': FAILS, 'workers': {'building': 'builder'}},
    )
    for key in keys:
        add(store, key, state='checking')
        progress = {'state': 'checking', 'at': 0, 'stuck': 'checking', 'how': phases.UNABLE, 'why': why}
        store.set('tickets', {'project': 'thing', 'key': key}, phase_steps=progress)


def test_the_same_failure_on_two_tickets_is_one_fault_of_the_flow(store: Store, project: str) -> None:
    flow_stuck(store, ['T-1', 'T-2'])
    stands(store, now())
    (one,) = told(store)
    assert (
        'The step make check of Checking could not run for 2 tickets, each with the same cause:'
        ' make: command not found. This is a fault of the flow, not of each ticket.'
    ) in one['text']
    assert 'T-1' not in one['text']


def test_one_failure_is_the_fault_of_its_ticket(store: Store, project: str) -> None:
    flow_stuck(store, ['T-1'])
    stands(store, now())
    (one,) = told(store)
    assert (
        'T-1 is stuck: the step make check of Checking could not run: make: command not found.' in one['text']
    )
    assert 'fault of the flow' not in one['text']


@pytest.mark.parametrize('words', ["I can't now", 'Sorry, I cannot answer this now', 'ik kan nu niet'])
def test_an_answer_that_says_the_owner_cannot_now_leaves_the_question_open(
    store: Store, project: str, words: str
) -> None:
    id = owner_asked(store, '')
    with pytest.raises(Refused):
        asks.answer(store, OWNER, id, words)
    assert asks.get(store, id)['answered'] is None
    assert [a['id'] for a in asks.waiting(store, OWNER, 'thing')] == [id]
    asks.answer(store, OWNER, id, 'Not now: first the tests')  # an answer that chooses is one
    assert asks.get(store, id)['answered'] is not None
