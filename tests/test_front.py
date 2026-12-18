import http.server
import threading
import time
from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
from conftest import until
from fastapi.testclient import TestClient

from kairos.errors import Refused
from kairos.front import read_names
from kairos.hub import make_hub
from kairos.settings import Settings
from kairos.store import Store


class Behind(http.server.BaseHTTPRequestHandler):
    """A project's test version: tells what it got, and can answer slowly, in two parts."""

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers['content-length'])).decode()
        self.send_response(201)
        self.send_header('set-cookie', 'a=1')
        self.send_header('set-cookie', 'b=2')
        self.end_headers()
        seen = [self.path, self.headers['host'], self.headers['authorization'], body]
        self.wfile.write('|'.join(seen).encode())

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'first')
        self.wfile.flush()
        time.sleep(1.5)
        self.wfile.write(b'last')

    def log_message(self, *_: object) -> None: ...


@pytest.fixture
def behind() -> Generator[int]:
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Behind)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def web(store: Store, tmp_path: Path, front: str = '') -> TestClient:
    told = Settings(data=tmp_path / 'data', address='https://factory.example.com', front=front)
    return TestClient(make_hub(told, store, ticks=3600))


@pytest.mark.parametrize('name', ['other.example.com', 'example.com', 'factory.example.com.evil.com', ''])
def test_another_name_finds_nothing(store: Store, tmp_path: Path, name: str) -> None:
    for path in ('/', '/api/health', '/mcp/'):
        assert web(store, tmp_path).get(path, headers={'host': name}).status_code == 404


@pytest.mark.parametrize(
    'name', ['factory.example.com', 'Factory.Example.com:443', '127.0.0.1:7450', 'localhost']
)
def test_its_own_names_open_it(store: Store, tmp_path: Path, name: str) -> None:
    assert web(store, tmp_path).get('/api/health', headers={'host': name}).json() == {'ok': True}


def test_a_name_for_another_program_is_passed_on_whole(store: Store, tmp_path: Path, behind: int) -> None:
    client = web(store, tmp_path, f'orbit-test.example.com=http://127.0.0.1:{behind}')
    headers = {'host': 'orbit-test.example.com', 'authorization': 'Bearer own'}
    answer = client.post('/a%20b?c=1', content='hello', headers=headers)
    assert (answer.status_code, answer.text) == (201, '/a%20b?c=1|orbit-test.example.com|Bearer own|hello')
    assert answer.headers.get_list('set-cookie') == ['a=1', 'b=2']
    assert 'content-security-policy' not in answer.headers


def test_a_program_that_is_down_is_said_to_be_down(store: Store, tmp_path: Path) -> None:
    client = web(store, tmp_path, 'orbit-test.example.com=http://127.0.0.1:9')
    assert client.get('/', headers={'host': 'orbit-test.example.com'}).status_code == 502


def test_a_stream_arrives_while_it_is_made(store: Store, tmp_path: Path, behind: int) -> None:
    import socket

    import uvicorn

    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        port = free.getsockname()[1]
    told = Settings(data=tmp_path / 'data', front=f'orbit-test.example.com=http://127.0.0.1:{behind}')
    server = uvicorn.Server(uvicorn.Config(make_hub(told, store), port=port, log_level='warning'))
    thread = threading.Thread(target=server.run)
    thread.start()
    until(lambda: server.started)
    begun = time.monotonic()
    with httpx.stream(
        'GET', f'http://127.0.0.1:{port}/', headers={'host': 'orbit-test.example.com'}
    ) as answer:
        parts = answer.iter_raw()
        assert next(parts) == b'first'
        assert time.monotonic() - begun < 1.2
        assert next(parts) == b'last'
    server.should_exit = True
    thread.join()


@pytest.mark.parametrize(
    'wrong', ['a=http://example.com:80', 'a=http://127.0.0.1', 'a', '=http://127.0.0.1:1']
)
def test_only_programs_on_this_machine_get_a_name(wrong: str) -> None:
    with pytest.raises(Refused, match='KAIROS_FRONT'):
        read_names(wrong)
