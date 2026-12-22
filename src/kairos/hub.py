"""The hub: the web page, its API, the runners' calls, and the tools for Claude sessions."""

import asyncio
import json
import socket
import threading
import time
import unicodedata
import uuid
from collections.abc import AsyncGenerator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import Body, Depends, FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kairos import (
    __version__,
    asks,
    bring,
    byhand,
    clock,
    crew,
    decisions,
    docs,
    floor,
    pace,
    page,
    projects,
    proven,
    schedule,
    screens,
    tickets,
)
from kairos.door import COOKIE, STAYS, Door
from kairos.errors import Refused, missing
from kairos.front import Front
from kairos.given import only
from kairos.settings import Settings
from kairos.store import Row, Store, now
from kairos.tools import make_tools
from kairos.who import Who, end_key, key_for, keys_of

WEB = Path(__file__).parent / 'web'
LONGEST_ASK = 20_000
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

TEXT = {'text': str}

type Json = Annotated[dict[str, Any], Body()]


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
    clock.beat(store, first=True)  # the time since the last moment the hub was seen at work is not measured
    door = Door(store, settings)
    tools = make_tools(store, door).http_app(path='/', stateless_http=True, host_origin_protection=False)

    @asynccontextmanager
    async def life(app: FastAPI) -> AsyncGenerator[None]:
        over = threading.Event()
        worker = threading.Thread(target=_tick, args=(store, over, ticks), daemon=True)
        worker.start()
        # Each open page, runner and waiting question holds a thread for a while. Python's own few run out.
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(WAITING, 'waits'))
        async with tools.lifespan(app):
            yield
        over.set()

    hub = FastAPI(title='Kairos', docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)
    hub.state.store = store
    floor.end_former_leads(store)
    floor.end_gates(store)
    tickets.end_left_behind(store)
    floor.shorten_reasons(store)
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
    _ticket_routes(hub, store, door)
    _ask_routes(hub, store, door)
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
                elif scope['path'].startswith('/web/') and '/fonts/' not in scope['path']:
                    # The page's own files: a browser asks each time whether they changed, so that a new
                    # version of Kairos is not shown with the scripts of the one before.
                    headers.setdefault('Cache-Control', 'no-cache')
            await send(message)

        await self.app(scope, receive, with_headers)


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
            schedule.hold,
            schedule.give_up,
            schedule.start,  # before the tickets, which would take each place that comes free
            floor.hand_out,  # after the schedule, whose sessions go first; before the news of it
            floor.wake,
            floor.tell_ceilings,
            floor.tell_overturned,
            floor.tell_answers,
            byhand.tidy,
        )
        for step in steps:
            try:
                step(store)
            except Exception as problem:  # one bad step ends neither the clock nor the steps after it
                print(f'kairos: {step.__name__} failed: {problem!r}', flush=True)
        try:
            floor.tell_reasons(store, reasons)
            schedule.tell_reasons(store, waits)
            fresh = {m['id'] for m in floor.machines(store) if m['on']}
            if fresh != on:
                on = fresh
                store.tell('', 'machines')
        except Exception as problem:
            print(f'kairos: a round of the clock failed: {problem!r}', flush=True)


def _owner(door: Door) -> Any:
    def check(request: Request) -> Who:
        who = door.who(request)
        who.only_owner('do this')
        return who

    return Depends(check)


def _person(door: Door) -> Any:
    """The owner, or somebody invited. What they may do in which project is said where it is done: whatever
    is opened this way goes through `may_use` or `may_change`."""

    def check(request: Request) -> Who:
        who = door.who(request)
        if not who.invited:
            who.only_owner('do this')
        return who

    return Depends(check)


def _runner(door: Door) -> Any:
    def check(request: Request) -> str:
        who = door.who(request)
        if who.kind != 'machine':
            raise Refused("This needs a machine's key.", 403)
        if who.bound:  # a runner hears of every project, and which work goes there is not said yet
            raise Refused('Only machines of the owner work for the factory yet.', 403)
        return who.name

    return Depends(check)


