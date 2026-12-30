"""The hub: the web page, its API, the runners' calls, and the tools for Claude sessions.

The routes are in hub_api (the page), hub_runner (the runners) and hub_common (what both share).
"""

import asyncio
import socket
import threading
from collections.abc import AsyncGenerator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kairos import asks, bring, byhand, clock, page, pictures, proven, push, schedule, tickets_claim
from kairos.door import Door
from kairos.errors import Refused, missing
from kairos.floor import board as floor_board
from kairos.floor import branches as floor_branches
from kairos.floor import ceilings, commands, handout, orchestrator, phases, standstill
from kairos.floor import jobs as floor_jobs
from kairos.floor import machines as floor_machines
from kairos.floor import place as floor_place
from kairos.front import Front
from kairos.hub_api import (
    _agent_routes,
    _ask_routes,
    _changeover_routes,
    _command_routes,
    _decision_routes,
    _document_routes,
    _door_routes,
    _floor_routes,
    _pace_routes,
    _people_routes,
    _project_routes,
    _push_routes,
    _removed_screen_routes,
    _retry_routes,
    _schedule_routes,
    _screen_routes,
    _share_routes,
    _ticket_routes,
)
from kairos.hub_runner import _hook_routes, _runner_routes
from kairos.settings import Settings
from kairos.store import Store
from kairos.tools import make_tools

WEB = Path(__file__).parent / 'web'


WAITING = 256


POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; frame-src 'self'; manifest-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


MIB = 1024 * 1024


# The one size every request body may have. Over it, the answer is 413 and no route or key looks at the body.
# It is the largest picture (bring.LARGEST) and the form around it, so a document, a ticket, a bundle or a
# runner's report of any size the factory takes passes the same test. See the decision recorded for KAI-205.
LARGEST_BODY = bring.LARGEST + MIB


class Server(uvicorn.Server):
    """Runners, pages and questions wait here for news. When the hub stops they are answered first: the end
    of the app comes only after whoever still waits was cut off with an error."""

    def __init__(self, config: uvicorn.Config, store: Store) -> None:
        super().__init__(config)
        self.store = store

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        self.store.stop_waiting()
        await super().shutdown(sockets)


def make_hub(settings: Settings, store: Store | None = None, ticks: float = 5.0) -> FastAPI:
    store = store or Store(settings.data)
    asks.tell_sign_ins(store)
    push.keys(store)  # made now, so that no two threads make a key of their own
    clock.beat(store, first=True)  # the time since the last moment the hub was seen at work is not measured
    door = Door(store, settings)
    tools = make_tools(store, door).http_app(path='/', stateless_http=True, host_origin_protection=False)

    @asynccontextmanager
    async def life(app: FastAPI) -> AsyncGenerator[None]:
        over = threading.Event()
        worker = threading.Thread(target=_tick, args=(store, over, ticks), daemon=True)
        worker.start()
        # Its own thread: a push service that is slow must not hold up the steps of the clock.
        pusher = threading.Thread(target=_push, args=(store, over, ticks, settings.address), daemon=True)
        pusher.start()
        # Each open page, runner and waiting question holds a thread for a while. Python's own few run out.
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(WAITING, 'waits'))
        async with tools.lifespan(app):
            yield
        over.set()

    hub = FastAPI(title='Kairos', docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)
    hub.state.store = store
    hub.state.door = door
    hub.state.version = page.version(WEB)

    @hub.exception_handler(Refused)
    async def _refused(_: Request, no: Refused) -> JSONResponse:
        return JSONResponse({'said': no.said}, no.status)

    hub.add_middleware(_Size)  # inside _Headers, so that the refusal gets its headers too
    hub.add_middleware(_Headers)
    hub.add_middleware(Front, settings=settings)
    _door_routes(hub, door, settings)
    _people_routes(hub, store, door, settings)
    _project_routes(hub, store, door)
    _command_routes(hub, store, door)
    _changeover_routes(hub, store, door)
    _share_routes(hub, store, door)
    _ticket_routes(hub, store, door)
    _ask_routes(hub, store, door)
    _push_routes(hub, store, door)
    _decision_routes(hub, store, door)
    _document_routes(hub, store, door)
    _screen_routes(hub, store, door)
    _removed_screen_routes(hub, store, door)
    _agent_routes(hub, store, door)
    _floor_routes(hub, store, door)
    _pace_routes(hub, store, door)
    _retry_routes(hub, store, door)
    _schedule_routes(hub, store, door)
    _runner_routes(hub, store, door)
    _hook_routes(hub, store, door)
    hub.mount('/mcp', tools)
    # Any version gets the files there are: a page that is still loading while Kairos restarts stays whole.
    hub.mount('/web/at/{version}', StaticFiles(directory=WEB))
    hub.mount('/web', StaticFiles(directory=WEB))

    @hub.get('/{path:path}', include_in_schema=False)
    def first_page(path: str) -> HTMLResponse:
        if path.startswith(('api/', 'mcp')):
            raise missing('That address')
        return HTMLResponse(page.first(WEB, hub.state.version), headers={'Cache-Control': 'no-cache'})

    return hub


