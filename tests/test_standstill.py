"""A project that stands still is said at once, and why (KAI-362): with tickets that could be worked on and no
work for half an hour, the hub says so once, on the home page and in one notice to the phone, with the cause
that frees the most tickets first. Nothing while work goes on, or with nothing left to do; again only after
work went on and stopped again. A machine that is off is named with the number of tickets that need it; the
same failure on two tickets is one fault of the flow. "I can't now" is no answer: the question stays open."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Hub
from test_asks_stay import Browser, _overview, browser, needs_chromium  # noqa: F401 (browser is a fixture)
from test_hands_out import add, box
from test_phase_steps import BOX, COMMAND, STATES, _finish, _flow, _head, _machine, _ticket
from test_push import Pipe, subscribe

from kairos import asks, projects, push, shares
from kairos.errors import Refused
from kairos.floor import phases, place, sessions, shared, standstill
from kairos.runner import command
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
    # The page takes the name away by these words (web/js/stands.js): it stands above them already.
    assert shown['standstill']['text'].startswith('Thing has stood still since ')


@needs_chromium
def test_the_home_page_shows_the_standstill(browser: Callable[..., Browser]) -> None:  # noqa: F811
    page = browser(390, 844)
    overview = _overview([])
    words = 'Thing has stood still since 10:08. 6 tickets wait for T-1, which waits for your answer.'
    overview['projects'][0]['standstill'] = {'since': 0, 'text': words, 'at': 0, 'id': 'one'}
    page.js(f'window.load({json.dumps(overview)})')
    page.wait('!!document.querySelector(".proj .says")')
    assert page.js('document.querySelector(".says").textContent') == words.replace(
        'Thing has stood still', 'Stands still'
    )
    assert page.js('document.querySelector("h1").textContent') == 'Thing stands still'


def test_nothing_is_said_while_an_agent_works(store: Store, project: str) -> None:
    chain(store)
    working(store, 'T-5')
    stands(store, now())
    assert told(store) == []


def test_a_command_of_another_project_is_no_work_of_this_one(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1')
    owner_asked(store, 'T-1')
    projects.create(store, OWNER, 'other', 'Other', 'OTH')
    job = shared._job(store, 'box', 'command', '', {'project': 'other', 'command': 'make check'})
    store.set('jobs', {'id': job}, state='taken', taken=now())
    stands(store, now())
    (one,) = [one for one in told(store) if one['project'] == 'thing']
    assert one['text'].split('. ', 1)[1] == 'T-1 waits for your answer.'


def test_news_that_is_only_to_be_seen_is_no_question_to_the_owner(store: Store, project: str) -> None:
    box(store)
    add(store, 'T-1', needs=['warp'])
    place.tell_needs(store)
    (news,) = store.all('SELECT * FROM asks')
    assert (news['ticket'], news['options'], news['answered']) == ('T-1', ['Seen'], None)
    stands(store, now())
    (one,) = told(store)
    said = one['text'].split('. ', 1)[1]
    assert said == 'T-1: No machine has warp: the ticket can start when one does.'


def test_nothing_is_said_when_nothing_is_left_to_do(store: Store, project: str) -> None:
    box(store)
    projects.update(store, OWNER, 'thing', settings={'states': STATES})
    add(store, 'T-1')
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, state='done')
    add(store, 'T-2', state='idea')  # an idea: nobody works on it until it is ready
    stands(store, now())
    assert told(store) == []


def pause(store: Store) -> None:
    """The owner puts the project at 0%: another one has the whole pie."""
    if not store.one("SELECT 1 FROM projects WHERE id = 'other'"):
        projects.create(store, OWNER, 'other', 'Other', 'OTH')
    shares.divide(store, OWNER, {'thing': 0, 'other': 100})


def test_a_project_the_owner_paused_does_not_stand_still(store: Store, project: str) -> None:
    chain(store)
    pause(store)
    stands(store, now())
    assert told(store) == []
    subscribe(store)
    assert push.send_due(store, Pipe()) == 0


def test_a_pause_ends_a_standstill_and_the_half_hour_counts_afresh_after_resume(
    store: Store, project: str
) -> None:
    chain(store)
    begun = now()
    stands(store, begun)
    pause(store)
    standstill.tell(store, at=begun + LATER + 60)
    assert told(store)[0]['over'] is not None and standstill.current(store, 'thing') is None
    subscribe(store)
    assert push.send_due(store, Pipe()) == 0  # it was not sent yet, and is over
    shares.divide(store, OWNER, {'thing': 50, 'other': 50})
    resumed = begun + 5 * LATER
    standstill.tell(store, at=resumed)
    standstill.tell(store, at=resumed + standstill.STANDS_FOR - 60)
    assert len(told(store)) == 1
    standstill.tell(store, at=resumed + LATER)
    assert len(told(store)) == 2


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


def mac_off(store: Store) -> None:
    box(store, has=['linux'])
    sessions.hello(store, 'mac', {'name': 'MacBook', 'agents': ['claude-code'], 'room': 2, 'has': ['macos']})
    store.run("UPDATE machines SET seen = 0 WHERE id = 'mac'")


def behind_a_question(store: Store, root: str, count: int) -> None:
    """So many tickets that wait for one with an open question to the owner."""
    add(store, root)
    owner_asked(store, root)
    for at in range(count):
        add(store, f'T-7{at}', blocked_by=[root])


def test_a_machine_that_is_off_is_one_cause_for_all_chains_that_wait_for_it(
    store: Store, project: str
) -> None:
    mac_off(store)
    for root in ('T-10', 'T-20', 'T-30', 'T-40'):  # 12 tickets, in four chains
        add(store, root, needs=['macos'])
        add(store, f'{root}1', needs=['macos'], blocked_by=[root])
        add(store, f'{root}2', needs=['macos'], blocked_by=[f'{root}1'])
    behind_a_question(store, 'T-1', 5)
    stands(store, now())
    text = told(store)[0]['text'].split('. ', 1)[1]
    assert text.startswith(
        '12 tickets wait for a machine with macos, and MacBook is off.'
        ' 5 tickets wait for T-1, which waits for your answer.'
    )
    assert 'T-10' not in text


def test_a_ticket_behind_a_session_on_a_machine_that_is_off_is_counted_with_it(
    store: Store, project: str
) -> None:
    mac_off(store)
    add(store, 'T-1')
    working(store, 'T-1', 'mac')
    add(store, 'T-2', blocked_by=['T-1'])
    stands(store, now())
    assert '2 tickets wait for MacBook, which is off.' in told(store)[0]['text']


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


def test_chains_that_end_in_the_same_fault_of_the_flow_are_one_cause(store: Store, project: str) -> None:
    flow_stuck(store, ['T-1', 'T-2'])
    for key, root in (('T-3', 'T-1'), ('T-4', 'T-3'), ('T-5', 'T-2')):
        add(store, key, blocked_by=[root])
    behind_a_question(store, 'T-9', 3)
    stands(store, now())
    text = told(store)[0]['text'].split('. ', 1)[1]
    assert text.startswith(
        'The step make check of Checking could not run for 2 tickets, each with the same cause:'
        ' make: command not found. This is a fault of the flow, not of each ticket. 3 more tickets wait for'
        ' them. 3 tickets wait for T-9'
    )
    assert 'wait for T-1' not in text and 'waits for T-2' not in text


def test_a_chain_that_ends_in_the_fault_of_one_ticket_keeps_its_name(store: Store, project: str) -> None:
    flow_stuck(store, ['T-1'])
    for key in ('T-2', 'T-3'):
        add(store, key, blocked_by=['T-1'])
    stands(store, now())
    text = told(store)[0]['text']
    assert '2 tickets wait for T-1, which is stuck: make: command not found' in text
    assert 'fault of the flow' not in text


def failed_thrice(store: Store, outputs: dict[str, str]) -> None:
    """The command of Checking fails the third time on each ticket, with the output of that ticket."""
    _machine(store, 'box', BOX)
    _flow(store)
    for key, output in outputs.items():
        _ticket(store, key, state='checking')
        _head(store, 'box', f'story/{key}', f'c-{key}')
        store.set('tickets', {'project': 'thing', 'key': key}, phase_steps={'fails': {'checking': 2}})
        phases.tick(store)
        _finish(store, 'box', 'failed', f'c-{key}', 'The command exited with code 1.', output)
        assert phases.stuck_in(store, 'thing', key)


def test_the_flow_stays_the_cause_when_the_owner_was_asked_about_each_ticket(
    store: Store, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow_stuck(store, ['T-1', 'T-2'])
    begun = now()
    stands(store, begun)
    before = told(store)[0]['text']
    for key in ('T-1', 'T-2'):  # nobody chose for it in half an hour
        raw = store.one('SELECT phase_steps FROM tickets WHERE key = ?', key)['phase_steps']
        store.set('tickets', {'project': 'thing', 'key': key}, phase_steps={**raw, 'since': begun - LATER})
    phases.ask_if_unchosen(store)
    assert len(asks.waiting(store, OWNER, 'thing')) == 2
    standstill.tell(store, at=begun + LATER + 60)
    (one,) = told(store)
    assert one['text'] == f'{before} You were asked what should happen to them.'
    assert 'fault of the flow' in one['text']
    owner_asked(store, 'T-1')  # another question about it: that one is the owner's
    standstill.tell(store, at=begun + LATER + 120)
    assert 'T-1 waits for your answer.' in told(store)[0]['text']


def test_two_failures_with_only_the_exit_code_in_common_are_no_fault_of_the_flow(
    store: Store, project: str
) -> None:
    end = '\n1 failed, 30 passed in 2.10s\nmake: *** [Makefile:3: check] Error 1'
    failed_thrice(
        store,
        {'T-1': f'FAILED tests/test_a.py::test_one{end}', 'T-2': f'FAILED tests/test_b.py::test_two{end}'},
    )
    stands(store, now())
    (one,) = told(store)
    assert 'fault of the flow' not in one['text']
    for key in ('T-1', 'T-2'):
        assert (
            f'{key} is stuck: the step make check of Checking failed three times:'
            ' The command exited with code 1.'
        ) in one['text']


def test_two_failures_without_any_output_are_no_fault_of_the_flow(store: Store, project: str) -> None:
    failed_thrice(store, {'T-1': '', 'T-2': ''})
    stands(store, now())
    assert 'fault of the flow' not in told(store)[0]['text']


def test_two_failures_with_the_same_end_of_the_output_are_one_fault_of_the_flow(
    store: Store, project: str
) -> None:
    line = 'on {} at 12:0{}:07: 3{} passed in 2.{}s\nOSError: no space left on device\nmake: *** Error 1'
    failed_thrice(store, {'T-1': line.format('story/T-1', 1, 1, 1), 'T-2': line.format('story/T-2', 2, 2, 2)})
    stands(store, now())
    (one,) = told(store)
    assert 'failed three times for 2 tickets, each with the same cause: The command exited' in one['text']
    assert 'ends the same each time: OSError: no space left on device.' in one['text']
    assert 'This is a fault of the flow, not of each ticket.' in one['text']


def test_a_line_number_is_no_difference_per_run() -> None:
    at = [
        standstill._trace({'key': 'T-1', 'branch': ''}, {'why': 'The command exited with code 1.', 'ends': e})
        for e in ('src/a.py:12: error', 'src/a.py:13: error', 'File "a.py", line 12', 'File "a.py", line 13')
    ]
    assert len(set(at)) == 4


def test_the_runner_says_a_bare_exit_code_as_the_hub_knows_it(tmp_path: Path) -> None:
    for how in ('exit 3', 'echo retry > "$KAIROS_RESULT"'):
        folder = tmp_path / str(len(how))
        spec = {'command': how, 'job': folder.name, 'commit': 'c', 'minutes': 1}
        said = command.wait(folder, command.start(folder, tmp_path, spec, {'PATH': '/usr/bin:/bin'}))
        assert standstill.NO_CAUSE.search(said['sentence'])


def test_the_step_that_failed_is_named_not_the_first(store: Store, project: str) -> None:
    _machine(store, 'box', BOX)
    second = {**COMMAND, 'command': 'make lint'}
    _flow(store, {'checking': {'steps': [COMMAND, second], 'back': 'building'}})
    _ticket(store, 'T-1', state='checking')
    _head(store, 'box', 'story/T-1', 'c1')
    store.set('tickets', {'project': 'thing', 'key': 'T-1'}, phase_steps={'fails': {'checking': 2}})
    phases.tick(store)
    _finish(store, 'box', 'success', 'c1')
    phases.tick(store)
    _finish(store, 'box', 'failed', 'c1', 'The command exited with code 1.')
    stands(store, now())
    assert 'the step make lint of Checking failed' in told(store)[0]['text']


@pytest.mark.parametrize(
    ('state', 'waiting', 'words'),
    [
        ('waiting', 'May it use the network?', 'waits for you: May it use the network?'),
        ('held', '', 'is held, and goes on when its machine has a free place.'),
    ],
)
def test_a_session_that_is_not_at_work_is_never_said_to_be(
    store: Store, project: str, state: str, waiting: str, words: str
) -> None:
    box(store)
    add(store, 'T-1')
    id = working(store, 'T-1')
    store.set('sessions', {'id': id}, state=state, waiting=waiting)
    for key in ('T-2', 'T-3'):
        add(store, key, blocked_by=['T-1'])
    stands(store, now())
    (one,) = told(store)
    assert f'2 tickets wait for T-1, whose session {words}' in one['text']
    assert f'T-1: its session {words}' in one['text']
    assert 'at work' not in one['text']


@pytest.mark.parametrize(
    'words',
    [
        'Can\u2019t access that session now',  # what the owner wrote on KAI-358
        "I can't now",
        "I can't now, maybe later",
        "I can't right now, ask me tomorrow",
        "I can't do it now, I am on holiday",
        "I can't look at this now because I'm in a meeting. I'll do it tonight",
        'Sorry, I cannot answer this now',
        'Right now I can\u2019t',
        'I have no time now',
        'Not now',
        'ik kan nu niet',
        'Ik kan er nu niet bij, morgen',
        'ik heb nu geen tijd',
    ],
)
def test_an_answer_that_says_the_owner_cannot_now_leaves_the_question_open(
    store: Store, project: str, words: str
) -> None:
    id = owner_asked(store, '')
    with pytest.raises(Refused):
        asks.answer(store, OWNER, id, words)
    assert asks.get(store, id)['answered'] is None
    assert [a['id'] for a in asks.waiting(store, OWNER, 'thing')] == [id]


@pytest.mark.parametrize(
    'words',
    [
        'Not now: first the tests',
        'Not now, tomorrow',
        "OK. I can't do it now",
        "I can't do it now, take the second one",
        "I can't test it now, go ahead without me",
        "I can't look now but yes",
        "I can't now. Yes",
        "We can't go live now",
        "I can't approve this now",
        "Can't you do it now?",
        "I can't do it now, I am in favour of the first",
        'I will never do that',
        "I can't",
        'tomorrow',
        'No',
    ],
)
def test_words_that_may_mean_something_else_are_an_answer(store: Store, project: str, words: str) -> None:
    id = owner_asked(store, '')
    asks.answer(store, OWNER, id, words)
    assert asks.get(store, id)['answer'] == words


@pytest.mark.parametrize('option', ['Not now', "I can't now", 'Later'])
def test_an_option_the_owner_picks_always_counts(store: Store, project: str, option: str) -> None:
    who = Who('agent', 's1', 'thing', 's1')
    for words in (option, option.lower()):
        id = asks.add(store, who, 'thing', 'May it go live?', '', ['Yes', option], '')['id']
        asks.answer(store, OWNER, id, words)
        assert asks.get(store, id)['answered'] is not None