def _door_routes(hub: FastAPI, door: Door, settings: Settings) -> None:
    person = _person(door)

    @hub.get('/api/health')
    def health() -> Row:
        return {'ok': True}

    @hub.post('/api/sign-in')
    def sign_in(told: Json, request: Request) -> JSONResponse:
        answer = JSONResponse({'ok': True})
        secure = request.headers.get('x-forwarded-proto', request.url.scheme) == 'https'
        key = only(told, {'key': str}).get('key', '')
        answer.set_cookie(
            COOKIE, door.sign_in(key), max_age=STAYS, httponly=True, samesite='strict',
            secure=secure,
        )  # fmt: skip
        return answer

    @hub.post('/api/sign-out')
    def sign_out() -> JSONResponse:
        answer = JSONResponse({'ok': True})
        answer.delete_cookie(COOKIE)
        return answer

    @hub.get('/api/keys')
    def keys(who: Who = person) -> list[Row]:
        return keys_of(door.store, who)

    @hub.post('/api/keys')
    def new_key(told: Json, who: Who = person) -> Row:
        given = only(told, {'kind': str, 'name': str, 'project': str})
        key = key_for(
            door.store, who, given.get('kind', ''), given.get('name', ''), given.get('project') or None
        )
        door.store.tell('', 'keys')
        return {'key': key, 'address': settings.address}

    @hub.delete('/api/keys/{id}')
    def ends(id: str, who: Who = person) -> Row:
        ended = end_key(door.store, who, id)
        if ended and ended['kind'] == 'machine':
            floor.leave(door.store, ended['name'])
        door.store.tell('', 'keys')
        return {'ended': 1 if ended else 0}


def _people_routes(hub: FastAPI, store: Store, door: Door, settings: Settings) -> None:
    owner = _owner(door)

    @hub.get('/api/people')
    def everybody(who: Who = owner) -> Row:
        """`can_come`: without Cloudflare Access in front, only the owner's key signs anybody in."""
        return {'people': crew.invited(store, who), 'can_come': settings.access}

    @hub.post('/api/people')
    def invite(told: Json, who: Who = owner) -> Row:
        given = only(told, {'address': str, 'name': str})
        return crew.invite(store, who, given.get('address', ''), given.get('name', ''), settings.owner_email)

    @hub.put('/api/people/{id}/projects/{project}')
    def let_into(id: str, project: str, told: Json, who: Who = owner) -> Row:
        crew.let_into(store, who, id, project, only(told, {'role': str}).get('role', ''))
        return {'ok': True}

    @hub.delete('/api/people/{id}')
    def let_go(id: str, who: Who = owner) -> Row:
        crew.let_go(store, who, id)
        return {'ok': True}


