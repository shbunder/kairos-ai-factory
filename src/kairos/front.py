"""The names this factory answers to.

Its own name, and this machine's. Any other is not here: one tunnel may bring a whole domain to this
port, while the door in front of it guards one name. Somebody with the server can also give a name to a
program on the same machine, like a project's test version: `KAIROS_FRONT`. Never from the web page.
"""

import re
from urllib.parse import urlsplit

import httpx
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from kairos.errors import Refused
from kairos.settings import Settings

HERE = {'localhost', '127.0.0.1', '::1'}
# Between two programs only, not for the one behind (RFC 9110, 7.6.1).
HOP = {
    'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'proxy-connection', 'te',
    'trailer', 'transfer-encoding', 'upgrade',
}  # fmt: skip
_HOST = re.compile(r'(?P<name>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+)(:(?P<port>\d{1,5}))?')


def read_names(text: str) -> dict[str, str]:
    """`orbit-test.example.com=http://127.0.0.1:7421`, with spaces between several."""
    out = {}
    for one in text.split():
        name, _, target = one.partition('=')
        where = urlsplit(target)
        if not name or where.scheme != 'http' or where.hostname not in HERE or not where.port:
            raise Refused(f'KAIROS_FRONT: {one} is not like name=http://127.0.0.1:7421.')
        out[name.lower()] = target.rstrip('/')
    return out


def _name(scope: Scope) -> str:
    """From the header itself: a library that finds it odd would fall back on this machine's own name."""
    said = [value.decode('latin-1') for key, value in scope['headers'] if key == b'host']
    good = _HOST.fullmatch(said[0]) if len(said) == 1 else None
    if good is None or int(good['port'] or 0) > 65535:
        return ''
    return good['name'].strip('[]').lower()


class Front:
    """Plain ASGI around the hub."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.own = HERE | {urlsplit(settings.address).hostname or 'localhost'}
        self.others = read_names(settings.front)
        # A long answer may be silent for minutes; only the start has a limit.
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(None, connect=5),
            follow_redirects=False,
            limits=httpx.Limits(max_connections=None),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        name = _name(scope)
        if name in self.own:
            await self.app(scope, receive, send)
            return
        target = self.others.get(name)
        answer = await self._pass_on(request, target) if target else PlainTextResponse('Not here.', 404)
        await answer(scope, receive, send)

    async def _pass_on(self, request: Request, target: str) -> Response:
        path = request.scope['raw_path'].decode() + (f'?{request.url.query}' if request.url.query else '')
        headers = [(k, v) for k, v in request.headers.raw if k.decode().lower() not in HOP]
        has_body = 'content-length' in request.headers or 'transfer-encoding' in request.headers
        asked = httpx.Request(
            request.method, target + path, headers=headers, content=request.stream() if has_body else None
        )
        try:
            heard = await self.client.send(asked, stream=True)
        except httpx.TransportError:
            return PlainTextResponse('That program does not answer now.', 502)
        answer = StreamingResponse(
            heard.aiter_raw(), heard.status_code, background=BackgroundTask(heard.aclose)
        )
        answer.raw_headers = [(k.lower(), v) for k, v in heard.headers.raw if k.decode().lower() not in HOP]
        return answer
