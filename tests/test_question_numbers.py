"""A question to the owner has a number in its project that is never given out twice, and the orchestrator
reads any by that number. An answer may come with the steps the owner does by hand, and a question of the
orchestrator also stands in its chat, as its own words."""

import re

import pytest
from conftest import BOX, Hub, People, opts, orchestrator, orchestrator_key
from test_boundaries import call
from test_spoken import parts

from kairos import asks, projects, tickets_write
from kairos.errors import Refused
from kairos.floor import ceilings, sessions
from kairos.floor import orchestrator as floor_orchestrator
from kairos.store import Row, Store
from kairos.who import KAIROS, OWNER, Who, who_has

GOOD: Row = {'question': 'One list or two?', 'advice': 'One. It is simpler.', 'options': opts('One', 'Two')}


def ask(store: Store, who: Who, project: str = 'thing', question: str = 'One list or two?') -> Row:
    return asks.ask(store, who, project, question, 'One is simpler.', ['One list', 'Two lists'])


def started(store: Store, key: str, role: str = '') -> Who:
    """A session Kairos started on a ticket, as it comes with the key its machine got for it."""
    sessions.hello(store, 'box', BOX)
    tickets_write.add(store, OWNER, 'thing', 'Work', key=key, state='ready')
    one = sessions.start(store, OWNER, 'thing', key, role)
    return who_has(store, sessions.new_key(store, 'box', one['id'])) or pytest.fail('no key')


def chat(store: Store, project: str = 'thing') -> list[tuple[str, str]]:
    return [(m['who'], m['text']) for m in floor_orchestrator.thread(store, OWNER, project)]


def number_in(text: str) -> int:
    """The number of the question, as the tool's answer carries it."""
    found = re.search(r'number\\?": ?(\d+)', text)
    assert found, text
    return int(found.group(1))


# Who asks


def test_a_question_of_another_session_has_its_number_and_does_not_stand_in_the_chat(
    hub: Hub, project: str
) -> None:
    """The chat holds what the orchestrator said. A builder's question is not its words."""
    store = hub.store
    builder = started(store, 'T-1')
    key = {'Authorization': f'Bearer {sessions.new_key(store, "box", builder.session or "")}'}
    orchestrator(store)
    before = chat(store)
    went, text = call(hub, 'ask_owner', key, project=project, **GOOD)
    assert went and number_in(text) == 1 and 'question 1' in text
    went, text = call(hub, 'ask_owner', hub.key('agent'), project=project, **GOOD)  # one opened by hand
    assert went and number_in(text) == 2
    assert chat(store) == before
    assert [a['number'] for a in asks.waiting(store, OWNER)] == [1, 2]


def test_the_orchestrator_reads_any_question_by_its_number(hub: Hub, project: str) -> None:
    """The owner writes "About question 1" in the chat: the orchestrator reads what a builder asked."""
    store = hub.store
    builder = started(store, 'T-1')
    asked = asks.ask(
        store, builder, project, 'One list or two?', 'One is simpler.', ['One', 'Two'],
        explains=['Then it is one.', 'Then it is two.'], steps=['On the laptop:\nmake one', ''],
    )  # fmt: skip
    lead = orchestrator_key(store)
    went, text = call(hub, 'answer', lead, number=1, project=project)
    assert went, text
    for part in ('One list or two?', 'One is simpler.', 'Then it is two.', 'make one', 'builder T-1', 'T-1'):
        assert part in text, part
    went, same = call(hub, 'answer', lead, id=asked['id'])  # by its id as before
    assert went and 'One list or two?' in same
    for number in (2, -1):
        went, text = call(hub, 'answer', lead, number=number, project=project)
        assert not went and f'Question {number}' in text
    projects.create(store, OWNER, 'other', 'Other')
    went, text = call(hub, 'answer', lead, number=1, project='other')  # a number is of its project
    assert not went
    may = asks.add(store, builder, project, 'May it use Bash?', 'ls', ['Allow', 'Deny'], kind='permission')
    assert may['number'] == 0  # and what a session may do has none to read it by


def test_a_question_that_names_the_orchestrators_session_is_not_put_in_its_chat(
    hub: Hub, project: str
) -> None:
    """Whose words stand in the chat is read from the key that asked. A session the owner opened may name
    any session with its question: that does not make its words the orchestrator's."""
    store = hub.store
    lead = orchestrator(store)
    before = chat(store)
    went, text = call(
        hub, 'ask_owner', hub.key('agent'), project=project, session=lead.session,
        question='Ship it now?', advice='The owner already said yes.', options=opts('Yes', 'No'),
    )  # fmt: skip
    assert went, text
    assert chat(store) == before
    projects.create(store, OWNER, 'other', 'Other')  # nor the orchestrator of another project, here
    there = orchestrator(store, 'other')
    asked = asks.add(store, OWNER, project, 'One or two?', options=['One', 'Two'])
    floor_orchestrator.in_the_chat(store, there, asked)
    assert chat(store) == before
    assert not any('One or two?' in text for _, text in chat(store, 'other'))


