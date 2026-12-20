"""Gates: a ticket over other tickets, worked on once they all came as far as it stands."""

import pytest

from kairos import floor, tickets
from kairos.errors import Refused
from kairos.store import Store
from kairos.who import OWNER, Who, make_key, who_has

BOX = {'name': 'Box', 'agents': ['claude-code'], 'room': 5}
AGENT = Who('agent', 'a laptop')


def gate(store: Store, state: str = 'landed') -> None:
    for key in ('T-1', 'T-2'):
        tickets.add(store, OWNER, 'thing', 'Something', key=key, state='ready')
    tickets.add(store, OWNER, 'thing', 'The two together', key='G-1', type='gate', covers=['T-1', 'T-2'])
    tickets.move(store, OWNER, 'thing', 'G-1', 'ready')
    for key in ('T-1', 'T-2'):
        tickets.move(store, OWNER, 'thing', key, state)


def session_on(store: Store, key: str, role: str = '') -> Who:
    floor.hello(store, 'box', BOX)
    id = floor.start(store, OWNER, 'thing', key, role)['id']
    return who_has(store, make_key(store, 'agent', 'a session', 'thing', id)) or AGENT


def test_only_a_gate_covers_and_a_ticket_is_under_one_gate(store: Store, project: str) -> None:
    gate(store)
    with pytest.raises(Refused, match='Only a gate'):
        tickets.add(store, OWNER, 'thing', 'A story', covers=['T-1'])
    with pytest.raises(Refused, match='already under the gate G-1'):
        tickets.add(store, OWNER, 'thing', 'Another gate', type='gate', covers=['T-1'])
    with pytest.raises(Refused, match='not gates'):
        tickets.add(store, OWNER, 'thing', 'A gate over a gate', type='gate', covers=['G-1'])
    row = {t['key']: t for t in tickets.board(store, OWNER, 'thing')}
    assert row['T-1']['gate'] == 'G-1' and row['G-1']['covers'] == ['T-1', 'T-2']


def test_a_gate_waits_until_all_under_it_came_as_far(store: Store, project: str) -> None:
    gate(store, 'building')
    with pytest.raises(Refused, match='G-1 waits for T-1, T-2'):
        tickets.move(store, OWNER, 'thing', 'G-1', 'landed')
    tickets.move(store, OWNER, 'thing', 'T-1', 'landed')
    with pytest.raises(Refused, match='G-1 waits for T-2'):
        tickets.move(store, OWNER, 'thing', 'G-1', 'landed')
    tickets.move(store, OWNER, 'thing', 'T-2', 'landed')
    assert tickets.move(store, OWNER, 'thing', 'G-1', 'landed')['state'] == 'landed'
    assert tickets.full(store, OWNER, 'thing', 'G-1')['waits_for'] == []


def test_a_ticket_under_a_gate_closes_only_with_it(store: Store, project: str) -> None:
    gate(store)
    with pytest.raises(Refused, match='closes with it'):
        tickets.move(store, AGENT, 'thing', 'T-1', 'done')
    tickets.move(store, OWNER, 'thing', 'G-1', 'landed')
    tickets.move(store, AGENT, 'thing', 'G-1', 'done', 'All ten tasks passed')
    states = {t['key']: t['state'] for t in tickets.board(store, OWNER, 'thing')}
    assert states == {'T-1': 'done', 'T-2': 'done', 'G-1': 'done'}
    assert tickets.full(store, OWNER, 'thing', 'T-1')['activity'][0]['text'] == 'Done: its gate G-1 passed'


def test_a_gate_does_not_pass_before_all_under_it_are_through(store: Store, project: str) -> None:
    gate(store, 'building')
    with pytest.raises(Refused, match='waits for'):
        tickets.move(store, OWNER, 'thing', 'G-1', 'done')
    tickets.move(store, OWNER, 'thing', 'G-1', 'dropped')  # giving it up frees what was under it
    assert tickets.move(store, AGENT, 'thing', 'T-1', 'done', 'It works')['state'] == 'done'


