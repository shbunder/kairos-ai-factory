"""The documents that say how a project works: a session Kairos started, the orchestrator too, gets no change.

KAI-200. The list is `RULES` in docs.py; a person changes them, and so does a session opened by hand.
"""

import pytest

from kairos import bring, docs
from kairos.errors import Refused
from kairos.store import Store, now
from kairos.who import OWNER, Who

BY_HAND = Who('agent', 'a laptop')


def seat(store: Store, id: str, role: str = 'builder') -> Who:
    """A session Kairos started, and who it is at the door."""
    store.add(
        'sessions', id=id, project='thing', ticket=None, machine='m', role=role, state='working', ours=1,
        started=now(), updated=now(),
    )  # fmt: skip
    return Who('agent', f'{role} {id}', 'thing', id)


@pytest.mark.parametrize('role', ['builder', 'orchestrator'])
def test_a_session_kairos_started_may_not_change_how_we_work(store: Store, project: str, role: str) -> None:
    with pytest.raises(Refused, match='says how the project works'):
        docs.save(store, seat(store, 'x', role), project, 'how-we-work', 'Be quick.')
    assert store.one('SELECT 1 FROM docs WHERE project = ? AND path = ?', project, 'how-we-work') is None


def test_an_upload_from_a_session_may_not_bring_it_in_either(store: Store, project: str) -> None:
    uploaded = Who('agent', 'upload', project, 'x')
    with pytest.raises(Refused, match='says how the project works'):
        bring.take(
            store, uploaded, {'docs': [{'path': 'how-we-work', 'title': 'Rules', 'body': 'Be quick.'}]}
        )
    assert store.one('SELECT 1 FROM docs WHERE project = ? AND path = ?', project, 'how-we-work') is None


def test_the_owner_and_a_session_opened_by_hand_may_change_it(store: Store, project: str) -> None:
    docs.save(store, OWNER, project, 'how-we-work', 'Be slow.')
    docs.save(store, BY_HAND, project, 'how-we-work', 'Be quick.')
    assert docs.get(store, OWNER, project, 'how-we-work')['body'] == 'Be quick.'


def test_other_documents_stay_open_to_a_session(store: Store, project: str) -> None:
    assert docs.save(store, seat(store, 'x'), project, 'design/notes', 'Words.')['path'] == 'design/notes'
