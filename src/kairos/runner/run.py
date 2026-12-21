"""The runner's two loops: one takes jobs from the hub, one tells the hub what is on this machine."""

import contextlib
import json
import os
import pwd
import re
import socket
import ssl
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from kairos import __version__
from kairos.errors import Refused
from kairos.projects import repo_key
from kairos.runner import machine, reading, shared, slots
from kairos.runner.agents import Ask, CodingAgent, Order, agents
from kairos.runner.config import KEY, Config, holds_key
from kairos.runner.hold import hold
from kairos.runner.session import Running, end_left_behind
from kairos.runner.workspace import Workspaces, git_dir_of
from kairos.store import Row

REPORT = 15.0
# The pauses between the tries of one news for a session: about four minutes in all.
TELLS = (1, 2, 5, 10, 30, 60, 60, 60)
LOOK_AT_PLAN = 600.0
FETCH = 180.0
FULL_AGAIN = 1200.0  # a report too large is sent without its files; the full one is tried again this often
ASLEEP = 1800.0  # a quiet session's program is closed after this; a message on the page wakes it again
UNKNOWN = (
    "The factory does not know this machine's key: make a new one under Settings, Connect a computer, "
    'and run `kairos join --again` with it.'
)
SESSION_KEY = re.compile(r'sessions/[^/]+/key')  # the path the hub asks a session's key on
NOT_UNDERSTOOD = (
    "The factory's answer was not understood: look at any proxy between this machine and the factory."
)
REDIRECTED = (
    'The factory answered with a redirect ({code}), not with its own words: its address may be an old one, '
    'or a sign-in or proxy sends it on; /mcp and /api/agent must be open to programs there, see '
    '"From outside" in docs/install.md.'
)
SIGN_IN = (
    'The factory answers {code} with a page, not with its own words, so a sign-in may stand in front of it; '
    '/mcp and /api/agent must be open to programs there, see "From outside" in docs/install.md.'
)
SHORT = 200  # the most characters of the factory's own words that are shown: one line
NO_NAME = (
    "The factory's address was not found from this machine, so it keeps trying: check the address this "
    'runner is joined to.'
)
NO_TRUST = (
    "This machine does not trust the factory's certificate, so it keeps trying: check the certificate of "
    'the factory, and of any proxy before it.'
)
NO_NAME_ONCE = "The factory's address was not found from this machine: check the address of the factory."
NO_TRUST_ONCE = (
    "This machine does not trust the factory's certificate: check the certificate of the factory, and of any "
    'proxy before it.'
)


class Unheard(Refused):
    """An answer of the factory that is not the hub's words: a page, a redirect, JSON of another shape. The
    loops say it and try again; it is not a refusal of this machine's key, which ends the runner."""


def say(text: str) -> None:
    print(f'kairos: {text}', flush=True)


def anything(_: Any) -> bool:
    return True


# News fields that are lists of ids: each id once, in the order it came. `costs` are the parts of the cost,
# one per turn, each with its mark: the hub counts each mark once. Any other field is a standing: the newer
# one says what it is now.
IDS = ('took', 'given', 'lost', 'settled')


def _merged(older: Row, newer: Row) -> Row:
    """News of one session as one, for what the hub did not get yet. Lines keep their order, the id lists are
    joined, the cost parts are joined by their marks, and any other field is what the newer one says. No
    amount is added here: a part is counted by the hub, once."""
    out = {**older, **newer}
    if lines := [*older.get('lines', []), *newer.get('lines', [])]:
        out['lines'] = lines
    for name in IDS:
        if name in older or name in newer:
            out[name] = list(dict.fromkeys([*older.get(name, []), *newer.get(name, [])]))
    if costs := [*older.get('costs', []), *newer.get('costs', [])]:
        out['costs'] = list({part['mark']: part for part in costs}.values())
    return out


def is_row(body: Any) -> bool:
    return isinstance(body, dict)


def is_key(body: Any) -> bool:
    return isinstance(body, dict) and isinstance(body.get('key'), str)


def has_state(body: Any) -> bool:
    return isinstance(body, dict) and 'state' in body  # the state may be none: the hub says what it has


def is_report(body: Any) -> bool:
    return isinstance(body, dict) and isinstance(body.get('repos'), list)


