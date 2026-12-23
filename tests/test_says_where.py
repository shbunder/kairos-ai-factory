"""A ticket says where it can run before a worker may start on it, when the project's machines differ in
system: needs of its own, or a listed area. `any` and an area listed with nothing say any machine."""

import re

import pytest
from conftest import AGENT, Hub, People, orchestrator, orchestrator_key

from kairos import bring, needs, projects, tickets, tickets_claim, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions, shared
from kairos.store import Store
from kairos.who import KAIROS, OWNER, Who

MAC = {'name': 'Mac', 'agents': ['claude-code'], 'room': 2, 'system': 'macOS 27.2', 'has': []}
BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 2, 'system': 'Ubuntu 24.04', 'has': []}


@pytest.fixture
def two(store: Store, project: str) -> str:
    """The case it is for: a Mac and a Linux server, and a project that names no need anywhere."""
    sessions.hello(store, 'mac', MAC)
    sessions.hello(store, 'box', BOX)
    return project


def idea(store: Store, project: str, key: str = 'T-1', **fields: object) -> None:
    tickets_write.add(store, OWNER, project, 'Work', key=key, **fields)


def ready(store: Store, who: Who, project: str, key: str = 'T-1') -> str:
    return tickets_move.move(store, who, project, key, 'ready')['state']


def refusal(store: Store, who: Who, project: str) -> str:
    with pytest.raises(Refused, match='does not say where it can run') as no:
        ready(store, who, project)
    assert tickets.get(store, project, 'T-1')['state'] == 'idea'
    return str(no.value)


def test_a_ticket_that_does_not_say_where_it_runs_is_not_made_ready(store: Store, two: str) -> None:
    idea(store, two, area='ios')
    refusal(store, orchestrator(store), two)


@pytest.mark.parametrize('words', [['macos'], ['any']])
def test_needs_of_its_own_say_where_it_runs(store: Store, two: str, words: list[str]) -> None:
    idea(store, two, needs=words)
    assert ready(store, orchestrator(store), two) == 'ready'


@pytest.mark.parametrize('words', [['macos'], []])
def test_the_needs_of_its_area_say_where_it_runs(store: Store, two: str, words: list[str]) -> None:
    idea(store, two, area='app')
    projects.set_area(store, OWNER, two, 'app', words)
    assert ready(store, orchestrator(store), two) == 'ready'


def test_a_ticket_added_where_a_worker_starts_says_it_too(store: Store, two: str) -> None:
    with pytest.raises(Refused, match='This ticket does not say where it can run'):
        tickets_write.add(store, AGENT, two, 'Work', state='ready')
    assert tickets_write.add(store, AGENT, two, 'Work', state='ready', needs=['any'])['state'] == 'ready'


def test_a_ticket_brought_in_from_an_earlier_board_says_it_too(store: Store, two: str) -> None:
    one = {'key': 'T-1', 'title': 'Work', 'state': 'ready'}
    who = Who('agent', 'a laptop', two)
    with pytest.raises(Refused, match='T-1 does not say where it can run'):
        bring.take(store, who, {'tickets': [one]})
    done = {'key': 'T-2', 'title': 'Old', 'state': 'done'}
    assert bring.take(store, who, {'tickets': [{**one, 'needs': ['any']}, done]})['tickets'] == 2


def test_a_claim_by_hand_takes_no_idea_that_does_not_say_it(store: Store, two: str) -> None:
    idea(store, two)
    with pytest.raises(Refused, match='does not say where it can run'):
        tickets_claim.claim(store, AGENT, two, 'T-1', 'mine')


def test_the_sentence_fits_who_asks(store: Store, two: str, people: People) -> None:
    idea(store, two, area='ios')
    lead = refusal(store, orchestrator(store), two)
    assert (
        'edit_ticket' in lead
        and 'set_area_needs' in lead
        and "['any']" in lead
        and 'its area ios, which is not listed' in lead
    )
    assert '[] is any machine' in lead
    by_hand = refusal(store, AGENT, two)
    assert 'edit_ticket' in by_hand and "['any']" in by_hand and 'ios is not listed' in by_hand
    assert 'set_area_needs' not in by_hand
    assert 'ask the orchestrator' in refusal(store, OWNER, two)
    people.invite('ada', **{two: 'member'})
    assert 'ask the owner' in refusal(store, people.who('ada'), two)


def test_a_ticket_in_no_area_is_not_told_of_an_area(store: Store, two: str) -> None:
    idea(store, two)
    assert 'area' not in refusal(store, orchestrator(store), two)


@pytest.mark.parametrize('second', [None, {**BOX, 'system': 'macOS 26.1'}, {**BOX, 'repos': ['else.com/*']}])
def test_nothing_is_asked_where_the_machines_are_of_one_system(
    store: Store, project: str, second: dict | None
) -> None:
    """One machine, two of the same system, or a second that does not take the project's repository."""
    projects.update(store, OWNER, project, repo='https://github.com/someone/thing.git')
    sessions.hello(store, 'mac', MAC)
    if second:
        sessions.hello(store, 'box', second)
    idea(store, project)
    assert ready(store, orchestrator(store), project) == 'ready'


def test_a_ticket_for_a_person_needs_no_machine(store: Store, two: str) -> None:
    idea(store, two, assignee='@owner')
    assert ready(store, OWNER, two) == 'ready'


def test_what_is_ready_already_goes_on_and_a_review_sends_back(store: Store, project: str) -> None:
    idea(store, project)
    ready(store, OWNER, project)  # before the second machine came
    sessions.hello(store, 'mac', MAC)
    sessions.hello(store, 'box', BOX)
    sessions.start(store, KAIROS, project, 'T-1')
    assert tickets.get(store, project, 'T-1')['state'] == 'building'
    for state in ('built', 'building', 'ready'):
        assert tickets_move.move(store, OWNER, project, 'T-1', state)['state'] == state


def test_any_is_no_program(store: Store, two: str) -> None:
    """No machine is asked for it, it takes the place of the area's needs, and it stands alone."""
    projects.set_area(store, OWNER, two, 'ios', ['xcodebuild'])
    idea(store, two, area='ios', needs=['any'])
    assert needs.in_use(store) == ['xcodebuild']
    ready(store, OWNER, two)
    one = sessions.start(store, OWNER, two, 'T-1')
    assert shared.session(store, one['id'])['machine'] in ('mac', 'box')
    with pytest.raises(Refused, match=re.escape('any stands alone')):
        tickets_write.edit(store, OWNER, two, 'T-1', needs=['any', 'docker'])


def test_no_machine_is_said_to_lack_any(hub: Hub, project: str) -> None:
    """Else the ticket is free for the same machine again, and such a start counts for no limit."""
    call = {'name': 'missing_program', 'arguments': {'program': 'any'}}
    told = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': call}
    accept = {'Accept': 'application/json, text/event-stream'}
    sessions.hello(hub.store, 'mac', MAC)
    answer = hub.web.post('/mcp/', json=told, headers={**orchestrator_key(hub.store), **accept})
    assert 'Name the program that is missing' in answer.text
