"""A body over the size is told so to whoever sends it: the plugin's sender and a client that streams, on a
real socket. The sender and the hub keep the same size."""

import http.client
import importlib.util
import subprocess
import sys
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from types import ModuleType
from urllib.parse import urlsplit

from kairos.hub import LARGEST_BODY

PLUGIN = Path(__file__).parent.parent / 'plugin'
MIB = 1024 * 1024


def sender() -> ModuleType:
    spec = importlib.util.spec_from_file_location('send_under_test', PLUGIN / 'bin/send.py')
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def picture(address: str, file: Path) -> subprocess.CompletedProcess[str]:
    """The address goes in as the input, as the tool gives it."""
    return subprocess.run(
        [sys.executable, str(PLUGIN / 'bin/send.py'), 'picture', str(file)],
        input=f'{address}/api/agent/bring/nope\n',
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_the_sender_and_the_hub_keep_the_same_size() -> None:
    assert sender().LARGEST == LARGEST_BODY


def test_a_picture_over_the_limit_is_told_it_is_too_large(address: str, tmp_path: Path) -> None:
    big = tmp_path / 'big.png'
    big.write_bytes(b'\x89PNG' + b'0' * (LARGEST_BODY + MIB))
    done = picture(address, big)
    said = done.stdout + done.stderr
    assert done.returncode != 0
    assert 'too large' in said
    assert '13 MiB' in said
    assert 'cannot be reached' not in said


def test_a_picture_under_the_limit_is_not_told_it_is_too_large(address: str, tmp_path: Path) -> None:
    small = tmp_path / 'small.png'
    small.write_bytes(b'\x89PNG' + b'0' * MIB)
    done = picture(address, small)
    assert 'too large' not in done.stdout + done.stderr


def test_a_streamed_body_over_the_limit_gets_the_hubs_sentence(address: str) -> None:
    """No length is stated: the picture goes in pieces, as a client that does not know its size sends it."""
    where = urlsplit(address)
    link = http.client.HTTPConnection(where.hostname, where.port, timeout=60)
    head = b'--mark\r\nContent-Disposition: form-data; name="file"; filename="a.png"\r\n\r\n'
    tail = b'\r\n--mark--\r\n'

    def pieces() -> Iterator[bytes]:
        yield head
        for _ in range(LARGEST_BODY // MIB + 2):
            yield b'x' * MIB
        yield tail

    with suppress(ConnectionResetError, BrokenPipeError):  # the hub answers, and closes with pieces to send
        link.request(
            'POST',
            '/api/agent/bring/nope/picture',
            body=pieces(),
            headers={'Transfer-Encoding': 'chunked', 'Content-Type': 'multipart/form-data; boundary=mark'},
            encode_chunked=True,
        )
    answer = link.getresponse()
    assert answer.status == 413
    assert b'13 MiB' in answer.read()