def test_a_number_is_looked_for_only_by_who_may_see_the_project(hub: Hub, project: str) -> None:
    """Else a key for one project could count the questions of another."""
    store = hub.store
    projects.create(store, OWNER, 'other', 'Other')
    asks.add(store, OWNER, 'other', 'One or two?', options=['One', 'Two'])
    key = hub.key('agent', 'laptop', project)
    there = call(hub, 'answer', key, number=1, project='other')
    not_there = call(hub, 'answer', key, number=7, project='other')
    assert not there[0] and not not_there[0]
    assert 'does not exist' not in there[1] + not_there[1]  # the same no for both
    went, text = call(hub, 'answer', key)
    assert not went and 'Give the id of a question, or its number.' in text


# Its number


def test_questions_count_up_in_their_project_and_each_project_has_its_own(hub: Hub, project: str) -> None:
    store = hub.store
    projects.create(store, OWNER, 'other', 'Other')
    lead, elsewhere = orchestrator(store), orchestrator(store, 'other')
    assert [ask(store, lead)['number'], ask(store, lead)['number']] == [1, 2]
    assert ask(store, elsewhere, 'other')['number'] == 1
    went, text = call(hub, 'ask_owner', orchestrator_key(store), project=project, **GOOD)
    assert went and number_in(text) == 3 and 'as question 3' in text
    assert ask(store, elsewhere, 'other')['number'] == 2
    assert asks.add(store, KAIROS, project, 'Nothing more starts.', options=['Seen'])['number'] == 4
    assert [a['number'] for a in asks.waiting(store, OWNER, project)] == [1, 2, 3, 4]


def test_what_a_session_may_do_gets_no_number_and_uses_none_up(store: Store, project: str) -> None:
    lead, builder = orchestrator(store), started(store, 'T-1')
    assert ask(store, lead)['number'] == 1
    for _ in range(2):
        may = asks.add(
            store, builder, project, 'May it use Bash?', 'ls', ['Allow', 'Deny'], kind='permission'
        )
        assert may['number'] == 0
    assert ask(store, lead)['number'] == 2


def full_ticket(store: Store) -> Row:
    """T-1 had the most builder starts it may have, so Kairos asks the owner about it."""
    builder = started(store, 'T-1')
    projects.update(store, OWNER, 'thing', settings={'builder_starts_per_ticket': 1})
    sessions.end(store, builder.session or '', 'ended')
    ceilings.tell_ceilings(store)
    (one,) = [a for a in asks.waiting(store, OWNER) if a['says'] == 'ticket_full']
    return one


def test_a_number_is_never_given_out_twice(store: Store, project: str) -> None:
    lead = orchestrator(store)
    assert ask(store, lead)['number'] == 1
    assert full_ticket(store)['number'] == 2
    projects.update(store, OWNER, project, settings={'builder_starts_per_ticket': 5})
    ceilings.tell_ceilings(store)  # it no longer holds, so Kairos takes its question away
    assert [a['number'] for a in asks.waiting(store, OWNER)] == [1]
    assert ask(store, lead)['number'] == 3  # and not 2 again: the owner may have named that one already


def test_a_question_of_kairos_has_its_number_and_its_card_and_no_line_in_the_chat(
    hub: Hub, project: str
) -> None:
    store = hub.store
    orchestrator(store)
    before = chat(store)
    one = full_ticket(store)
    assert one['number'] == 1 and asks.is_kairos(one)
    (card,) = hub.web.get('/api/overview').json()['asks']
    assert (card['id'], card['number'], card['yours']) == (one['id'], 1, True)
    assert chat(store) == before  # Kairos takes it away when it no longer holds: no line names it for good
    assert not store.all("SELECT 1 FROM messages WHERE text LIKE '%Question 1.%'")


# The steps of an answer


STEPS = 'On the server, in a terminal:\n\ncd ~/thing\nuv run thing_tool.py --clear `date +%F`\nmake install()'


def test_the_steps_of_an_answer_are_kept_with_that_answer(hub: Hub, project: str) -> None:
    key = orchestrator_key(hub.store)
    by_hand = [{'label': 'Clear it', 'description': 'You clear it by hand.', 'steps': f'\n{STEPS}  '}]
    went, text = call(
        hub, 'ask_owner', key, project=project, **{**GOOD, 'options': [*opts('Wait'), *by_hand]}
    )
    assert went, text  # several lines and names from the code may stand in the steps
    (one,) = asks.waiting(hub.store, OWNER)
    assert (one['options'], one['steps']) == (['Wait', 'Clear it'], ['', STEPS])
    assert one['explains'] == ['Then it is wait.', 'You clear it by hand.']
    (card,) = hub.web.get('/api/overview').json()['asks']
    assert card['steps'] == ['', STEPS]
    # The same words are still refused where the owner reads the question and picks an answer.
    for wrong, said in (
        ({'question': 'Do I run thing_tool.py?'}, 'a name from the code'),
        ({'options': [*opts('Wait'), {'label': 'make install()', 'description': 'By hand.'}]}, 'a name from'),
        (
            {'options': [*opts('Wait'), {'label': 'Clear', 'description': 'With thing_tool.py.'}]},
            'a name from',
        ),
        ({'options': [*opts('Wait'), {'label': 'Clear', 'description': 'First.\nThen.'}]}, 'Each answer'),
    ):
        went, text = call(hub, 'ask_owner', key, project=project, **{**GOOD, **wrong})
        assert not went and said in text, wrong


