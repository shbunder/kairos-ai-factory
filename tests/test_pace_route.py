"""Who reads how fast a project's work goes: whoever may see its board, and nobody else."""

from conftest import People

from kairos import projects, tickets_write
from kairos.who import OWNER


def test_the_owner_reads_the_pace_of_the_project(people: People, project: str) -> None:
    tickets_write.add(people.store, OWNER, project, 'One', key='T-1')
    ada = people.web('ada')
    got = ada.get('/api/projects/thing/pace').raise_for_status().json()
    assert set(got) == {'since', 'ready', 'done', 'weeks', 'finished', 'states', 'holes'}
    assert got['ready'] == 'Ready' and got['done'] == 'Done'
    assert len(got['weeks']) == 8


def test_a_member_reads_it_and_a_stranger_does_not(people: People, project: str) -> None:
    store = people.store
    bob = people.invite('bob', thing='member')
    projects.create(store, OWNER, 'secret', 'Secret', '', 'https://github.com/someone/secret')
    assert bob.get('/api/projects/thing/pace').status_code == 200
    assert bob.get('/api/projects/secret/pace').status_code == 403
