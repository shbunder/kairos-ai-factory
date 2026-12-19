"""The names this factory answers to.

Its own name, and this machine's. Any other is not here: one tunnel may bring a whole domain to this
port, while the door in front of it guards one name.
"""

import re
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from kairos.settings import Settings

HERE = {'localhost', '127.0.0.1', '::1'}
_HOST = re.compile(r'(?P<name>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+)(:(?P<port>\d{1,5}))?')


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

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        if _name(scope) in self.own:
            await self.app(scope, receive, send)
            return
        await PlainTextResponse('Not here.', 404)(scope, receive, send)
