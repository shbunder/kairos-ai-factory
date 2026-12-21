"""An https address that asks for a sign-in, served by a made-up server in this test.

The server is a TLS server on 127.0.0.1 that runs `git http-backend` behind Basic authentication, with a
made-up user and password. The credential helper is a stand-in in this test's own folder: it writes a mark
when git runs it, and gives the made-up user and password. Nothing real is read: the HOME is this test's own
folder (conftest), its `~/.gitconfig` is written here, and the certificate is made here and trusted only for
this test.

What holds: with a helper for the address in the user's `~/.gitconfig`, the runner starts, fetches and checks
a push; without one, or when it fails, the project is refused in one sentence that names both ways out.
"""

import base64
import gzip
import os
import ssl
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kairos.errors import Refused
from kairos.runner.workspace import Workspaces

USER, PASSWORD = 'made-up-user', 'made-up-password'  # made up: no sign-in of anyone
EXPECTED = 'Basic ' + base64.b64encode(f'{USER}:{PASSWORD}'.encode()).decode()
PROJECT = 'thing'
IDENTITY = {
    'GIT_AUTHOR_NAME': 'made up',
    'GIT_AUTHOR_EMAIL': 'made-up@example.invalid',
    'GIT_COMMITTER_NAME': 'made up',
    'GIT_COMMITTER_EMAIL': 'made-up@example.invalid',
}


def git(cwd: Path, *words: str) -> str:
    done = subprocess.run(
        ['git', *words], cwd=cwd, capture_output=True, text=True, check=True, env={**os.environ, **IDENTITY}
    )
    return done.stdout.strip()


class Handler(BaseHTTPRequestHandler):
    """Serves the repositories under GIT_PROJECT_ROOT through git http-backend, for a client that signs in."""

    protocol_version = 'HTTP/1.0'
    root: Path

    def log_message(self, *_args: object) -> None:
        return

    def _serve(self) -> None:
        if self.headers.get('Authorization') != EXPECTED:
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="made up"')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        body = self._body()
        path, _, query = self.path.partition('?')
        env = {
            'PATH': os.environ['PATH'],
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_PROJECT_ROOT': str(self.root),
            'GIT_HTTP_EXPORT_ALL': '1',
            'PATH_INFO': path,
            'REQUEST_METHOD': self.command,
            'QUERY_STRING': query,
            'CONTENT_TYPE': self.headers.get('Content-Type', ''),
            'CONTENT_LENGTH': str(len(body)),
            'REMOTE_USER': USER,
            'REMOTE_ADDR': '127.0.0.1',
        }
        done = subprocess.run(['git', 'http-backend'], input=body, env=env, capture_output=True, check=False)
        head, found, payload = done.stdout.partition(b'\r\n\r\n')
        if not found:
            head, found, payload = done.stdout.partition(b'\n\n')
        status, fields = 200, []
        for line in head.splitlines():
            name, _, value = line.partition(b':')
            if name.lower() == b'status':
                status = int(value.split()[0])
            else:
                fields.append((name.decode(), value.strip().decode()))
        self.send_response(status)
        for name, value in fields:
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _body(self) -> bytes:
        if self.headers.get('Transfer-Encoding', '').lower() == 'chunked':
            body = b''
            while True:
                size = int(self.rfile.readline().strip(), 16)
                if size == 0:
                    self.rfile.readline()
                    break
                body += self.rfile.read(size)
                self.rfile.readline()
        else:
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        if self.headers.get('Content-Encoding', '') == 'gzip':
            body = gzip.decompress(body)
        return body

    do_GET = do_POST = _serve


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A made-up https server with one repository on its main branch. Yields its address."""
    cert, key = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    subprocess.run(
        [
            'openssl',
            'req',
            '-x509',
            '-newkey',
            'ec',
            '-pkeyopt',
            'ec_paramgen_curve:prime256v1',
            '-nodes',
            '-keyout',
            str(key),
            '-out',
            str(cert),
            '-days',
            '1',
            '-subj',
            '/CN=127.0.0.1',
            '-addext',
            'subjectAltName=IP:127.0.0.1',
        ],
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv('GIT_SSL_CAINFO', str(cert))  # trusted for this test's runner only
    root = tmp_path / 'served'
    seed = tmp_path / 'seed'
    seed.mkdir()
    git(seed, 'init', '-q', '-b', 'main')
    (seed / 'README').write_text('made up\n')
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'main')
    root.mkdir()
    git(root, 'init', '-q', '--bare', 'thing.git')
    git(root / 'thing.git', 'config', 'http.receivepack', 'true')
    git(root / 'thing.git', 'symbolic-ref', 'HEAD', 'refs/heads/main')  # as the hub's repository has it
    git(seed, 'push', '-q', str(root / 'thing.git'), 'main')

    class Served(Handler):
        pass

    Served.root = root
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), Served)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f'https://127.0.0.1:{httpd.server_address[1]}/thing.git'
    finally:
        httpd.shutdown()
        httpd.server_close()


def helper(tmp: Path, name: str, body: str) -> str:
    """A stand-in credential helper: it writes a mark when git runs it, then does its body."""
    marks = tmp / 'marks'
    marks.mkdir(exist_ok=True)
    path = tmp / 'bin' / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'#!/bin/sh\ntouch {marks}/{name}\n{body}')
    path.chmod(0o755)
    return str(path)


GIVES = f'[ "$1" = get ] || exit 0\nprintf \'username={USER}\\npassword={PASSWORD}\\n\'\n'


def marked(tmp: Path, name: str) -> bool:
    return (tmp / 'marks' / name).exists()


def write_gitconfig(text: str) -> None:
    (Path(os.environ['HOME']) / '.gitconfig').write_text(text)


def spaces(tmp: Path) -> Workspaces:
    return Workspaces(tmp / 'runner')


def test_a_helper_for_the_address_lets_the_runner_start_fetch_and_check_a_push(
    server: str, tmp_path: Path
) -> None:
    """The user's `~/.gitconfig` names a helper for this address. The runner's clone, its fetch, a new
    worktree and the push check all get it from git, so they work as they did before."""
    gives = helper(tmp_path, 'helper', GIVES)
    write_gitconfig(f'[credential "{server.rsplit("/thing.git", 1)[0]}"]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)

    ws.refresh(PROJECT, server)
    folder = ws.for_branch(PROJECT, server, 'main', 'story/made-up')
    # what a session is given: this machine's way to trust a certificate is the one the test makes
    given = {'PATH': os.environ['PATH'], 'GIT_SSL_CAINFO': os.environ['GIT_SSL_CAINFO']}
    problem = ws.cannot_push(PROJECT, server, given)

    assert folder.is_dir()
    assert problem == ''
    assert marked(tmp_path, 'helper')


def test_an_empty_helper_clears_those_before_it_and_the_one_after_works(server: str, tmp_path: Path) -> None:
    """Three helpers in the user's file: one that does not work, an empty one that clears it, and one that
    works. The one that does not work is never run, and the project works."""
    bogus = helper(tmp_path, 'bogus', 'exit 1\n')
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(f'[credential]\n\thelper = {bogus}\n\thelper =\n\thelper = {gives}\n')
    ws = spaces(tmp_path)

    ws.refresh(PROJECT, server)

    assert not marked(tmp_path, 'bogus')
    assert marked(tmp_path, 'gives')


def test_without_a_helper_the_project_is_refused_in_one_sentence_that_names_both_ways_out(
    server: str, tmp_path: Path
) -> None:
    """No helper in the user's file: git cannot sign in, and the runner says so in one sentence, with a helper
    and an ssh address as the two ways out, not git's own words."""
    write_gitconfig('[user]\n\tname = made up\n')
    ws = spaces(tmp_path)

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert 'asks for a sign-in' in no.value.said
    assert 'credential helper' in no.value.said and 'git@' in no.value.said
    assert 'terminal prompts' not in no.value.said