def _project_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/overview')
    def overview(who: Who = person) -> Row:
        machines = floor.machines_for(store, who)
        return {
            'me': {'owner': who.owner, 'name': who.name, 'id': who.people[0] if who.people else ''},
            'projects': [
                {
                    **p,
                    'team': crew.team(store, p),
                    'role': who.roles.get(p['id'], 'owner'),
                    'week': decisions.week(store, p['id']),
                    'reserve_gap': floor.reserve_gap(store, p['settings']) if who.owner else '',
                }
                for p in projects.overview(store, who)
            ],
            'asks': [
                {
                    **a,
                    'yours': asks.may_answer(store, who, a),
                    'owners': asks.owners_alone(a),
                    'chat': who.owner,
                }
                for a in asks.waiting(store, who)
            ],
            'on_its_way': [{**a, 'on_its_way': True} for a in floor.on_its_way(store, who)],
            'machines': machines,
            'plans': floor.plans_of(machines),  # the Claude plans, each once, with the machines that use it
            'version': __version__,
            'sessions': floor.sessions(store, who),
            'at': now(),
        }

    @hub.post('/api/projects')
    def create(told: Json, who: Who = owner) -> Row:
        made = projects.create(store, who, **only(told, projects.NEW))
        asks.tell_sign_ins(store)
        return made

    @hub.patch('/api/projects/{project}')
    def update(project: str, told: Json, who: Who = owner) -> Row:
        changed = projects.update(store, who, project, **only(told, projects.CHANGE))
        asks.tell_sign_ins(store)
        floor.tell_ceilings(store)  # a raised number takes its questions away at once
        return changed

    @hub.get('/api/projects/{project}/activity')
    def activity(project: str, who: Who = person, before: int = 0) -> list[Row]:
        who.may_use(project)
        return store.all(
            'SELECT * FROM activity WHERE project = ? AND (? = 0 OR id < ?) ORDER BY id DESC LIMIT 100',
            project,
            before,
            before,
        )

    @hub.get('/api/search')
    def search(words: str, project: str = '', who: Who = person) -> list[Row]:
        return docs.search(store, who, words, project)

    @hub.get('/api/news')
    async def news(request: Request, who: Who = person) -> StreamingResponse:
        """Tells an open page which version is here, and what to fetch again. Never the data itself."""

        async def stream() -> AsyncGenerator[str]:
            after = store.count
            yield f'event: open\ndata: {json.dumps({"version": hub.state.version})}\n\n'
            while not (store.over or await request.is_disconnected()):
                after, topics = await asyncio.to_thread(store.news, after, 15.0)
                try:  # they may have been taken out of a project, or let go, while this page was open
                    now_is = await asyncio.to_thread(door.who, request)
                except Refused:
                    return
                theirs = [(project, topic) for project, topic in topics if _may_hear(now_is, project)]
                yield f'data: {json.dumps(theirs)}\n\n' if theirs else ': still here\n\n'

        return StreamingResponse(
            stream(),
            media_type='text/event-stream',
            headers={'X-Accel-Buffering': 'no', 'Cache-Control': 'no-store'},
        )


def _may_hear(who: Who, project: str) -> bool:
    """'' is the whole factory and '*' is everything: neither names a project."""
    return project in ('', '*') or who.sees(project)


def _ticket_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)
    base = '/api/projects/{project}/tickets'

    @hub.get(base)
    def board(project: str, who: Who = person) -> list[Row]:
        return floor.board(store, who, project)

    @hub.post(base)
    def add(project: str, told: Json, who: Who = person) -> Row:
        return tickets.add(store, who, project, **{'title': '', **only(told, tickets.NEW)})

    @hub.get(base + '/{key}')
    def one(project: str, key: str, who: Who = person) -> Row:
        return floor.ticket(store, who, project, key)

    @hub.patch(base + '/{key}')
    def edit(project: str, key: str, told: Json, who: Who = person) -> Row:
        return tickets.edit(store, who, project, key, **only(told, tickets.CHANGE))

    @hub.post(base + '/{key}/move')
    def move(project: str, key: str, told: Json, who: Who = person) -> Row:
        given = only(told, {'state': str, 'why': str, 'before': str})
        with store.change():
            if given.get('state'):
                tickets.move(store, who, project, key, given['state'], given.get('why', ''))
            if 'before' in told:  # null puts it last
                tickets.place(store, who, project, key, given.get('before'))
        return floor.ticket(store, who, project, key)

    @hub.post(base + '/{key}/comment')
    def comment(project: str, key: str, told: Json, who: Who = person) -> Row:
        tickets.comment(store, who, project, key, only(told, TEXT).get('text', ''))
        return floor.ticket(store, who, project, key)

    @hub.post(base + '/{key}/start')
    def start(project: str, key: str, told: Json, who: Who = person) -> Row:
        return floor.start(
            store, who, project, key, **only(told, {'role': str, 'machine': str, 'words': str})
        )


