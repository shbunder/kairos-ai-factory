"""An architect asks for a challenge of a document. A challenger is a session with no ticket: it gets the
document and the question, and nothing of the conversation. It runs on a machine of the person whose architect
asked, under the same places and sessions-per-day limits as every session. It changes nothing: its key may
read, and nothing more. Its words come back to that architect as its findings. Only an architect may ask, and
an architect starts no other kind of session.
"""

from collections.abc import Callable

import pytest
from conftest import Floor, until
from test_leads import BOX, does

from kairos import crew, docs, floor, projects, tickets
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, Who, make_key, who_has

DOCUMENT = 'decisions/one'
BODY = 'We store the sessions in one table.'
QUESTION = 'Is one table right here?'
FINDINGS = 'The table grows without limit: nothing removes a session row.'


@pytest.fixture
def leads(store: Store, project: str) -> str:
    floor.hello(store, 'box', BOX)
    docs.save(store, OWNER, project, DOCUMENT, BODY)
    return project


def lead_session(store: Store, role: str, person: str = '', machine: str = 'box') -> str:
    """A lead's session, as the owner's or a member's conversation started it."""
    id = f'{role}-{person or "owner"}'
    floor._add_session(store, OWNER, id, 'thing', machine, role, role, '', lead_of=person)
    return id


def as_session(id: str, person: str = '') -> Who:
    """The key of a session as the hub reads it: what is behind it is its person."""
    roles = {'thing': 'member'} if person else {}  # what who_has gives a key of a member
    return Who('agent', 'architect', 'thing', id, people=(person,) if person else (), roles=roles)


def finish(store: Store, id: str, words: str) -> None:
    """The challenger says its words, and its program ends."""
    floor.heard(store, 'box', id, {'lines': [{'kind': 'said', 'text': words}], 'state': 'idle', 'took': []})
    floor.end(store, id, 'ended')


# It goes through


def test_the_challenger_is_given_the_document_and_the_question_and_nothing_of_the_conversation(
    store: Store, leads: str
) -> None:
    architect = lead_session(store, 'architect')
    floor.talk(store, OWNER, 'thing', 'SECRET WORDS of the conversation', 'architect')
    does(store)
    one = floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)
    assert one['machine'] == 'box' and one['state'] == 'queued'
    told = does(store)
    prompt = told['challenger']
    assert BODY in prompt and QUESTION in prompt and DOCUMENT in prompt
    assert 'SECRET WORDS' not in prompt
    assert floor.session(store, one['id'])['ticket'] is None  # no ticket, no branch


def test_the_findings_reach_the_architect_as_the_words_of_the_challenger(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    one = floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)
    does(store)
    finish(store, one['id'], FINDINGS)
    said = [(m['who'], m['text']) for m in floor.thread(store, OWNER, 'thing', 'architect')]
    assert ('challenger', FINDINGS) in said


def test_a_challenger_on_a_machine_of_its_persons_architect_only(store: Store, leads: str) -> None:
    ben = crew.invite(store, OWNER, 'ben@example.com', 'Ben')['id']
    crew.let_into(store, OWNER, ben, 'thing', 'member')
    architect = lead_session(store, 'architect', person=ben, machine='box')
    # The owner's machine is not Ben's: with only that one, there is no machine for Ben's architect.
    with pytest.raises(Refused, match='yours'):
        floor.challenge(store, as_session(architect, ben), 'thing', DOCUMENT, QUESTION)
    make_key(store, 'machine', 'ben-box', person=ben)
    floor.hello(store, 'ben-box', {'name': 'Ben box', 'agents': ['claude-code'], 'room': 1})
    one = floor.challenge(store, as_session(architect, ben), 'thing', DOCUMENT, QUESTION)
    assert one['machine'] == 'ben-box'
    assert ben in floor.session(store, one['id'])['people']


# The rules


def test_only_an_architect_asks_for_a_challenge(store: Store, leads: str) -> None:
    product = lead_session(store, 'product')
    with pytest.raises(Refused):
        floor.challenge(store, as_session(product), 'thing', DOCUMENT, QUESTION)  # another lead
    with pytest.raises(Refused):
        floor.challenge(store, OWNER, 'thing', DOCUMENT, QUESTION)  # not a session at all


def test_an_architect_is_refused_every_other_kind_of_session(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    with pytest.raises(Refused):
        floor.start(store, as_session(architect), 'thing', 'T-1', role='builder')
    with pytest.raises(Refused):
        crew.may_start('architect', 'builder')
    with pytest.raises(Refused):
        crew.may_start('product', crew.CHALLENGER)


def test_the_limit_on_sessions_a_day_holds_for_a_challenger(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    projects.update(store, OWNER, 'thing', settings={'sessions_per_day': 2})  # the architect is one of them
    floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)
    with pytest.raises(Refused, match='at most 2'):
        floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)


def test_the_places_on_a_machine_hold_for_a_challenger(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)  # the one place of the box
    with pytest.raises(Refused, match='full'):
        floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)


def test_a_challenger_changes_nothing(store: Store, leads: str) -> None:
    architect = lead_session(store, 'architect')
    one = floor.challenge(store, as_session(architect), 'thing', DOCUMENT, QUESTION)
    key = make_key(store, 'agent', 'challenger', 'thing', session=one['id'])
    who = who_has(store, key)
    assert who is not None and who.reads_only
    assert docs.get(store, who, 'thing', DOCUMENT)['body'] == BODY  # it reads
    with pytest.raises(Refused):
        docs.save(store, who, 'thing', 'decisions/two', 'New.')
    with pytest.raises(Refused):
        floor.ask_lead(store, who, 'thing', 'architect', 'What now?')
    with pytest.raises(Refused):
        floor.say(store, who, architect, 'Hello')


# With the stand-in: the architect's words, the challenger's session and the findings, through the runner


def test_with_the_stand_in_an_architect_gets_its_challenge_and_the_findings_come_back(
    go: Callable[..., Floor],
) -> None:
    it = go()
    docs.save(it.store, OWNER, 'thing', DOCUMENT, BODY)
    floor.talk(it.store, OWNER, 'thing', 'please challenge it', 'architect')

    def said() -> list[tuple[str, str]]:
        return [(m['who'], m['text']) for m in floor.thread(it.store, OWNER, 'thing', 'architect')]

    until(lambda: any(who == 'challenger' for who, _ in said()))
    findings = next(text for who, text in said() if who == 'challenger')
    assert 'I was given the document' in findings and 'conversation' not in findings
    named = [
        one for one in it.started() if one['args'][one['args'].index('--name') + 1].endswith('Challenger')
    ]
    (challenger,) = named
    tools = challenger['args'][challenger['args'].index('--tools') + 1].split(',')
    assert not {'Bash', 'Edit', 'Write'} & set(tools)  # it reads: no shell, no editor


def test_with_the_stand_in_an_architect_is_refused_a_builder(go: Callable[..., Floor]) -> None:
    it = go()
    tickets.add(it.store, OWNER, 'thing', 'Work', key='T-1', state='ready')
    floor.talk(it.store, OWNER, 'thing', 'please start a builder', 'architect')
    until(
        lambda: any('hand out work' in m['text'] for m in floor.thread(it.store, OWNER, 'thing', 'architect'))
    )
    assert not any(one['role'] == 'builder' for one in it.store.all('SELECT role FROM sessions'))
