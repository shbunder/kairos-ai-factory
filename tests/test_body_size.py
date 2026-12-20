"""A body over its size is refused before a route or a key sees it: by its stated length, or as it streams."""

import asyncio
from collections.abc import Generator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from kairos.hub import LARGEST_BODY, _Size, make_hub
from kairos.settings import Settings
from kairos.store import Store

MIB = 1024 * 1024


def nobody(store: Store, tmp_path: Path) -> TestClient:
    """A hub that nobody has signed in to: any key is refused, so a request that gets past a size check
    shows as one that got past it, whatever the key is."""
    app = make_hub(Settings(data=tmp_path / 'data', address='http://testserver'), store, ticks=3600)
    return TestClient(app, headers={'X-Kairos': '1'})


def chunks(count: int, size: int) -> Generator[bytes]:
    """A body that arrives in pieces with no length stated."""
    for _ in range(count):
        yield b'x' * size


def test_a_stated_length_over_the_limit_is_refused_before_the_key(store: Store, tmp_path: Path) -> None:
    web = nobody(store, tmp_path)
    told = b'{"key": "' + b'k' * (3 * MIB) + b'"}'
    answer = web.post('/api/sign-in', content=told, headers={'Content-Type': 'application/json'})
    assert answer.status_code == 413
    assert 'too large' in answer.json()['said'].lower()


def test_a_body_that_streams_past_the_limit_is_refused(store: Store, tmp_path: Path) -> None:
    web = nobody(store, tmp_path)
    answer = web.post(
        '/api/sign-in', content=chunks(200, MIB // 2), headers={'Content-Type': 'application/json'}
    )  # 100 MiB in all, with no length stated
    assert answer.status_code == 413


def test_the_rest_of_a_streamed_body_is_not_read(store: Store) -> None:
    """At the layer below the test client, which reads a whole body before it sends it: what the hub pulls."""
    pulled: list[int] = []

    async def receive() -> dict[str, Any]:
        pulled.append(1)
        return {'type': 'http.request', 'body': b'x' * MIB, 'more_body': len(pulled) < 100}

    async def app(scope: Scope, receive: Receive, send: Send) -> None:  # reads the whole body, like a route
        while (message := await receive())['type'] == 'http.request' and message['more_body']:
            pass
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b''})

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {'type': 'http', 'path': '/api/sign-in', 'headers': []}
    asyncio.run(_Size(app)(scope, receive, send))
    assert sent[0]['status'] == 413
    assert len(pulled) <= 4  # the limit is 2 MiB: three or four pieces of a MiB, not a hundred


def test_the_picture_roads_take_more_than_the_default(store: Store, tmp_path: Path) -> None:
    web = nobody(store, tmp_path)
    picture = b'\x89PNG' + b'0' * (3 * MIB)  # over the default, under a picture
    answer = web.post(
        '/api/agent/bring/nope/picture',
        files={'file': ('a.png', picture, 'image/png')},
    )
    assert answer.status_code != 413  # the key, not the size, is what refuses it here


def test_a_body_at_the_default_limit_is_not_refused_for_size(store: Store, tmp_path: Path) -> None:
    web = nobody(store, tmp_path)
    told = b'{"key": "' + b'k' * (LARGEST_BODY - 20) + b'"}'
    answer = web.post('/api/sign-in', content=told, headers={'Content-Type': 'application/json'})
    assert answer.status_code != 413