def _ask_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)

    @hub.post('/api/asks/{id}')
    def answer(id: str, told: Json, who: Who = person) -> Row:
        """The first valid answer wins, and it wakes exactly the session that asked. Where nobody can hear it,
        nothing is kept, and the question stays open with the reason."""
        ask = floor.answer_card(store, who, id, only(told, {'answer': str}).get('answer', ''))
        if ask['kind'] == 'permission':
            floor.let_on(store, floor.session(store, ask['session'])['machine'])
        return ask


def _decision_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/decisions')
    def every(project: str, who: Who = person, before: float = 0) -> list[Row]:
        return decisions.every(store, who, project, before)

    @hub.post('/api/decisions/{id}/overturn')
    def overturn(id: str, told: Json, who: Who = owner) -> Row:
        one = decisions.overturn(store, who, id, only(told, {'instead': str}).get('instead', ''))
        floor.tell_overturned(store)
        return one


def _document_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)
    base = '/api/projects/{project}/docs'

    @hub.get(base)
    def tree(project: str, who: Who = person) -> list[Row]:
        return docs.tree(store, who, project)

    @hub.get(base + '/{path:path}')
    def one(project: str, path: str, who: Who = person) -> Row:
        return {**docs.get(store, who, project, path), 'history': docs.history(store, who, project, path)}

    @hub.put(base + '/{path:path}')
    def save(project: str, path: str, told: Json, who: Who = person) -> Row:
        given = only(told, {'body': str, 'title': str, 'version': int})
        return docs.save(store, who, project, path, **{'body': '', **given})

    @hub.delete(base + '/{path:path}')
    def remove(project: str, path: str, who: Who = owner) -> Row:
        docs.remove(store, who, project, path)
        return {'ok': True}


def _removed_screen_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/removed-screens')
    def removed(project: str, who: Who = person) -> list[Row]:
        return screens.removed(store, who, project)

    @hub.post('/api/projects/{project}/removed-screens/{id}')
    def bring_back(project: str, id: str, who: Who = owner) -> Row:
        return screens.bring_back(store, who, project, id)


def _screen_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/screens')
    def all(project: str, who: Who = person) -> list[Row]:
        return screens.every(store, who, project)

    @hub.get('/api/projects/{project}/screens/{id}')
    def one(project: str, id: str, who: Who = person) -> Row:
        return screens.get(store, who, project, id)

    @hub.delete('/api/projects/{project}/screens/{id}')
    def remove(project: str, id: str, who: Who = owner) -> Row:
        screens.remove(store, who, project, id)
        return {'ok': True}

    @hub.post('/api/projects/{project}/screens/{id}/entries')
    def add_entry(project: str, id: str, body: Json, who: Who = person) -> Row:
        return {'id': screens.put_entry(store, who, project, id, body)}

    @hub.delete('/api/projects/{project}/screens/{id}/entries/{entry}')
    def remove_entry(project: str, id: str, entry: str, who: Who = owner) -> Row:
        screens.remove_entry(store, who, project, id, entry)
        return {'ok': True}

    @hub.post('/api/projects/{project}/files')
    def upload(project: str, file: Annotated[UploadFile, File()], who: Who = person) -> Row:
        data = file.file.read(bring.LARGEST + 1)
        return {'id': bring.picture(store, who, project, file.filename or '', file.content_type or '', data)}

    @hub.get('/api/files/{id}')
    def download(id: str, who: Who = person) -> FileResponse:
        row = bring.picture_file(store, who, id)
        headers = {'Cache-Control': 'private, max-age=86400'}
        return FileResponse(store.files / row['id'], media_type=row['type'], headers=headers)


