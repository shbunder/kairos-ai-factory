"""A text with half an emoji in it is kept, with a mark in place of the half (KAI-441). The bodies are written
as a browser sends them: `JSON.stringify` writes the half as an escape."""

from typing import Any

import pytest
from conftest import BOX, Hub

from kairos import tickets_write
from kairos.floor import sessions as floor_sessions
from kairos.given import whole
from kairos.who import OWNER

CUT = r'cut \ud83d here'
KEPT = 'cut \ufffd here'


def send(hub: Hub, method: str, path: str, body: str, **headers: str) -> Any:
    answer = hub.web.request(
        method, path, content=body.encode(), headers={'Content-Type': 'application/json', **headers}
    )
    assert answer.status_code < 400, answer.text
    return answer.json()


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('POST', '/api/projects/thing/tickets', f'{{"title": "{CUT}"}}'),
        ('POST', '/api/projects/thing/tickets', f'{{"title": "A ticket", "body": "{CUT}"}}'),
        ('POST', '/api/projects/thing/tickets/T-1/comment', f'{{"text": "{CUT}"}}'),
        ('PATCH', '/api/projects/thing/tickets/T-1', f'{{"title": "{CUT}"}}'),
        ('PUT', '/api/projects/thing/docs/notes', f'{{"title": "Notes", "body": "{CUT}"}}'),
        ('POST', '/api/projects/thing/thread', f'{{"text": "{CUT}"}}'),
        ('PATCH', '/api/projects/thing', f'{{"name": "{CUT}"}}'),
    ],
)
def test_half_a_sign_is_kept_as_a_mark(hub: Hub, project: str, method: str, path: str, body: str) -> None:
    floor_sessions.hello(hub.store, 'box', BOX)  # a message to the orchestrator needs a machine that is on
    tickets_write.add(hub.store, OWNER, project, 'Something', key='T-1')
    send(hub, method, path, body)
    assert KEPT in '\n'.join(hub.store._db.iterdump())


def test_a_half_deep_in_a_body_or_in_a_name_is_replaced_too() -> None:
    told = {'a\ud83d': ['\udc00', 1, True, None, {'b': 'c\ud83d'}]}
    assert whole(told) == {'a\ufffd': ['\ufffd', 1, True, None, {'b': 'c\ufffd'}]}


def test_a_whole_emoji_stays_as_it_is(hub: Hub, project: str) -> None:
    ticket = send(hub, 'POST', '/api/projects/thing/tickets', r'{"title": "whole \ud83d\ude00"}')
    assert ticket['title'] == 'whole \U0001f600'