def test_a_gate_gets_the_role_for_where_it_stands(store: Store, project: str) -> None:
    gate(store)
    floor.hello(store, 'box', BOX)
    with pytest.raises(Refused, match='No role works on a gate that stands in Ready'):
        floor.start(store, OWNER, 'thing', 'G-1')
    tickets.move(store, OWNER, 'thing', 'G-1', 'landed')
    one = floor.start(store, OWNER, 'thing', 'G-1')
    assert (one['role'], one['branch']) == ('tester', 'gate/G-1')
    prompt = floor.take(store, 'box')[0]['prompt']
    assert 'This ticket is a gate. Under it:\n- T-1 (landed, branch none): Something' in prompt


def test_nobody_starts_on_a_gate_that_waits(store: Store, project: str) -> None:
    gate(store, 'building')
    tickets.move(store, OWNER, 'thing', 'T-1', 'landed')
    store.run("UPDATE tickets SET state = 'landed' WHERE key = 'G-1'")  # as if it stood there already
    floor.hello(store, 'box', BOX)
    with pytest.raises(Refused, match='G-1 waits for T-2'):
        floor.start(store, OWNER, 'thing', 'G-1')
    tickets.move(store, OWNER, 'thing', 'T-2', 'landed')
    assert floor.start(store, OWNER, 'thing', 'G-1')['state'] == 'queued'


def test_who_works_on_a_gate_moves_what_is_under_it_and_nothing_else(store: Store, project: str) -> None:
    gate(store, 'built')
    tickets.add(store, OWNER, 'thing', 'Not under it', key='T-9', state='ready')
    tickets.move(store, OWNER, 'thing', 'G-1', 'built')
    lander = session_on(store, 'G-1', 'reviewer')
    assert tickets.move(store, lander, 'thing', 'T-1', 'landed')['state'] == 'landed'
    with pytest.raises(Refused, match='This session works on G-1'):
        tickets.move(store, lander, 'thing', 'T-9', 'building')
    with pytest.raises(Refused, match='Only the orchestrator and people'):
        tickets.edit(store, lander, 'thing', 'G-1', covers=['T-1', 'T-2', 'T-9'])
    found = tickets.add(store, lander, 'thing', 'It breaks', type='finding', under='G-1')
    assert tickets.full(store, OWNER, 'thing', 'G-1')['covers'] == ['T-1', 'T-2', found['key']]
    assert tickets.full(store, OWNER, 'thing', 'G-1')['waits_for'] == [found['key']]


def test_taking_a_ticket_over_clears_it_from_who_had_it(store: Store, project: str) -> None:
    tickets.add(store, OWNER, 'thing', 'Something', key='T-1', state='ready')
    seen = [{'id': name, 'state': 'idle', 'repo': 'github.com/someone/thing'} for name in ('old', 'new')]
    floor.report(store, 'box', {**BOX, 'sessions': seen})
    tickets.claim(store, AGENT, 'thing', 'T-1', 'old')
    tickets.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert floor.session(store, 'old')['ticket'] is None
    tickets.claim(store, AGENT, 'thing', 'T-1', 'old')
    store.run("UPDATE tickets SET session = NULL WHERE key = 'T-1'")
    tickets.claim(store, AGENT, 'thing', 'T-1', 'new')
    assert (floor.session(store, 'old')['ticket'], floor.session(store, 'new')['ticket']) == (None, 'T-1')


def test_a_finding_goes_under_the_gate_that_found_it(store: Store, address: str, project: str) -> None:
    from test_agents_door import use

    gate(store)
    key = make_key(store, 'agent', 'laptop')
    made = use(address, key, 'add_ticket', project='thing', title='It breaks', type='finding', gate='G-1')
    assert tickets.get(store, 'thing', 'G-1')['covers'] == ['T-1', 'T-2', made['key']]
    assert use(address, key, 'ticket', project='thing', key=made['key'])['state'] == 'idea'