def _agent_routes(hub: FastAPI, store: Store, door: Door) -> None:
    """For programs beside a Claude session: the plugin's start and the files it sends."""

    @hub.get('/api/agent/project')
    def project(repo: str, request: Request) -> Row:
        who = door.program(request)
        found = projects.by_repo(store, repo)
        if found is None or (who.bound and not who.sees(found['id'])):
            raise missing('A project with that repository')
        who.may_use(found['id'])
        return {k: found[k] for k in ('id', 'name', 'about')}

    @hub.post('/api/agent/session')
    def state(told: Json, request: Request) -> Row:
        return {'ok': byhand.heard(store, door.program(request), told)}

    @hub.get('/api/agent/key')
    def fits(request: Request) -> Row:
        """May this key stay on a machine, for the sessions opened there by hand? With the owner's, every
        session would answer for the owner; one of a session ends with it."""
        who = door.program(request)
        if who.kind != 'agent' or who.session:
            raise Refused('It must be a key for Claude Code, made under Settings, Connect a computer.', 403)
        return {'project': who.project}

    @hub.post('/api/agent/bring/{word}')
    def take(word: str, told: Json) -> Row:
        return bring.take(store, bring.who_brings(store, word), told)

    @hub.post('/api/agent/bring/{word}/picture')
    def picture(word: str, file: Annotated[UploadFile, File()]) -> Row:
        who = bring.who_brings(store, word)
        data = file.file.read(bring.LARGEST + 1)
        kind = file.content_type or ''
        return {'id': bring.picture(store, who, who.project or '', file.filename or '', kind, data)}


def _pace_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)

    @hub.get('/api/projects/{project}/pace')
    def pace_of(project: str, who: Who = person) -> Row:
        """How fast the work goes, from the board's activity (see pace.py). Whoever may see the board."""
        who.may_use(project)
        return pace.flow(store, project)


def _floor_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)

    @hub.get('/api/projects/{project}/time')
    def time_per_week(project: str, who: Who = person) -> list[Row]:
        who.may_use(project)
        return clock.weeks(store, project)

    @hub.get('/api/projects/{project}/sessions')
    def all(project: str, who: Who = person) -> list[Row]:
        return floor.sessions(store, who, project)

    @hub.get('/api/projects/{project}/roles/{id}')
    def role(project: str, id: str, who: Who = person) -> Row:
        return floor.role(store, who, project, id)

    @hub.get('/api/sessions/{id}')
    def one(id: str, who: Who = person) -> Row:
        return floor.one_session(store, who, id)

    @hub.post('/api/sessions/{id}/say')
    def say(id: str, told: Json, who: Who = person) -> Row:
        floor.say(store, who, id, only(told, TEXT).get('text', ''))
        return {'ok': True}

    @hub.post('/api/sessions/{id}/stop')
    def stop(id: str, who: Who = person) -> Row:
        floor.stop(store, who, id)
        return {'ok': True}

    @hub.get('/api/projects/{project}/branches')
    def branches(project: str, who: Who = person) -> list[Row]:
        return floor.branches(store, who, project)

    @hub.get('/api/projects/{project}/thread')
    def thread(project: str, who: Who = owner) -> Row:
        return floor.conversation(store, who, project)

    @hub.post('/api/projects/{project}/thread')
    def talk(project: str, told: Json, who: Who = owner) -> Row:
        floor.talk(store, who, project, only(told, TEXT).get('text', ''))
        return {'ok': True}


def _retry_routes(hub: FastAPI, store: Store, door: Door) -> None:
    person = _person(door)

    @hub.post('/api/sessions/{id}/retry')
    def retry(id: str, who: Who = person) -> Row:
        return floor.retry(store, who, id)