def is_jobs(body: Any) -> bool:
    return isinstance(body, list) and all(
        isinstance(job, dict) and 'id' in job and 'kind' in job for job in body
    )


def causes(problem: BaseException) -> list[BaseException]:
    """The error and what it was raised from, each in turn."""
    out: list[BaseException] = []
    at: BaseException | None = problem
    while at is not None and len(out) < 10:
        out.append(at)
        at = at.__cause__ or at.__context__
    return out


def unreached(problem: httpx.TransportError, retrying: bool = True) -> str:
    """Why no connection to the factory was made, in one sentence that points at the cause."""
    found = causes(problem)
    if any(isinstance(one, socket.gaierror) for one in found):
        return NO_NAME if retrying else NO_NAME_ONCE
    if any(isinstance(one, ssl.SSLError) for one in found):
        return NO_TRUST if retrying else NO_TRUST_ONCE
    if not retrying:
        return 'The factory cannot be reached from this machine: check its address.'
    return 'The factory cannot be reached from this machine, so it keeps trying: check its address.'


def plain(problem: BaseException, retrying: bool = True) -> str:
    """What a person is shown for a failure with the factory or on this machine: the hub's own words when the
    answer is the hub's, else one sentence on what is wrong. Never the error's own text: it holds the address,
    a page of somebody else's, or a key. `retrying` is False for a command that stops at the failure, so the
    sentence does not say that this machine keeps trying."""
    if isinstance(problem, Refused):
        return problem.said
    if isinstance(problem, httpx.HTTPStatusError):
        return _status(problem)
    if isinstance(problem, httpx.TimeoutException):
        if not retrying:
            return 'The factory did not answer in time.'
        return 'The factory did not answer in time, so this machine keeps trying.'
    if isinstance(problem, httpx.TransportError):
        return unreached(problem, retrying)
    if isinstance(problem, json.JSONDecodeError):
        return NOT_UNDERSTOOD
    return f'This machine failed ({type(problem).__name__}).'


def _status(problem: httpx.HTTPStatusError) -> str:
    """An answer that is not a success. The factory's own words are shown only when they are one short line of
    printable text that holds no piece of the key that was sent; otherwise one sentence with the status."""
    answer = problem.response
    code = answer.status_code
    try:
        body = answer.json()
    except ValueError:  # no JSON at all: a page
        body = None
    said = body.get('said') if isinstance(body, dict) else None
    key = problem.request.headers.get('Authorization', '').removeprefix('Bearer ')
    fit = isinstance(said, str) and bool(said) and len(said) <= SHORT and said.isprintable()
    if fit and not holds_key(said, key):
        return said
    if 300 <= code < 400:
        return REDIRECTED.format(code=code)
    if code in (401, 403) and body is None:
        return SIGN_IN.format(code=code)
    if code >= 500:
        return f'The factory failed ({code}, with no words of its own): look at it and any proxy before it.'
    return (
        f"The factory's answer was not understood ({code}, no words of its own): look at any proxy "
        'between this machine and it.'
    )


# What a runner says when its settings name a session user: its sessions do not start yet (design/session-git,
# step 2 starts them in places). The places, their looks at Claude and the count of places are there already.
NOT_READY = (
    'This runner names a session user in its settings, but that is not ready yet, so it starts no session: '
    'remove session_user from runner.toml, and start again.'
)
# What a runner with a session user says of what it cannot do there yet: one sentence each, with the way out.
CLOUD_REFUSED = (
    "This runner has a session user, so it starts no session in Claude's cloud yet (that is a ticket of its "
    'own): give this role another coding agent, or take session_user out of runner.toml.'
)
NO_PLACES = (
    'This runner has a session user, but no place for its sessions is set up, so it starts no session '
    '(docs/install.md says how to set the places up).'
)


def few_places(room: int, places: int) -> str:
    """One sentence for fewer places than the room of runner.toml; '' when the places are enough."""
    if places >= room:
        return ''
    which = 'place is' if places == 1 else 'places are'
    return (
        f'This runner has room for {room} sessions, but only {places} {which} set up for its session user, '
        f'so it runs {places} at once (docs/install.md says how to set up the rest).'
    )