def test_a_helper_for_another_address_does_not_serve_this_one(server: str, tmp_path: Path) -> None:
    """A helper named for another address is not used for this one: the project is refused the same way."""
    gives = helper(tmp_path, 'elsewhere', GIVES)
    write_gitconfig(f'[credential "https://elsewhere.example.invalid"]\n\thelper = {gives}\n')
    ws = spaces(tmp_path)

    with pytest.raises(Refused, match='asks for a sign-in'):
        ws.refresh(PROJECT, server)
    assert not marked(tmp_path, 'elsewhere')


def test_a_helper_that_fails_is_refused_in_the_same_one_sentence(server: str, tmp_path: Path) -> None:
    """The helper is there and gives nothing, so git cannot sign in: the same one sentence, with both ways
    out."""
    fails = helper(tmp_path, 'fails', 'exit 1\n')
    write_gitconfig(f'[credential]\n\thelper = {fails}\n')
    ws = spaces(tmp_path)

    with pytest.raises(Refused) as no:
        ws.refresh(PROJECT, server)

    assert marked(tmp_path, 'fails')
    assert 'asks for a sign-in' in no.value.said and 'git@' in no.value.said


def test_the_sign_in_of_the_user_is_not_read_beyond_the_helpers(server: str, tmp_path: Path) -> None:
    """The user's file also sets an `http.extraHeader` with a sign-in, and a `core.fsmonitor`. Only the helper
    is handed to git: the header is not sent, and the fsmonitor does not run. The helper is the one way in."""
    gives = helper(tmp_path, 'gives', GIVES)
    write_gitconfig(
        f'[credential]\n\thelper = {gives}\n'
        f'[http]\n\textraHeader = Authorization: Basic bm9wZTpub3Bl\n'
        f'[core]\n\tfsmonitor = touch {tmp_path}/marks/fsmonitor\n'
    )
    ws = spaces(tmp_path)

    ws.refresh(PROJECT, server)

    assert marked(tmp_path, 'gives')
    assert not marked(tmp_path, 'fsmonitor')