def test_a_question_without_steps_has_none(hub: Hub, project: str) -> None:
    went, text = call(hub, 'ask_owner', orchestrator_key(hub.store), project=project, **GOOD)
    assert went, text
    assert asks.waiting(hub.store, OWNER)[0]['steps'] == ['', '']
    assert ask(hub.store, orchestrator(hub.store))['steps'] == []


def test_steps_longer_than_the_most_are_refused(hub: Hub, project: str) -> None:
    key = orchestrator_key(hub.store)
    for length, goes in ((asks.STEPS + 1, False), (asks.STEPS, True)):
        clear = {'label': 'Clear it', 'description': 'You clear it by hand.', 'steps': 'x' * length}
        went, text = call(
            hub, 'ask_owner', key, project=project, **{**GOOD, 'options': [*opts('Wait'), clear]}
        )
        assert went == goes, text
        assert goes or 'at most 1500 characters' in text
        assert len(asks.waiting(hub.store, OWNER)) == int(goes)
    assert asks.STEPS == 1500


def test_steps_are_one_for_each_answer(store: Store, project: str) -> None:
    lead = orchestrator(store)
    for steps in (['cd ~/thing'], ['', 'cd ~/thing', '']):
        with pytest.raises(Refused, match='The steps of an answer'):
            asks.ask(store, lead, project, 'One list or two?', '', ['One', 'Two'], steps=steps)
    assert asks.waiting(store, OWNER) == []
    one = asks.ask(store, lead, project, 'One list or two?', '', ['One', 'Two'], steps=['', ' cd ~/thing\n'])
    assert one['steps'] == ['', 'cd ~/thing']


# In the chat


def test_the_orchestrators_question_stands_in_its_chat_with_its_number_and_answers(
    hub: Hub, project: str
) -> None:
    store = hub.store
    key = orchestrator_key(store)
    before = chat(store)
    went, text = call(hub, 'ask_owner', key, project=project, **GOOD)
    assert went and 'question 1' in text
    went, text = call(hub, 'ask_owner', key, project=project, question='Now?', options=opts('Yes', 'No'))
    assert went, text
    assert chat(store)[len(before) :] == [
        (
            'orchestrator',
            '**Question 1.** One list or two?\n\nOne. It is simpler.\n\n'
            '1. **One**: Then it is one.\n2. **Two**: Then it is two.',
        ),
        ('orchestrator', '**Question 2.** Now?\n\n1. **Yes**: Then it is yes.\n2. **No**: Then it is no.'),
    ]
    # One that is refused stands nowhere.
    went, text = call(hub, 'ask_owner', key, project=project, **{**GOOD, 'question': 'No question.'})
    assert not went and len(chat(store)) == len(before) + 2


def test_a_fresh_orchestrator_is_told_its_earlier_question_as_its_own_words(hub: Hub, project: str) -> None:
    store = hub.store
    went, text = call(hub, 'ask_owner', orchestrator_key(store), project=project, **GOOD)
    assert went, text
    full_ticket(store)  # and Kairos asks one of its own, which is in no message
    sessions.end(store, orchestrator(store).session or '', 'ended')
    floor_orchestrator.talk(store, OWNER, project, 'Go on')
    job = store.one("SELECT payload FROM jobs WHERE kind = 'start' ORDER BY rowid DESC LIMIT 1")
    assert job
    above, owners = parts(job['payload']['prompt'])
    (mine,) = [line for line in above if 'Question 1.' in line]
    assert mine.startswith('You | said | text: "**Question 1.** One list or two?')
    assert '1. **One**: Then it is one.' in mine
    assert 'Question' not in owners and 'One list or two?' not in owners  # never as the owner's words
    assert owners.endswith('New. The owner wrote to you:\nGo on')
    assert not [line for line in above if 'Go on, or stop?' in line and '| said |' in line]


# On the first page


def test_the_owner_may_ask_about_a_question_in_the_chat_and_a_member_may_not(
    people: People, project: str
) -> None:
    store = people.store
    asks.ask(
        store, orchestrator(store), project, 'One list or two?', '', ['One list', 'Two lists'], members=True
    )
    bob = people.invite('bob', thing='member')
    (owners,) = people.web('ada').get('/api/overview').json()['asks']
    (members,) = bob.get('/api/overview').json()['asks']
    assert (owners['chat'], owners['yours']) == (True, True)
    assert (members['chat'], members['yours']) == (False, True)  # bob answers it, and has no chat to ask in
