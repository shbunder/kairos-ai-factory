"""The documents that say how a project works: a session Kairos started, the orchestrator too, gets no change.

KAI-200. The list is `RULES` in docs.py, matched on the first part of a path in one plain form, so no spelling
gets round it. A person changes them, and so does a session opened by hand.
"""

from pathlib import Path

import pytest
from conftest import Hub
from test_boundaries import call, work

from kairos import bring, docs
from kairos.errors import Refused
from kairos.floor import sessions as floor_sessions
from kairos.store import Store, now
from kairos.who import OWNER, Who

BY_HAND = Who('agent', 'a laptop')
# Spellings a session must not get round the rule with: case, unicode forms, spaces, underscores, a `.md`
# ending, a folder under the rule, and a name that begins with it.
SPELLINGS = [
    'how-we-work',
    'How-We-Work',
    'HOW-WE-WORK',
    'how-we-work.md',
    'How-We-Work.MD',
    'how-we-work/x',
    'HOW-WE-WORK/notes/today',
    'How We Work',
    'how_we_work',
    'how-we-work-old',
    '\uff48\uff4f\uff57-\uff57\uff45-\uff57\uff4f\uff52\uff4b',  # fullwidth letters, NFKC to how-we-work
]
# A session's paths that are not the rule, and must stay open.
OPEN = ['design/notes', 'design/how-we-work-is-not-it', 'decisions/how-we-work', 'how-we-are/x']
# Spellings the path rule accepts for a person (the other spellings are refused as a path before this).
PERSON = ['how-we-work', 'HOW-WE-WORK', 'How-We-Work.md', 'how-we-work/x', 'how_we_work']


def seat(store: Store, id: str, role: str = 'builder') -> Who:
    """A session Kairos started, and who it is at the door."""
    store.add(
        'sessions', id=id, project='thing', ticket=None, machine='m', role=role, state='working', ours=1,
        started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', f'{role} {id}', 'thing', id)


def has_doc(store: Store, project: str, path: str) -> bool:
    return store.one('SELECT 1 FROM docs WHERE project = ? AND path = ?', project, path) is not None


@pytest.mark.parametrize('role', ['builder', 'orchestrator'])
def test_a_session_kairos_started_may_not_change_how_we_work(store: Store, project: str, role: str) -> None:
    with pytest.raises(Refused, match='says how the project works'):
        docs.save(store, seat(store, 'x', role), project, 'how-we-work', 'Be quick.')
    assert not has_doc(store, project, 'how-we-work')


@pytest.mark.parametrize('spelling', SPELLINGS)
def test_a_session_may_not_write_how_we_work_in_any_spelling(
    store: Store, project: str, spelling: str
) -> None:
    """The road of write_document, and of the hub's PUT: both call docs.save."""
    with pytest.raises(Refused, match='says how the project works'):
        docs.save(store, seat(store, 'x'), project, spelling, 'Be quick.')
    assert not has_doc(store, project, spelling)


@pytest.mark.parametrize('spelling', SPELLINGS)
def test_an_upload_from_a_session_may_not_bring_it_in_any_spelling(
    store: Store, project: str, spelling: str
) -> None:
    """The road of upload_address and of a bring: both go through bring.take and then docs.save."""
    uploaded = Who('agent', 'upload', project, 'x')
    with pytest.raises(Refused, match='says how the project works'):
        bring.take(store, uploaded, {'docs': [{'path': spelling, 'title': 'Rules', 'body': 'Be quick.'}]})
    assert not has_doc(store, project, spelling)


def test_a_session_may_not_remove_how_we_work(store: Store, project: str) -> None:
    """Remove is the owner's alone, so no spelling is needed: the road is closed before the path is read."""
    docs.save(store, OWNER, project, 'how-we-work', 'Be slow.')
    with pytest.raises(Refused):
        docs.remove(store, seat(store, 'x'), project, 'HOW-WE-WORK.md')
    assert has_doc(store, project, 'how-we-work')


def test_a_session_may_write_what_is_not_the_rule(store: Store, project: str) -> None:
    for i, path in enumerate(OPEN):
        assert docs.save(store, seat(store, f'x{i}'), project, path, 'Words.')['path'] == path


@pytest.mark.parametrize('spelling', PERSON)
def test_the_owner_and_a_session_opened_by_hand_may_change_it_in_any_spelling(
    store: Store, project: str, spelling: str
) -> None:
    docs.save(store, OWNER, project, spelling, 'Be slow.')
    docs.save(store, BY_HAND, project, spelling, 'Be quick.')
    assert docs.get(store, OWNER, project, spelling)['body'] == 'Be quick.'


def test_an_upload_by_a_person_may_bring_it_in(store: Store, project: str) -> None:
    told = {'docs': [{'path': 'HOW-WE-WORK', 'title': 'Rules', 'body': 'Be quick.'}]}
    assert bring.take(store, Who('agent', 'upload', project, None), told)['documents'] == 1
    assert has_doc(store, project, 'HOW-WE-WORK')


def test_a_person_may_write_how_we_work_over_the_web(hub: Hub, project: str) -> None:
    assert (
        hub.web.put(f'/api/projects/{project}/docs/how-we-work', json={'body': 'Be quick.'}).status_code
        == 200
    )


def test_a_session_may_not_write_how_we_work_over_the_web(hub: Hub, project: str) -> None:
    """The hub's own PUT road, from a session Kairos started, in several spellings."""
    floor_sessions.hello(hub.store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    id = work(hub.store, project, 'T-1', role='builder')['id']
    headers = {'Authorization': f'Bearer {floor_sessions.new_key(hub.store, "box", id)}'}
    for spelling in ('How-We-Work', 'how-we-work.md', 'how-we-work/x'):
        answer = hub.web.put(
            f'/api/projects/{project}/docs/{spelling}', json={'body': 'Be quick.'}, headers=headers
        )
        assert answer.status_code == 403, spelling
    assert not has_doc(hub.store, project, 'how-we-work')


def test_a_session_may_not_write_how_we_work_by_a_tool(hub: Hub, project: str) -> None:
    """The write_document road of the tools, from a session Kairos started."""
    floor_sessions.hello(hub.store, 'box', {'name': 'Box', 'agents': ['claude-code'], 'room': 5})
    id = work(hub.store, project, 'T-1', role='builder')['id']
    headers = {'Authorization': f'Bearer {floor_sessions.new_key(hub.store, "box", id)}'}
    went, said = call(hub, 'write_document', headers, project=project, path='HOW-We-work', body='Be quick.')
    assert not went and 'says how the project works' in said
    assert not has_doc(hub.store, project, 'how-we-work')


ROLES = Path(__file__).parents[1] / 'src/kairos/roles'


def test_the_orchestrator_reads_the_one_path_and_no_look_alike() -> None:
    """KAI-199: "and the like" sent the orchestrator to documents whose names only resemble the rules.

    The role names the one path, exactly; no role text sends an agent to a name like it.
    """
    text = (ROLES / 'orchestrator.md').read_text()
    assert '`how-we-work`, exactly so' in text
    for role in sorted(ROLES.glob('*.md')):
        assert 'and the like' not in role.read_text(), role.name