def _schedule_routes(hub: FastAPI, store: Store, door: Door) -> None:
    owner = _owner(door)
    person = _person(door)
    base = '/api/projects/{project}/schedule'

    @hub.get(base)
    def every(project: str, who: Who = person) -> Row:
        return schedule.every(store, who, project)

    @hub.post(base)
    def add(project: str, told: Json, who: Who = owner) -> Row:
        return schedule.add(store, who, project, only(told, schedule.SHAPE))

    @hub.patch(base + '/{id}')
    def change(project: str, id: str, told: Json, who: Who = owner) -> Row:
        return schedule.change(store, who, project, id, only(told, schedule.SHAPE))

    @hub.delete(base + '/{id}')
    def remove(project: str, id: str, who: Who = owner) -> Row:
        schedule.remove(store, who, project, id)
        return {'ok': True}

    @hub.post(base + '/{id}/again')
    def again(project: str, id: str, who: Who = owner) -> Row:
        return schedule.again(store, who, project, id)


class Takes:
    """Per machine, the one call for work that counts. A runner that starts (hello) or asks again gives up the
    calls before it: one still open would take a job and answer nowhere, and the job would wait for the next
    offer (KAI-64)."""

    def __init__(self) -> None:
        self._newest: dict[str, str] = {}

    def begin(self, name: str) -> Callable[[], bool]:
        """A new call of the machine: what it returns says whether that call still counts."""
        call = self._newest[name] = uuid.uuid4().hex
        return lambda: self._newest.get(name) == call

    def give_up(self, name: str) -> None:
        self._newest.pop(name, None)


def _stamp(told: Json) -> float | None:
    """The stamp of a take a runner leaves (`left`), or None when it leaves none. Any other value is refused:
    it must never read as a job that was done."""
    if 'left' not in told:
        return None
    if isinstance(told['left'], bool) or not isinstance(told['left'], (int, float)):
        raise Refused('A job a runner leaves names the time it was taken.', 400)
    return float(told['left'])


def _over_route(hub: FastAPI, takes: Takes, known: Any) -> None:
    """A runner that is over takes no more work: its open call for work gives up now."""

    @hub.post('/api/runner/over')
    def over(name: str = known) -> Row:
        takes.give_up(name)
        return {'ok': True}


def _runner_routes(hub: FastAPI, store: Store, door: Door) -> None:
    known = _runner(door)
    takes = Takes()

    def check(name: str = known) -> str:
        floor.check_version(store, name)
        return name

    machine = Depends(check)
    _over_route(hub, takes, known)

    @hub.post('/api/runner/hello')
    def hello(told: Json, name: str = known) -> Row:
        floor.check_version(store, name, told)
        takes.give_up(name)  # a runner that starts: the calls of the one before it give up
        floor.hello(store, name, told)
        return {'name': name}

    @hub.post('/api/runner/report')
    def report(told: Json, name: str = known) -> Row:
        floor.check_version(store, name, told)
        floor.report(store, name, told)
        return {'repos': _repos(store)}

    @hub.post('/api/runner/take')
    async def take(request: Request, name: str = machine) -> list[Row]:
        """Waits up to twenty seconds for work, so a job starts at once without asking all the time. Only the
        newest call of a machine gets work: an older one gives up (see `Takes`)."""
        until = time.monotonic() + 20
        mine = takes.begin(name)
        while mine():  # looks again at least once a second: a newer call of the machine gives this one up
            after = store.count
            await asyncio.to_thread(door.who, request)  # its key may have ended while it waited
            jobs = await asyncio.to_thread(floor.take, store, name, mine)
            if jobs or store.over or time.monotonic() > until or not mine():
                return jobs
            await asyncio.to_thread(store.wait, after, min(1.0, max(0.1, until - time.monotonic())))
        return []

    @hub.post('/api/runner/jobs/{id}')
    def finished(id: str, told: Json, name: str = machine) -> Row:
        reason = str(told.get('reason') or '')
        left = _stamp(told)  # a runner over before the job would start: the stamp of the take it leaves
        floor.finished(store, name, id, str(told.get('error', '')), told.get('away') is True, reason, left)
        return {'ok': True}

    @hub.post('/api/runner/sessions/{id}')
    def heard(id: str, told: Json, name: str = machine) -> Row:
        return {'state': floor.heard(store, name, id, told)}

    @hub.post('/api/runner/sessions/{id}/key')
    def session_key(id: str, name: str = machine) -> Row:
        return {'key': floor.new_key(store, name, id)}


