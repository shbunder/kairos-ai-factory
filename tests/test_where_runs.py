"""Where work runs, one rule: a session goes to the machine asked for, else its agent's, else the project's,
else the first that is on, that takes the repository and has a place. Work that needs the factory's tools
(the orchestrator, a challenge, a session on the Horae) runs on its machine with that machine's own program,
never in a place outside it. Only a worker on a ticket goes to a place outside its machine. No cloud starts.
"""

import pytest

from kairos import docs, projects, schedule, tickets_write
from kairos.errors import Refused
from kairos.floor import machines, scene, shared
from kairos.floor import orchestrator as floor_orchestrator
from kairos.floor import place as floor_place
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, now
from kairos.who import OWNER

PLACE = "Claude's cloud"
WHERE = {
    'claude-code': {'far': False, 'place': ''},
    'claude-cloud': {'far': True, 'place': PLACE},
}
BOX = {'name': 'Box', 'agents': ['claude-code', 'claude-cloud'], 'where': WHERE, 'room': 5}
CLOUD_ONLY = {'name': 'Cloud', 'agents': ['claude-cloud'], 'where': {'claude-cloud': WHERE['claude-cloud']}}
ROLE = 'docs-check'
DOCUMENT = 'decisions/one'


def _settings(store: Store, project: str) -> dict:
    return projects.get(store, project)['settings']


def _set(store: Store, project: str, **settings: object) -> None:
    projects.update(store, OWNER, project, settings=settings)


def _builder_on(store: Store, project: str, machine: str) -> None:
    agents = _settings(store, project)['agents']
    _set(
        store,
        project,
        agents=[{**one, 'machine': machine} if one['id'] == 'builder' else one for one in agents],
    )


def _agent(store: Store, id: str, project: str) -> str:
    return floor_place._running_agent(store, shared.session(store, id), _settings(store, project))


def _place(store: Store, id: str, project: str) -> str:
    return next(s for s in floor_sessions.sessions(store, OWNER, project) if s['id'] == id)['place']


def _line(store: Store, project: str) -> str:
    """One session on the Horae whose time has come, with its brief; no ticket."""
    docs.save(store, OWNER, project, f'roles/{ROLE}', 'See whether the documents hold.')
    one = schedule.add(store, OWNER, project, {'name': 'Docs check', 'role': ROLE})
    store.set('schedule', {'id': one['id']}, due=now() - 60)
    (id,) = schedule.start(store)
    return id


def test_on_the_horae_the_machine_runs_its_own_program_when_the_project_works_in_the_cloud(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    _set(store, project, agent='claude-cloud')
    id = _line(store, project)
    assert _agent(store, id, project) == 'claude-code'
    assert _place(store, id, project) == ''
    # A worker on a ticket is the one that goes to the place outside the machine, as it always did.
    tickets_write.add(store, OWNER, project, 'Paint', key='T-1', state='ready')
    worker = floor_sessions.start(store, OWNER, project, 'T-1')['id']
    assert _agent(store, worker, project) == 'claude-cloud'
    assert _place(store, worker, project) == f'{PLACE}, through Box'


def test_a_challenge_runs_on_the_machine_when_the_project_works_in_the_cloud(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'box', BOX)
    _set(store, project, agent='claude-cloud')
    docs.save(store, OWNER, project, DOCUMENT, 'We store the sessions in one table.')
    one = floor_orchestrator.challenge(store, OWNER, project, DOCUMENT, 'Is one table right here?')
    assert _agent(store, one['id'], project) == 'claude-code'
    assert _place(store, one['id'], project) == ''


def test_a_machine_with_only_the_cloud_takes_no_challenge_and_no_session_on_the_horae(
    store: Store, project: str
) -> None:
    floor_sessions.hello(store, 'cloud', CLOUD_ONLY)
    _set(store, project, agent='claude-cloud')
    docs.save(store, OWNER, project, DOCUMENT, 'We store the sessions in one table.')
    with pytest.raises(Refused, match="A challenge needs the factory's tools, and Claude's cloud has none"):
        floor_orchestrator.challenge(store, OWNER, project, DOCUMENT, 'Is one table right here?')
    able, why = floor_place._able_machines(
        machines.machines(store), _settings(store, project), '', 'docs-check', True
    )
    assert able == [] and why.startswith(
        "A session on a schedule needs the factory's tools, and Claude's cloud"
    )
    able, why = floor_place._able_machines(machines.machines(store), _settings(store, project), '', 'builder')
    assert why == '' and [m['id'] for m in able] == ['cloud']  # a worker may go there


def test_the_machine_asked_for_else_the_agents_else_the_projects_else_the_first_that_is_on(
    store: Store, project: str
) -> None:
    for id in ('aaa', 'bbb', 'ccc'):
        floor_sessions.hello(store, id, {'name': id.upper(), 'agents': ['claude-code'], 'room': 5})
    first = machines.machines(store)[0]['id']

    def chosen(wish: str) -> str:
        here = scene.Scene(store, project)
        return floor_place._place(here, scene.Wish(scene.NO_TICKET, OWNER, 'builder', wish))[0]

    _set(store, project, machine='ccc')
    assert chosen('bbb') == 'bbb'  # asked for
    assert chosen('') == 'ccc'  # the project's, as the agent has none of its own
    _builder_on(store, project, 'bbb')
    assert chosen('') == 'bbb'  # the agent's before the project's
    _set(store, project, machine='')
    _builder_on(store, project, '')
    assert chosen('') == first  # else the first that is on


def test_a_machine_that_does_not_take_the_repository_is_passed_over(store: Store, project: str) -> None:
    floor_sessions.hello(
        store, 'aaa', {'name': 'Aaa', 'agents': ['claude-code'], 'room': 5, 'repos': ['github.com/other/*']}
    )
    floor_sessions.hello(
        store, 'bbb', {'name': 'Bbb', 'agents': ['claude-code'], 'room': 5, 'repos': ['github.com/someone/*']}
    )
    here = scene.Scene(store, project)
    assert floor_place._place(here, scene.Wish(scene.NO_TICKET, OWNER, 'builder', ''))[0] == 'bbb'


def test_a_line_of_the_horae_names_a_machine_and_no_place_outside_it(store: Store, project: str) -> None:
    floor_sessions.hello(store, 'box', BOX)
    _set(store, project, agent='claude-cloud')
    docs.save(store, OWNER, project, f'roles/{ROLE}', 'See whether the documents hold.')
    one = schedule.add(store, OWNER, project, {'name': 'Docs check', 'role': ROLE, 'machine': 'box'})
    assert one['machine'] == 'box'
    with pytest.raises(Refused):
        schedule.add(store, OWNER, project, {'name': 'Docs', 'role': ROLE, 'machine': 'nowhere'})
