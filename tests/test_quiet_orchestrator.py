"""What a session is called, and a quiet orchestrator: words reach it later, and it takes no place."""

from dataclasses import replace
from pathlib import Path

from conftest import clone_of_main
from test_orchestrator import BOX, does, now_there

from kairos import floor, projects, tickets
from kairos.runner.agents import Order
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.store import Store, now
from kairos.who import OWNER


def change(store: Store, id: str, **fields: object) -> None:
    agents = projects.get(store, 'thing')['settings']['agents']
    agents = [{**one, **fields} if one['id'] == id else one for one in agents]
    projects.update(store, OWNER, 'thing', settings={'agents': agents})


def quiet(store: Store) -> str:
    """The orchestrator was spoken with, and its turn is over."""
    floor.talk(store, OWNER, 'thing', 'Hello')
    does(store)
    id = now_there(store)['id']
    floor.heard(store, 'box', id, {'state': 'idle'})
    return id


# Names


def test_a_session_is_called_by_the_names_in_the_settings(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    projects.update(store, OWNER, project, name='The Thing')
    change(store, 'orchestrator', name='Chief')
    tickets.add(store, OWNER, project, 'Paint', key='T-1')
    id = floor.start(store, OWNER, project, 'T-1')['id']
    floor.talk(store, OWNER, project, 'Hello')
    names = {job['role']: job['called'] for job in floor.take(store, 'box')}
    assert names == {'orchestrator': 'The Thing - Chief', 'builder': 'The Thing - Builder - T-1'}
    assert floor.one_session(store, OWNER, id)['called'] == 'The Thing - Builder - T-1'
    change(store, 'orchestrator', name='Boss')
    floor.hello(store, 'box', BOX)  # it starts again
    assert 'The Thing - Boss' in [job['called'] for job in floor.take(store, 'box') if 'called' in job]


def test_a_name_is_never_taken_for_an_option(tmp_path: Path) -> None:
    name = '--dangerously-skip-permissions\n - X'
    main = clone_of_main(tmp_path / 'main')
    order = Order(
        '1' * 9, name, 'builder', 't', tmp_path, tmp_path, 'http://h', 'k', {}, {}, main=main, main_ref='HEAD'
    )
    command = ClaudeCode().command(order)
    assert command[command.index('--name') + 1] == 'dangerously-skip-permissions - X'
    command = ClaudeCode().command(replace(order, name=' -- '))
    assert command[command.index('--name') + 1] == 'builder'


# An orchestrator that is quiet


def test_one_that_gets_words_is_opened_by_those(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    id = quiet(store)
    floor.talk(store, OWNER, project, 'Are you there?')  # while its machine is off
    floor.hello(store, 'box', BOX)
    assert [(job['kind'], job['session']) for job in floor.take(store, 'box')] == [('say', id)]


def test_what_is_said_to_an_orchestrator_whose_machine_is_off_is_kept(store: Store, project: str) -> None:
    floor.hello(store, 'box', BOX)
    id = quiet(store)
    with store.change():
        store.run('UPDATE machines SET seen = ?', now() - 3600)
    floor.talk(store, OWNER, project, 'For later')
    assert now_there(store)['id'] == id
    floor.hello(store, 'box', BOX)
    (job,) = floor.take(store, 'box')
    assert (job['kind'], job['session']) == ('say', id) and 'For later' in job['text']


def test_a_quiet_orchestrator_takes_no_place(store: Store, project: str) -> None:
    floor.hello(store, 'box', {**BOX, 'room': 1})
    quiet(store)
    tickets.add(store, OWNER, project, 'Paint', key='T-1')
    assert floor.start(store, OWNER, project, 'T-1')['machine'] == 'box'
