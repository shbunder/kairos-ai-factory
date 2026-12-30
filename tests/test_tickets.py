import pytest
from conftest import AGENT

from kairos import projects, tickets, tickets_claim, tickets_move, tickets_write
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.floor import shared
from kairos.store import Store, now
from kairos.who import OWNER, Who


def seat(store: Store, id: str, role: str = 'builder', ticket: str | None = None) -> Who:
    """A session Kairos started, and who it is at the door."""
    store.add(
        'sessions', id=id, project='thing', ticket=ticket, machine='m', role=role, state='working', ours=1,
        started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', f'{role} {id}', 'thing', id)


def test_keys_count_on_from_the_highest(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Old one', key='T-7')
    tickets_write.add(store, OWNER, project, 'Another area', key='DATA-12')
    assert tickets_write.add(store, OWNER, project, 'New')['key'] == 'T-8'


def test_a_key_is_used_once(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    with pytest.raises(Refused, match='already is a ticket T-1'):
        tickets_write.add(store, OWNER, project, 'Two', key='T-1')


def test_a_closed_ticket_cannot_be_claimed(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'Two', key='T-2')
    store.set('tickets', {'project': project, 'key': 'T-2'}, state='done')
    with pytest.raises(Refused, match=r'T-2 is closed\.'):
        tickets_claim.claim(store, OWNER, project, 'T-2', 'by-hand-1')
    assert tickets.get(store, project, 'T-2')['session'] is None


def test_only_one_session_gets_a_ticket(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_claim.claim(store, AGENT, project, 'T-1', 'first')
    with pytest.raises(Refused, match='taken'):
        tickets_claim.claim(store, AGENT, project, 'T-1', 'second')
    ticket = tickets.get(store, project, 'T-1')
    assert (ticket['session'], ticket['state']) == ('first', 'building')


def test_a_blocked_ticket_cannot_start_until_the_other_closes(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'First', key='T-1', state='ready')
    tickets_write.add(store, OWNER, project, 'Second', key='T-2', state='ready', blocked_by=['T-1'])
    with pytest.raises(Refused, match='waits for T-1'):
        tickets_claim.claim(store, AGENT, project, 'T-2', 's')
    assert [t['key'] for t in tickets.ready(store, AGENT, project)] == ['T-1']
    tickets_move.move(store, OWNER, project, 'T-1', 'done')
    assert [t['key'] for t in tickets.ready(store, AGENT, project)] == ['T-2']


def test_a_full_state_takes_no_more(store: Store, project: str) -> None:
    projects.update(store, OWNER, project, settings={'at_most': {'building': 1}})
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, project, key, key=key)
    tickets_move.move(store, OWNER, project, 'T-1', 'building')
    with pytest.raises(Refused, match='Building is full: at most 1, now T-1'):
        tickets_move.move(store, OWNER, project, 'T-2', 'building')
    assert tickets.get(store, project, 'T-2')['state'] == 'idea'


def test_a_builder_moves_no_ticket_but_the_orchestrator_any(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, project, key, key=key)
    builder = seat(store, 'b', ticket='T-1')
    with pytest.raises(Refused, match='works on T-1'):
        tickets_move.move(store, builder, project, 'T-2', 'done')
    with pytest.raises(Refused, match='An agent does not move it'):
        tickets_move.move(store, builder, project, 'T-1', 'built')
    assert (
        tickets_move.move(store, seat(store, 'o', 'orchestrator'), project, 'T-2', 'ready')['state']
        == 'ready'
    )


def test_a_closed_ticket_lets_its_session_go(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', key='T-1')
    tickets_claim.claim(store, AGENT, project, 'T-1', 's')
    assert tickets_move.move(store, OWNER, project, 'T-1', 'done')['session'] is None


def test_an_edit_on_an_old_version_is_refused(store: Store, project: str) -> None:
    seen = tickets_write.add(store, OWNER, project, 'One', key='T-1')['version']
    tickets_write.edit(store, AGENT, project, 'T-1', seen, title='Better')
    with pytest.raises(Refused, match='changed while you were editing'):
        tickets_write.edit(store, OWNER, project, 'T-1', seen, title='Mine')
    assert tickets.get(store, project, 'T-1')['title'] == 'Better'


def test_a_ticket_is_put_between_two_others(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2', 'T-3'):
        tickets_write.add(store, OWNER, project, key, key=key)
    tickets_write.place(store, OWNER, project, 'T-3', 'T-2')
    assert [t['key'] for t in tickets.board(store, OWNER, project)] == ['T-1', 'T-3', 'T-2']
    tickets_write.place(store, OWNER, project, 'T-3', 'T-1')
    assert [t['key'] for t in tickets.board(store, OWNER, project)] == ['T-3', 'T-1', 'T-2']


def test_a_key_for_one_project_opens_no_other(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='for the project other only'):
        tickets.board(store, Who('agent', 'x', 'other'), project)


def test_a_session_cannot_loosen_its_own_rules(store: Store, project: str) -> None:
    with pytest.raises(Refused, match='rules it works under'):
        projects.update(store, seat(store, 'b'), project, settings={'at_most': {}})


def test_states_with_tickets_in_them_stay(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, project, 'One', state='ready')
    states = [s for s in projects.DEFAULTS['states'] if s['id'] != 'ready']
    with pytest.raises(Refused, match='still stand in: ready'):
        projects.update(store, OWNER, project, settings={'states': states})


@pytest.mark.parametrize(
    'url',
    [
        'git@github.com:Someone/Thing.git',
        'https://github.com/someone/thing',
        'ssh://git@github.com/someone/thing.git/',
        'https://token@github.com/someone/thing.git',
    ],
)
def test_a_project_is_found_by_any_spelling_of_its_repository(store: Store, project: str, url: str) -> None:
    found = projects.by_repo(store, url)
    assert found is not None
    assert found['id'] == project
    assert projects.by_repo(store, url.replace('hing', 'hings')) is None


def test_taking_a_ticket_over_clears_it_from_who_had_it(store: Store, project: str) -> None:
    tickets_write.add(store, OWNER, 'thing', 'Something', key='T-1', state='ready')
    seen = [{'id': name, 'state': 'idle', 'repo': 'github.com/someone/thing'} for name in ('old', 'new')]
    floor_sessions.report(
        store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5, 'sessions': seen}
    )
    tickets_claim.claim(store, AGENT, 'thing', 'T-1', 'old')
    tickets_move.move(store, OWNER, 'thing', 'T-1', 'ready')
    assert shared.session(store, 'old')['ticket'] is None
    tickets_claim.claim(store, AGENT, 'thing', 'T-1', 'old')
    store.run("UPDATE tickets SET session = NULL WHERE key = 'T-1'")
    tickets_claim.claim(store, AGENT, 'thing', 'T-1', 'new')
    assert (shared.session(store, 'old')['ticket'], shared.session(store, 'new')['ticket']) == (None, 'T-1')


def test_a_session_started_on_a_ticket_keeps_it(store: Store, project: str) -> None:
    for key in ('T-1', 'T-2'):
        tickets_write.add(store, OWNER, 'thing', key, key=key)
    seat(store, 'b', ticket='T-1')
    tickets_claim.claim(store, OWNER, project, 'T-1', 'b')  # what starting it did
    with pytest.raises(Refused, match='keeps it'):
        tickets_claim.claim(store, OWNER, project, 'T-2', 'b')
    with pytest.raises(Refused, match='keeps it'):
        tickets_claim.claim(store, AGENT, project, 'T-2', 'b')
    assert tickets.get(store, project, 'T-1')['session'] == 'b'
    assert tickets.get(store, project, 'T-2')['session'] is None