class _Size:
    """Plain ASGI. A body over its size is refused before any route or key looks at it: at once when its
    stated length is over, else at the first piece that takes it over, and no further is read. An answer
    that has begun is left as it is."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        limit = LARGEST_BODY
        stated = _stated_length(scope)
        if stated is not None and stated > limit:
            await _too_large(scope, receive, send, limit)
            return
        meter = _Meter(limit, receive, send)
        try:
            await self.app(scope, meter.receive, meter.send)
        except Exception:  # the route may fail on the cut-off body; that is no reason to answer 500
            if not meter.cut:
                raise
        if meter.cut and not meter.begun:
            await _too_large(scope, receive, send, limit)


class _Meter:
    """Counts what the route reads of the body, and cuts it off at the limit. What the route then answers is
    dropped: the refusal is the answer."""

    def __init__(self, limit: int, receive: Receive, send: Send) -> None:
        self.limit, self._receive, self._send = limit, receive, send
        self.read, self.cut, self.begun = 0, False, False

    async def receive(self) -> Message:
        if self.cut:
            return {'type': 'http.disconnect'}
        message = await self._receive()
        if message['type'] == 'http.request':
            self.read += len(message.get('body', b''))
            if self.read > self.limit:
                self.cut = True
                return {'type': 'http.disconnect'}
        return message

    async def send(self, message: Message) -> None:
        if self.cut and not self.begun:
            return
        if message['type'] == 'http.response.start':
            self.begun = True
        await self._send(message)


def _stated_length(scope: Scope) -> int | None:
    """None when there is none, or it is not a number; the counting in `_Size` is what holds then."""
    for name, value in scope['headers']:
        if name == b'content-length':
            return int(value) if value.isdigit() else None
    return None


async def _too_large(scope: Scope, receive: Receive, send: Send, limit: int) -> None:
    answer = JSONResponse(
        {'said': f'That is too large: this address takes at most {limit // MIB} MiB.'},
        413,
        headers={'Connection': 'close'},
    )
    await answer(scope, receive, send)


class _Headers:
    """Says what a browser may do with an answer. Plain ASGI, so a stream stays a stream."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers.setdefault('Content-Security-Policy', POLICY)
                headers.setdefault('X-Content-Type-Options', 'nosniff')
                headers.setdefault('Referrer-Policy', 'no-referrer')
                if scope['path'].startswith('/api'):
                    headers.setdefault('Cache-Control', 'no-store')
                    if (news := scope.get('state', {}).get('news')) is not None:  # see `_counted`
                        headers['X-Kairos-News'] = str(news)
                elif scope['path'].startswith('/web/') and '/fonts/' not in scope['path']:
                    # The page's own files: a browser asks each time whether they changed, so that a new
                    # version of Kairos is not shown with the scripts of the one before.
                    headers.setdefault('Cache-Control', 'no-cache')
            await send(message)

        await self.app(scope, receive, with_headers)


def _push(store: Store, over: threading.Event, every: float, address: str) -> None:
    """Every few seconds: sends what waits for the owner to the devices that want it (push.py)."""
    while not over.wait(every):
        try:
            push.send_due(store, address=address)
        except Exception as problem:  # one bad round is tried again at the next, and the thread goes on
            print(f'kairos: push failed: {problem!r}', flush=True)


def _tick(store: Store, over: threading.Event, every: float) -> None:
    """Every few seconds: give out work for projects that want that, and notice machines going off and
    reasons that changed."""
    on: set[str] = set()
    reasons: dict[str, list[Any]] = {}
    waits: dict[str, list[tuple[str, str]]] = {}
    while not over.wait(every):
        steps = (
            clock.beat,  # first: a stretch since the last beat is a gap, before the steps write anything
            proven.settle,
            floor_board.tell_nobody,  # before the news of the round, which may wake the orchestrator with it
            schedule.hold,
            schedule.give_up,
            schedule.start,  # before the tickets: a line late by half its rhythm goes before new builds
            handout.hand_out,  # the tickets: a due line that is not late yet waits for them, as it should
            phases.tick,  # a phase with a command: its command starts when its turn comes (KAI-321)
            phases.ask_if_unchosen,  # a ticket that failed three times, not chosen for in half an hour: owner
            commands.settle_moves,  # a line's command that moves a branch: judged once a machine has looked
            floor_branches.tell_outside,  # after the moves are judged: a branch that moved in another way
            schedule.start,  # again: a line that waited for a review or a build that has just started
            floor_board.tell_stuck,  # before the news of the round: what only the orchestrator starts wakes
            floor_board.tell_named,  # its questions are answered, and it stands in the owner's name
            floor_board.tell_silent,  # a session at work that says nothing, or whose machine went off
            floor_board.tell_held,  # a ticket that waits for the orchestrator says what holds it back
            floor_board.tell_idle,  # the page says why nothing stands at work, and nothing is asked
            standstill.tell,  # half an hour without work: once on the home page and to the phone (KAI-362)
            orchestrator.wake,
            ceilings.tell_ceilings,
            floor_place.tell_needs,
            floor_place.tell_places,
            orchestrator.tell_overturned,
            orchestrator.tell_answers,
            byhand.tidy,
            tickets_claim.free_unseen,  # a claim by a session nothing told about is freed
            pictures.tidy,  # of a question whose ticket closed thirty days ago
            floor_jobs.tidy,  # once a day: what finished thirty days ago
        )
        for step in steps:
            try:
                step(store)
            except Exception as problem:  # one bad step ends neither the clock nor the steps after it
                print(f'kairos: {step.__name__} failed: {problem!r}', flush=True)
        try:
            floor_board.tell_reasons(store, reasons)
            schedule.tell_reasons(store, waits)
            fresh = {m['id'] for m in floor_machines.machines(store) if m['on']}
            if fresh != on:
                on = fresh
                store.tell('', 'machines')
        except Exception as problem:
            print(f'kairos: a round of the clock failed: {problem!r}', flush=True)