def _hook_routes(hub: FastAPI, store: Store, door: Door) -> None:
    @hub.post('/api/hook/permission')
    def ask(told: Json, request: Request) -> Row:
        """Claude Code asks whether a session may do something. Only the owner says yes."""
        who = door.who(request)
        if who.session is None:
            raise Refused('Only a session Kairos started asks this way.', 403)
        return {'id': _permission_ask(store, who, told)['id']}

    @hub.get('/api/hook/permission/{id}')
    async def answer(id: str, request: Request) -> Row:
        """Waits up to twenty seconds for the owner's answer. The session asks again until there is one."""
        until = time.monotonic() + 20
        while True:
            after = store.count
            who = await asyncio.to_thread(door.who, request)  # its key may have ended while it waited
            row = asks.get(store, id)
            if who.session is None or row['session'] != who.session:
                raise Refused('That is not your question.', 403)
            who.may_add(row['project'])  # nor is it allowed anything once somebody behind it left
            held = floor.session(store, who.session)['state'] == 'held'  # there is no place for it yet
            if (row['answered'] is not None and not held) or store.over or time.monotonic() > until:
                settled = row['answer'] == asks.ELSEWHERE and not row['answered_by']
                if row['answered'] is not None and not held:
                    floor.handed(store, row)  # from now on the answer is the program's, not words for it
                return {'answer': None if held else row['answer'], **({'settled': True} if settled else {})}
            await asyncio.to_thread(store.wait, after, max(0.1, until - time.monotonic()))


def _repos(store: Store) -> list[Row]:
    """What a runner needs to know of each project. `closed`: branches whose ticket is finished."""
    out = []
    for row in store.all("SELECT id FROM projects WHERE archived = 0 AND repo != ''"):
        project = projects.get(store, row['id'])
        done = tickets.closed_keys(store, row['id'])
        branches = store.all(
            "SELECT key, branch, session FROM tickets WHERE project = ? AND branch != ''", row['id']
        )
        closed = [t['branch'] for t in branches if t['key'] in done and not t['session']]
        out.append(
            {
                'id': project['id'],
                'repo': project['repo'],
                'branch': project['settings']['branch'],
                'closed': closed,
            }
        )
    return out


def _shown(given: Row) -> tuple[str, list[str]]:
    """Everything a session wants to do, in words the owner can read. What is not shown cannot be allowed."""
    parts = [str(given['command'])] if 'command' in given else []
    for name, value in given.items():
        if name != 'command':
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            parts.append(f'{name}: {text}')
    # A character that shows nothing, or turns the text around, is written out.
    whole = ''.join(
        c if c in '\n\t' or unicodedata.category(c)[0] != 'C' else f'\\u{ord(c):04x}'
        for c in '\n\n'.join(parts)
    )
    if len(whole) <= LONGEST_ASK:
        return whole, ['Allow', 'Deny']
    said = f'This is too long to show: {len(whole)} characters. So it cannot be allowed here. It begins with:'
    return f'{said}\n\n{whole[:2000]}', ['Deny']


def _permission_ask(store: Store, who: Who, told: Row) -> Row:
    one = floor.session(store, who.session or '')
    tool, given = str(told.get('tool_name', 'a tool')), told.get('tool_input') or {}
    detail, options = _shown(given)
    question = f'May {one["name"]} use {tool}?'
    with store.change():
        ask = asks.add(
            store, who, one['project'], question, detail, options, one['ticket'],
            'permission',
        )  # fmt: skip
        if floor.session(store, one['id'])['state'] != 'held':
            store.set('sessions', {'id': one['id']}, state='waiting', waiting=question, updated=now())
    store.tell(one['project'], 'sessions')
    return ask