def places_of(config: Config) -> tuple[slots.Places | None, int | None]:
    """The places of a machine's sessions, and the group its session user shares with this runner. Both None
    when the machine has no session user: its sessions run as the runner's own user, as they always did."""
    if not config.session_user:
        return None, None
    try:
        group = pwd.getpwnam(config.session_user).pw_gid
    except KeyError:
        raise Refused(
            f'The session user {config.session_user}, named in runner.toml, is not a user of this machine.'
        ) from None
    return slots.Units(places=len(slots.installed_places(config.room))), group


class Runner:
    def __init__(
        self,
        config: Config,
        known: dict[str, CodingAgent] | None = None,
        seats: slots.Places | None = None,
        group: int | None = None,
    ) -> None:
        self.config = config
        self.seats = seats  # None: sessions run as this runner's user, as they always did
        # The group of the work folders with a session user: its own, else this runner's (tests' stand-in).
        self.group = os.getgid() if group is None else group
        known = agents() if known is None else known
        self._known = known
        self.agents = {k: a for k, a in known.items() if k in config.agents and self._available(a)}
        # Sessions in places share the work folders with their user: what git reads there is protected.
        self.spaces = Workspaces(config.root, config.rewrite, shared=self.seats is not None, group=self.group)
        self.look_folder = config.root / 'probe'  # where a look at Claude is made: no work is kept there
        if self.seats is not None:
            self.look_folder.mkdir(parents=True, exist_ok=True)
        self.running: dict[str, Running] = {}
        self._kinds = {
            'start': self._start,
            'say': self._say,
            'stop': self._stop,
            'look': self._look,
            'see': self._see,
        }
        self.over = threading.Event()
        self._reports = threading.Lock()  # one at a time, so an older look never comes after a newer one
        self._turns: dict[str, threading.Lock] = {}
        self._thrown: dict[str, Running] = {}  # whose folder goes when their program ended
        self._state: Row = {}
        self._state_at = 0.0
        self._fetched: dict[str, float] = {}
        self._setup: dict[str, Row] = {}  # per repository: can this machine fetch it, and push to it
        self._projects: list[Row] = []
        self._lean_since: float | None = None  # when the factory last refused the full report, if it did
        self._jobs: dict[str, Row | None] = {}  # what came of each; None while it is being done
        self._keys: set[str] = {config.key}  # every key this runner was given: none may reach its log
        self._held = threading.Lock()  # one thread at a time reads or adds to the keys
        self._standing: dict[str, Row] = {}  # news of a session that the hub did not get yet
        self._standing_lock = threading.Lock()
        self.hub = httpx.Client(
            base_url=config.address,
            headers={**config.headers, 'Authorization': f'Bearer {config.key}'},
            timeout=40,
        )

    def _available(self, agent: CodingAgent) -> bool:
        if self.seats is None:
            return agent.there()
        return not agent.far  # a session user's places: Claude Code is looked at there, see _asking

    def _asking(self, environment: dict[str, str], patient: bool = True) -> Ask | None:
        """How the looks at Claude are asked: as the session user, in a place of its own, when there is one.
        None asks as this runner's own user, as a machine without a session user does. `patient`: a look waits
        for a free place; the report, which must not wait, does not."""
        if self.seats is None:
            return None
        seats = self.seats

        def look(*command: str, wait: float = 20) -> str:
            said = seats.probe(self.look_folder, list(command), environment, wait, patient)
            return said.strip()

        return look

    # Calls to the hub

    def post(self, path: str, told: Row, shaped: Callable[[Any], bool] = anything) -> Any:
        """The one place where an answer of the hub is read. Whatever is not what it should be, a page of a
        proxy, a redirect, JSON of another shape, is `Refused` with one sentence, so that every loop that
        catches `Refused` also goes on trying at its own pace."""
        answer = self.hub.post(f'/api/runner/{path}', json=told)
        # A refused machine key is one sentence. The hub's own words are not shown for it: the key may be in
        # them. A session's key is refused for reasons of its own, which the hub says in plain words.
        if answer.status_code == 401 or (answer.status_code == 403 and not SESSION_KEY.fullmatch(path)):
            raise Refused(UNKNOWN, 403)
        if 300 <= answer.status_code < 400:
            raise Unheard(REDIRECTED.format(code=answer.status_code))
        answer.raise_for_status()
        try:
            body = answer.json()
        except ValueError:  # no JSON at all: a page, or nothing
            raise Unheard(NOT_UNDERSTOOD) from None
        if not shaped(body):
            raise Unheard(NOT_UNDERSTOOD)
        return body

    def _key(self, session: str) -> Row:
        """The session's key. When the hub refuses it, the session is over, being stopped, or not here: what
        `plain` says of it is shown, not the error of the connection."""
        try:
            key = self.post(f'sessions/{session}/key', {}, shaped=is_key)
        except httpx.HTTPStatusError as problem:
            if problem.response.status_code not in (403, 409):
                raise
            raise Refused(plain(problem)) from None
        with self._held:
            self._keys.add(key['key'])
        return key

    def tell(self, session: str, news: Row) -> str:
        """Reports on a session. A hub that is away for a moment loses nothing: this waits for it. When it
        stays away, the news is kept as the session's standing, and the next report tells it again."""
        news = _merged(self._take_standing(session), news)
        for pause in TELLS:
            try:
                return self.post(f'sessions/{session}', news, shaped=has_state)['state']
            except (httpx.TransportError, httpx.HTTPStatusError, Unheard) as problem:
                if isinstance(problem, httpx.HTTPStatusError) and problem.response.status_code < 500:
                    say(plain(problem))
                    return ''
                if self.over.wait(pause):
                    break
        self._keep_standing(session, news)
        return ''

    def _take_standing(self, session: str) -> Row:
        with self._standing_lock:
            return self._standing.pop(session, {})

    def _keep_standing(self, session: str, news: Row) -> None:
        """The news that is not with the hub yet. Newer news of the session goes after it."""
        with self._standing_lock:
            self._standing[session] = _merged(news, self._standing.get(session, {}))

    def _tell_standing(self) -> None:
        """Tells the hub again what it did not get, once a round, and keeps what still does not arrive."""
        with self._standing_lock:
            pending, self._standing = self._standing, {}
        for session, news in pending.items():
            try:
                self.post(f'sessions/{session}', news, shaped=has_state)
            except (httpx.TransportError, httpx.HTTPStatusError, Unheard) as problem:
                if isinstance(problem, httpx.HTTPStatusError) and problem.response.status_code < 500:
                    say(plain(problem))  # the hub refuses it: no round would change that
                    continue
                self._keep_standing(session, news)

    def _fault(self, problem: BaseException) -> None:
        """A fault in this code, not an answer of the factory: its whole traceback goes to the runner's log.
        A traceback shows lines of code and the text of the error, so every key this runner holds is taken out
        of it first. When that cannot be done, the log gets the kind of the error only, never its text, which
        may hold a key. This never raises: the job is reported all the same."""
        if isinstance(problem, (Refused, httpx.HTTPError)):
            return
        try:
            with self._held:  # no key is added while the traceback is cleaned
                text = ''.join(traceback.format_exception(problem))
                for key in self._keys:
                    found = KEY.fullmatch(key)
                    for piece in (key, found[1]) if found else (key,):
                        text = text.replace(piece, '(not shown here)')
        except Exception:
            text = (
                f'This machine failed ({type(problem).__name__}), and its traceback could not be cleaned of '
                'keys, so it is not shown.'
            )
        with contextlib.suppress(Exception):  # if the log is gone too, nothing more can be done here
            print(text, file=sys.stderr, flush=True)

    # Jobs

    def work(self) -> None:
        pause, failing = 1.0, False  # said once when it begins, and once when it is over
        while not self.over.is_set():
            try:
                jobs = self.post('take', {}, shaped=is_jobs)
                pause = 1.0
                if failing:
                    say('the factory answers again.')
                    failing = False
            except (httpx.HTTPError, Refused) as problem:
                if not failing:
                    say(plain(problem))
                failing = True
                self.over.wait(pause)
                pause = min(pause * 2, 60)
                continue
            for job in jobs:
                if job['id'] in self._jobs:
                    self._finished(job['id'])
                    continue
                self._jobs[job['id']] = None
                threading.Thread(target=self.do, args=(job,), daemon=True).start()

    def do(self, job: Row) -> None:
        """One job. Jobs for the same session wait for each other."""
        error, away, reason = '', False, ''
        with self._turns.setdefault(job.get('session', job['id']), threading.Lock()):
            try:
                away = bool(self._kinds[job['kind']](job))
            except (
                Exception
            ) as problem:  # whatever went wrong belongs on the ticket, and its traceback in the log
                error = plain(problem)
                reason = self._reason_of(job, str(problem)) or (
                    problem.why if isinstance(problem, Refused) else ''
                )
                say(f'{job["kind"]} failed: {error}')
                self._fault(problem)
                if 'session' in job and self._still_away(job['session']):
                    self.tell(job['session'], {'away': True})  # before the error: it is not over
                elif job['kind'] in ('start', 'say') and 'session' in job and not self.over.is_set():
                    # Not while this runner ends: its work may go on elsewhere, and the next one says so.
                    self.tell(job['session'], {'away': False})  # nothing of it runs elsewhere: it failed here
            if error and self.over.is_set() and job['kind'] in ('start', 'say'):
                return  # cut off by this runner's own end: the next one is offered this again
            self._jobs[job['id']] = {'error': error, 'away': away, 'reason': reason}
            self._finished(job['id'])  # before the next job, such as a stop: else the hub hears that first

    def _reason_of(self, job: Row, text: str) -> str:
        """Why a job failed, as the agent of its session names it from the words of the failure, so that a
        sign-in is named whichever report comes first. '' when the agent does not know."""
        agent = self._known.get(job.get('agent') or '')
        return agent.reason_of(text) if agent else ''

    def _finished(self, id: str) -> None:
        """Tells what came of a job. When this gets lost the hub offers the job again, and hears it then."""
        if (came := self._jobs[id]) is None:
            return
        try:
            self.post(f'jobs/{id}', came)
        except (httpx.HTTPError, Refused) as problem:
            say(f'could not report a job: {plain(problem)}')

    def _start(self, job: Row) -> None:
        self._give(self._open(job, first=job['prompt']), job['prompt'], job['id'])

    def _say(self, job: Row) -> None:
        running = self.running.get(job['session'])
        if running is None or not running.say(job['text'], job['id']):
            self._give(self._open(job), job['text'], job['id'])

    def _give(self, running: Running, text: str, job: str) -> None:
        """The first words for a program that starts. When it is gone before it had them, the job fails: so
        the hub knows that nobody heard them."""
        if not running.say(text, job):
            self.running.pop(running.id, None)
            running.stop()
            raise Refused(running.why() or 'The program was gone before it heard anything.')

    def _stop(self, job: Row) -> bool:
        """Whether it was only asked to stop: its work goes on outside this machine until it heard that."""
        id = job['session']
        running = self.running.get(id)
        if running and not (running.alive and running.agent.away(running.order)):
            self.running.pop(id).stop()
            running = None
        if not running:  # only now: its work may have gone elsewhere just before its program ended
            if not self._kept(id) and job.get('away') and not job.get('owner'):
                raise Refused(
                    'This machine no longer has the notes of that session, so it cannot stop it.',
                    why='machine',
                )
            if not (again := self._still_away(id)):
                self.tell(id, {'state': 'ended', 'away': False})
                return False
            # Only to say the farewell. The places run `claude` only, so this agent's program runs as this
            # runner, as before the places. A stop never opens a session: it only tells the work to end.
            self._not_ready()
            running = self.running[id] = Running(*again, self.tell, None)
        running.bid_farewell(bool(job.get('owner')))
        return True

    def _not_ready(self) -> None:
        """A session user named in the settings is not ready yet: no session starts while it is named."""
        if self.config.session_user:
            raise Refused(NOT_READY)

    def _look(self, job: Row) -> None:
        """This runner was away, and the work of this session went on elsewhere: it is followed again."""
        id = job['session']
        self._not_ready()
        if (running := self.running.get(id)) and running.alive:
            return
        if not self._kept(id):
            raise Refused('This machine no longer has the notes of that session.', why='machine')
        if again := self._still_away(id):
            self.running[id] = Running(*again, self.tell, self.seats)
        else:
            self.tell(id, {'state': 'idle', 'away': False})

    def _kept(self, session: str) -> Row:
        """How a session began here: its coding agent, its folder, and what it was asked first."""
        begun = self.config.root / 'sessions' / session / 'begun'
        text = begun.read_text() if begun.exists() else ''
        return json.loads(text) if text else {}

    def _still_away(self, session: str) -> tuple[CodingAgent, Order] | None:
        """What follows its work, without the hub: also when this machine may start no such session now."""
        kept = self._kept(session)
        if not kept:
            return None
        order = Order(
            session=session, name='', role='', role_text='', folder=Path(kept['folder']),
            notes=self.config.root / 'sessions' / session, hub='', key='', headers={},
            environment=self.config.session_environment(), resume=True,
        )  # fmt: skip
        agent = self._known[kept['agent']]
        return (agent, order) if agent.away(order) else None

    def _see(self, job: Row) -> None:
        """Looks at a repository's server now, not at the next round, and tells what is there."""
        its = next((one for one in self._projects if one['id'] == job['project']), None)
        if its is None:
            raise Refused(f'This machine does not work on {job["project"]}.')
        self.spaces.refresh(its['id'], its['repo'])
        self.report()

    def _refused_here(self, name: str, agent: CodingAgent | None) -> None:
        """Why this runner does not start the agent `name` here, as its settings and places are: a refusal."""
        if agent is None and self.seats is not None and (known := self._known.get(name)) and known.far:
            raise Refused(CLOUD_REFUSED, why='setting')
        if agent is None:
            raise Refused(f'{name} is not on this machine.', why='setting')
        if isinstance(self.seats, slots.Units) and self.seats.count == 0:
            raise Refused(NO_PLACES, why='setting')

    def _open(self, job: Row, first: str = '') -> Running:
        self._not_ready()
        kept = self._kept(job['session'])
        # It goes on with the agent it began with: that one has its conversation.
        name = kept.get('agent') or job['agent']
        agent = self.agents.get(name)
        self._refused_here(name, agent)
        if (
            agent.far
        ):  # its work may go on outside this machine once it begins: said before anything is prepared
            self.tell(job['session'], {'away': True})
        if agent.far and name != job['agent'] and not self._still_away(job['session']):
            raise Refused(
                f'This session worked with {name}, and the project no longer does. Start a new one.',
                why='setting',
            )
        if not self.config.allows(job['repo']):
            raise Refused(
                f'This machine may not work on {repo_key(job["repo"])}. Its runner.toml says what it may.',
                why='setting',
            )
        scheduled = job.get('scheduled', False)
        if scheduled and agent.far:
            raise Refused(
                f'{name} works outside this machine, where nothing keeps a session on a schedule from'
                ' pushing. Give its role another coding agent.',
                why='setting',
            )
        space = job['project']
        folder = self._folder(job, scheduled)
        # Every start and wake-up: a session never runs the settings a branch wrote, unless main has them too.
        self._same_settings(space, job['base'], folder)
        commit = ''
        if job.get(
            'reads_only', False
        ):  # a challenger: the files of the newest main, served before it begins
            commit = reading.tip(git_dir_of(folder))
            reading.probe(git_dir_of(folder), commit, self.config.session_environment())
        notes = self.config.root / 'sessions' / job['session']
        shared.make_notes(notes, self.group if self.seats is not None else None)
        begun = notes / 'begun'
        key = self._key(job['session'])
        order = Order(
            session=job['session'], name=job.get('called') or job['name'], role=job['role'],
            role_text=job['role_text'], folder=folder, notes=notes, hub=self.config.address, key=key['key'],
            headers=self.config.headers, environment=self.config.session_environment(), model=job['model'],
            permission_mode=job['permission_mode'], resume=begun.exists(),
            first=first or kept.get('first', ''), lead=job.get('lead', job['role'] == 'orchestrator'),
            reads_only=job.get('reads_only', False), commit=commit,
            scheduled=scheduled, most_cost=job.get('most_cost', 0),
            main=self.spaces.clone(space), main_ref=f'origin/{job["base"]}',
            shared=self.seats is not None,
        )  # fmt: skip
        if (agent.far or order.lead) and (old := self.running.pop(job['session'], None)):
            old.stop()  # two programs never follow the same work, nor are the same orchestrator
        self.tell(job['session'], {'state': 'starting', 'folder': str(folder)})
        running = Running(agent, order, self.tell, self.seats)
        fresh = begun.with_suffix('.new')
        shared.write_note(
            fresh, json.dumps({'agent': agent.id, 'folder': str(folder), 'first': order.first}), order.shared
        )
        fresh.replace(begun)
        self.running[job['session']] = running
        if scheduled:
            self._thrown[job['session']] = running
        return running

    def _folder(self, job: Row, scheduled: bool) -> Path:
        space = job['project']
        if scheduled:
            return self.spaces.for_once(space, job['repo'], job['base'], job['session'])
        if job['branch']:
            return self.spaces.for_branch(space, job['repo'], job['base'], job['branch'])
        return self.spaces.for_reading(space, job['repo'], job['base'])

    def _same_settings(self, space: str, base: str, folder: Path) -> None:
        """A refusal of the folder's settings is a wrong setting: not tried again by itself."""
        try:
            self.spaces.same_settings(space, base, folder)
        except Refused as no:
            raise Refused(no.said, no.status, why='setting') from None

    # Reports

    def watch(self) -> None:
        failing = False  # said once when it begins, and once when it is over, not at every round
        while not self.over.is_set():
            try:
                self.report()
                self._let_sleep()
                self._throw_away()
                if failing:
                    say('the factory answers again.')
                    failing = False
            except Exception as problem:  # git that hangs, a full disk: the next round may go well
                if not failing:
                    say(f'could not report: {plain(problem)}')
                    # its traceback too, once: a fault that keeps coming is not written again
                    self._fault(problem)
                failing = True
            self.over.wait(REPORT)

    def about(self) -> Row:
        return {
            'name': self.config.name or machine.name(),
            'kind': self.config.kind or machine.kind(),
            'system': machine.system(),
            'run_as': 'session_user' if self.config.session_user else 'owner',
            'runner': __version__,
            'room': self._room(),
            'horae': self.config.horae,
            'agents': sorted(self.agents),
            'repos': list(self.config.repos),  # so that the hub gives it nothing it would refuse
            'setup': self._setup,
            **self._state,
        }

    def _room(self) -> int:
        """How many sessions at once this machine has: the room of runner.toml, or fewer if fewer places."""
        if isinstance(self.seats, slots.Units):
            return min(self.config.room, self.seats.count)
        return self.config.room

    def report(self) -> None:
        self._tell_standing()
        with self._reports:
            told, looked = {**self.about(), 'branches': self._branches()}, time.time()
            if (others := self._others()) is not None:
                told |= {'sessions': others, 'looked': looked}
            told = self._post_report(told)
            self._projects = [p for p in told['repos'] if self.config.allows(p['repo'])]
        if time.monotonic() - self._state_at > LOOK_AT_PLAN or not self._state_at:
            self._state_at = time.monotonic()
            threading.Thread(target=self._look_at_plan, daemon=True).start()

    def _post_report(self, told: Row) -> Row:
        """The report as the factory takes it. Too large for it, the files each branch changes are left out,
        and that is said once, so that the machine still reports. The full one is tried again now and then."""
        lean = self._lean_since is not None and time.monotonic() - self._lean_since < FULL_AGAIN
        if not lean:
            try:
                told = self.post('report', told, shaped=is_report)
                self._lean_since = None
                return told
            except httpx.HTTPStatusError as problem:
                if problem.response.status_code != 413:
                    raise
                if self._lean_since is None:
                    size = len(json.dumps(told))
                    say(
                        f'the report of this machine is too large for the factory ({size / 2**20:.1f} MiB): '
                        'the files each branch changes are left out of it, so that the machine still reports.'
                    )
                self._lean_since = time.monotonic()
        branches = {id: [{**one, 'files': []} for one in rows] for id, rows in told['branches'].items()}
        try:
            return self.post('report', {**told, 'branches': branches}, shaped=is_report)
        except httpx.HTTPStatusError as problem:
            if problem.response.status_code != 413:
                raise
            raise Refused(
                'The report of this machine is too large for the factory, even without its files.'
            ) from None

    def _look_at_plan(self) -> None:
        state: Row = {}
        given = self.config.session_environment()  # the probes of Claude Code are asked as a session is given
        for agent in self.agents.values():
            state |= agent.state(given, self._asking(given))
        self._state = state

    def _others(self) -> list[Row] | None:
        out = []
        given = self.config.session_environment()
        for agent in self.agents.values():
            listed = agent.others(given, self._asking(given, patient=False))
            if listed is None:
                return None
            for one in listed:
                folder = Path(one['folder']) if one['folder'] else None
                if one['id'] not in self.running and folder and folder.is_dir():
                    # Only a folder the runner keeps is asked, through its own git folder; no other is.
                    address, one['branch'] = self.spaces.repo_and_branch(folder)
                    one['repo'] = repo_key(address)
                    out.append(one)
        return out

    def _branches(self) -> Row:
        out = {}
        for project in self._projects:
            try:
                if time.monotonic() - self._fetched.get(project['id'], -FETCH) >= FETCH:
                    self._fetched[project['id']] = time.monotonic()
                    self._setup[project['id']] = {'fetch': 'not tried yet', 'push': ''}
                    self.spaces.refresh(project['id'], project['repo'])
                    self._setup[project['id']] = {
                        'fetch': '',
                        'push': self.spaces.cannot_push(
                            project['id'], project['repo'], self.config.session_environment()
                        ),
                    }
                    for gone in self.spaces.tidy(project['id'], project['branch'], project['closed']):
                        say(f'{project["id"]}: removed the folder of the finished branch {gone}')
                out[project['id']] = self.spaces.branches(project['id'], project['branch'])
            except Refused as no:
                say(f'{project["id"]}: {no.said}')
                if self._setup.get(project['id'], {}).get('fetch'):
                    self._setup[project['id']] = {'fetch': no.said, 'push': ''}
        self._setup = {
            id: found for id, found in self._setup.items() if id in {p['id'] for p in self._projects}
        }
        return out

    def _let_sleep(self) -> None:
        for id, running in list(self.running.items()):
            if running.trouble is not None and running.trouble != self._state.get('trouble', ''):
                self._state['trouble'] = running.trouble
            if running.gone and self.running.get(id) is running:
                self.running.pop(id, None)
        for running in self._to_put_away():
            running.close()

    def _to_put_away(self) -> list[Running]:
        """All that were quiet for long."""
        return [
            one
            for one in list(self.running.values())
            if one.alive and not one.away and (since := one.quiet_since) and time.monotonic() - since > ASLEEP
        ]

    def _throw_away(self) -> None:
        """The folders of sessions on a schedule whose program ended. One that goes on gets a fresh one."""
        for id in list(self._thrown):
            with self._turns.setdefault(id, threading.Lock()):  # not while it is opened again
                if self._thrown[id].gone:
                    self.spaces.throw_away(self._thrown.pop(id).order.folder)

    def _sweep(self) -> None:
        """A runner that was killed may have left programs at work. They end before the hub hears that this
        one is there: it hands out anew what they were doing."""
        for notes in (self.config.root / 'sessions').glob('*'):
            end_left_behind(notes)
        self.spaces.throw_all_away()

    def run(self) -> None:
        """Until `over`. The agents stop with it; the hub lets them go on when the runner is back. The root is
        this runner's from before anything in it is touched, until this returns. With a session user, what
        this runner makes is made under the shared umask (see shared.py)."""
        # a runner that is alive keeps the root: another one refuses, or waits for this one to end
        lock = hold(self.config.root, stop=self.over)
        try:
            with shared.umask(self.seats is not None):
                self._run()
        finally:
            lock.close()

    def _said_of_places(self) -> list[str]:
        """What this runner says at its start about its places and settings: one sentence for each."""
        said = []
        if isinstance(self.seats, slots.Units):
            if self.seats.count == 0:
                said.append(NO_PLACES)
            elif few := few_places(self.config.room, self.seats.count):
                said.append(few)
        if self.seats is not None and any(self._known[n].far for n in self.config.agents if n in self._known):
            said.append(CLOUD_REFUSED)
        return said

    def _run(self) -> None:
        self._sweep()
        if self.config.session_user:
            say(NOT_READY)
        for line in self._said_of_places():
            say(line)
        pause, failing = 1.0, False  # said once when it begins, and once when it is over
        while not self.over.is_set():
            try:
                self.post('hello', self.about(), shaped=is_row)
                break
            except (httpx.HTTPError, Unheard) as problem:
                if not failing:
                    say(plain(problem))
                failing = True
                self.over.wait(pause)
                pause = min(pause * 2, 60)
        say(f'{self.about()["name"]} is at work for {self.config.address}')
        for loop in (self.watch, self.work):
            threading.Thread(target=loop, daemon=True).start()
        self.over.wait()
        stopping = list(self.running.values())
        for running in stopping:  # first all of them, so that none is taken to have failed
            running.closing()
        stops = [threading.Thread(target=running.stop) for running in stopping]
        for thread in stops:
            thread.start()
        for thread in stops:
            thread.join()
