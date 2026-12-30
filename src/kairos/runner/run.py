"""The runner's two loops: one takes jobs from the hub, one tells the hub what is on this machine."""

import contextlib
import json
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from kairos import PROTOCOL, __version__, needs
from kairos.errors import Refused
from kairos.projects import repo_key
from kairos.runner import command, installing, machine, programs, reading
from kairos.runner.agents import CodingAgent, Order, agents
from kairos.runner.config import KEY, Config, holds_key
from kairos.runner.hold import hold
from kairos.runner.session import CRASH, Running, end_left_behind
from kairos.runner.workspace import ONCE, Workspaces, git_dir_of
from kairos.store import Row

OVER = ('ended', 'failed')  # what the hub answers for a session that is over
NOTHING_NEW: Row = {'lines': []}  # news with nothing in it: only to hear the state the session is in
REPORT = 15.0
REPORT_PAUSE = 1.0  # a command's outcome the hub did not hear is sent again after this, doubling to a minute
# The kinds of work that start a program or words to one: none starts while an install holds the machine.
STARTS = ('start', 'say', 'command')  # a command runs a program of the project: an install holds it too
# The pauses between the tries of one news for a session: about four minutes in all.
TELLS = (1, 2, 5, 10, 30, 60, 60, 60)
LISTED = 0.5  # how often a look that waits for the first list of projects sees whether the runner is over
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


class Leave(Exception):
    """This runner is over before a program of the job would start: the job is not started here, and it stays
    for the next runner, which the hub offers it to."""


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


def _hub_words(answer: httpx.Response) -> bool:
    """Whether the answer is the hub's own JSON. A page of a proxy or of a sign-in is not."""
    try:
        return isinstance(answer.json(), dict)
    except ValueError:
        return False


def is_key(body: Any) -> bool:
    return isinstance(body, dict) and isinstance(body.get('key'), str)


def has_state(body: Any) -> bool:
    return isinstance(body, dict) and 'state' in body  # the state may be none: the hub says what it has


def is_report(body: Any) -> bool:
    return isinstance(body, dict) and isinstance(body.get('repos'), list)


def _words_of(told: Row) -> list[str]:
    """The needs the factory names in its answer. A factory from before needs names none."""
    words = told.get('words')
    return [word for word in words if needs.plain(word)] if type(words) is list else []


def without_files(branches: Row) -> Row:
    """The branches of a report too large for the factory, each without the files it changes. Left out, not
    sent as none: the factory counts a branch without files as not reported, so its landing waits."""
    return {
        id: [{k: v for k, v in one.items() if k != 'files'} for one in rows] for id, rows in branches.items()
    }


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


class Runner:
    def __init__(self, config: Config, known: dict[str, CodingAgent] | None = None) -> None:
        self.config = config
        known = agents() if known is None else known
        self._known = known
        self.agents = {k: a for k, a in known.items() if k in config.agents and a.there()}
        self.spaces = Workspaces(config.root, config.rewrite, config.copy)
        self.running: dict[str, Running] = {}
        # What each session started, so that it ends with the session (programs.py).
        self.follow = programs.Follow(config.root, self._log_line)
        # Under it no program starts once `over` is set, and none is missed when it is: see `_program`.
        self._ending = threading.Lock()
        self._kinds = {
            'start': self._start,
            'say': self._say,
            'stop': self._stop,
            'look': self._look,
            'see': self._see,
            'command': self._command,
        }
        self._results: dict[str, Row] = {}  # a command's outcome, from its run to its report
        self._looked: dict[str, Row | None] = {}  # what the server had once a command ended (KAI-382)
        self._resending: set[str] = set()  # the commands whose outcome is sent again until the hub hears it
        self.over = threading.Event()
        self.wait: float | None = None  # how long it waits for a root another runner holds: None is hold.WAIT
        self._reports = threading.Lock()  # one at a time, so an older look never comes after a newer one
        self._turns: dict[str, threading.Lock] = {}
        self._thrown: dict[str, Running] = {}  # whose folder goes when their program ended
        self._state: Row = {}
        self._state_at = 0.0
        self._fetched: dict[str, float] = {}
        self._said_kept: set[str] = set()  # the folders of finished branches that stay, once said
        self._said_left_out: set[str] = set()  # the worktrees that are not in the report, once said
        self._to_tidy: set[str] = set()  # the projects fetched since their finished branches were removed
        self._setup: dict[str, Row] = {}  # per repository: can this machine fetch it, and push to it
        self._projects: list[Row] = []
        self._listed = threading.Event()  # set once the factory gave the list of projects
        self._words: list[str] = []  # the needs the factory names, as its last answer gave them
        self._lean_since: float | None = None  # when the factory last refused the full report, if it did
        # What the factory counts at work here, from its last answer to a report; None when it gave none
        self._hub_busy: list[str] | None = None
        self._jobs: dict[str, Row | None] = {}  # what came of each; None while it is being done
        self._failed: dict[str, str] = {}  # the session of each that failed, until the hub heard of it
        self._keys: set[str] = {config.key}  # every key this runner was given: none may reach its log
        self._held = threading.Lock()  # one thread at a time reads or adds to the keys
        self._standing: dict[str, Row] = {}  # news of a session that the hub did not get yet
        self._standing_lock = threading.Lock()
        # The hub refused this machine's key: `run` raises that sentence once the runner has ended.
        self._refused: Refused | None = None
        self.hub = httpx.Client(
            base_url=config.address,
            headers={**config.headers, 'Authorization': f'Bearer {config.key}'},
            timeout=40,
        )

    # Calls to the hub

    def post(self, path: str, told: Row, shaped: Callable[[Any], bool] = anything) -> Any:
        """The one place where an answer of the hub is read. Whatever is not what it should be, a page of a
        proxy, a redirect, JSON of another shape, is `Unheard`, which every loop tries again at its own pace.
        A 401 or 403 that is the hub's own JSON refuses this machine's key: the runner ends (`_key_ended`).
        A 401 or 403 that is a page is a sign-in or a proxy in front of the hub: it is tried again."""
        answer = self.hub.post(f'/api/runner/{path}', json=told)
        # A refused machine key is one sentence. The hub's own words are not shown for it: the key may be in
        # them. A session's key is refused for reasons of its own, which the hub says in plain words.
        refused_key = answer.status_code == 401 or (
            answer.status_code == 403 and not SESSION_KEY.fullmatch(path)
        )
        if refused_key and _hub_words(answer):
            raise self._key_ended(Refused(UNKNOWN, 403))
        if refused_key:
            raise Unheard(SIGN_IN.format(code=answer.status_code))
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
                return self._told(session, news)
            except (httpx.TransportError, httpx.HTTPStatusError, Refused) as problem:
                if not self._tried_again(problem):
                    return ''
                if self.over.wait(pause):
                    break
        self._keep_standing(session, news)
        return ''

    def _told(self, session: str, news: Row) -> str:
        """Tells the hub once, and hears the session's state. Once it is over, what it left running ends."""
        state = self.post(f'sessions/{session}', news, shaped=has_state)['state']
        if state in OVER:
            self.follow.over(session, self.config.root / 'sessions' / session)
        return state

    def _ask_followed(self) -> None:
        """A session may have ended with no runner here to hear it: the hub is asked, once, of each one that
        an earlier runner followed and left no word of."""
        for session in self.follow.open():
            with self._turns.setdefault(session, threading.Lock()):  # not while a job opens it
                self.tell(session, NOTHING_NEW)

    def _log_line(self, session: str, text: str) -> None:
        """A sentence in the log of a session, and in the runner's own. In a thread: the hub may be away."""
        say(f'session {session}: {text}')
        news = {'lines': [{'kind': 'trouble', 'text': text}]}
        threading.Thread(target=self.tell, args=(session, news), daemon=True).start()

    def _take_standing(self, session: str) -> Row:
        with self._standing_lock:
            return self._standing.pop(session, {})

    def _keep_standing(self, session: str, news: Row) -> None:
        """The news that is not with the hub yet. Newer news of the session goes after it."""
        with self._standing_lock:
            self._standing[session] = _merged(news, self._standing.get(session, {}))

    def _tried_again(self, problem: BaseException) -> bool:
        """Whether news that did not reach the hub is kept to be sent again. Not when the hub said no to it in
        its own words: no try changes that, so it is said once. Not when the hub refuses this machine's key:
        the runner is ending then (see `post`)."""
        if isinstance(problem, Unheard):
            return True
        if isinstance(problem, Refused):
            return False
        if (
            isinstance(problem, httpx.HTTPStatusError)
            and problem.response.status_code < 500
            and _hub_words(problem.response)
        ):
            say(plain(problem))
            return False
        return True

    def _key_ended(self, no: Refused) -> Refused:
        """The hub does not know this machine's key any more, or refuses it: nothing this runner does reaches
        the factory now, so it ends. Its programs end, and `run` raises the sentence once they have."""
        if self._refused is None:
            self._refused = no
        self.over.set()
        return no

    def _tell_standing(self) -> None:
        """Tells the hub again what it did not get, once a round, and keeps what still does not arrive. Each
        session's news goes on its own: a refusal or a failure of one does not cost the news of the others."""
        with self._standing_lock:
            sessions = list(self._standing)
        for session in sessions:
            news = self._take_standing(session)
            if not news:
                continue
            try:
                self._told(session, news)
            except (httpx.TransportError, httpx.HTTPStatusError, Refused) as problem:
                if self._tried_again(problem):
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
                self._take()
                pause = 1.0
                if failing:
                    say('the factory answers again.')
                    failing = False
            except Exception as problem:  # also a fault here, such as too many open files: it may pass
                if not failing:
                    known = isinstance(problem, (httpx.HTTPError, Refused))
                    say(plain(problem) if known else f'could not take work: {plain(problem)}')
                    self._fault(problem)
                failing = True
                self.over.wait(pause)
                pause = min(pause * 2, 60)

    def _take(self) -> None:
        """Asks for work once, and begins each job in a thread of its own."""
        for job in self.post('take', {'commands': self._commands_held()}, shaped=is_jobs):
            if job['id'] in self._jobs:
                self._finished(job['id'])
                continue
            self._jobs[job['id']] = None
            try:
                threading.Thread(target=self.do, args=(job,), daemon=True).start()
            except BaseException:
                del self._jobs[job['id']]  # not begun: the factory offers it again, and it is done then
                raise

    def do(self, job: Row) -> None:
        """One job. Jobs for the same session wait for each other."""
        error, away, reason = '', False, ''
        with self._turns.setdefault(job.get('session', job['id']), threading.Lock()):
            try:
                if job['kind'] in STARTS and installing.request() is not None:
                    raise Leave()  # an install holds this machine: the factory offers the job on, after it
                away = bool(self._kinds[job['kind']](job))
            except Leave:  # nothing was said to the session, and the hub offers the job on
                # Not taken here any more, before the hub hears it: it may offer the job again at once, and
                # that is a new take, never one to answer with the stamp of this one.
                self._jobs.pop(job['id'], None)
                if 'taken' in job:  # the stamp of this take: the hub may not know yet that it is left
                    self._send_outcome(job['id'], {'left': job['taken']})
                return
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
            came = {'error': error, 'away': away, 'reason': reason}
            if (result := self._results.pop(job['id'], None)) is not None:
                came['result'] = result  # a command: its outcome is the job's, not the error of the runner
            if (looked := self._looked.pop(job['id'], None)) is not None:
                came['server'] = looked  # what the server had once it ended: the hub judges a landing on it
            self._jobs[job['id']] = came
            self._failed[job['id']] = job.get('session', '') if error else ''
            self._finished(job['id'])  # before the next job, such as a stop: else the hub hears that first

    def _reason_of(self, job: Row, text: str) -> str:
        """Why a job failed, as the agent of its session names it from the words of the failure, so that a
        sign-in is named whichever report comes first. '' when the agent does not know."""
        agent = self._known.get(job.get('agent') or '')
        return agent.reason_of(text) if agent else ''

    def _finished(self, id: str) -> None:
        """Tells what came of a job. When this gets lost the hub offers the job again, and hears it then. A
        command is never offered again, so its outcome is sent again from here until the hub hears it."""
        if not self._tell(id) and self._jobs[id].get('result') is not None:
            self._report_again(id)

    def _tell(self, id: str) -> bool:
        """Sends what came of a job once. True when the hub heard it, or there is nothing to tell."""
        came = self._jobs[id]
        if came is None:
            return True
        if not self._send_outcome(id, came):
            return False
        if session := self._failed.pop(id, ''):  # the hub may have made it `failed` for this error
            self.tell(session, NOTHING_NEW)
        return True

    def _send_outcome(self, id: str, came: Row) -> bool:
        try:
            self.post(f'jobs/{id}', came)
            if came.get('result') is not None:  # handed in: a later runner does not hand it in again
                command.reported(command.folder_of(self.config.root, id))
        except Exception as problem:  # a fault here too: the thread that sends it again must not end by one
            say(f'could not report a job: {plain(problem)}')
            self._fault(problem)
            return False
        return True

    def _report_again(self, id: str) -> None:
        """A command's outcome the hub did not hear, sent again from a thread of its own, with a pause that
        doubles up to a minute, until the hub hears it or this runner is over. A restart hands it in too."""
        if id in self._resending:
            return
        self._resending.add(id)
        threading.Thread(target=self._resend, args=(id,), daemon=True).start()

    def _resend(self, id: str) -> None:
        pause = REPORT_PAUSE
        try:
            while not self.over.wait(pause):
                if self._tell(id):
                    return
                pause = min(pause * 2, 60)
        finally:
            self._resending.discard(id)

    def _command(self, job: Row) -> None:
        """A command of a project, run here with no session, in a fresh checkout of its branch. The job says
        the command's outcome (runner/command.py)."""
        folder, checkout, its = command.folder_of(self.config.root, job['id']), None, None
        self._wait_for_list()  # before begin: a runner that ends while it waits leaves no folder of it
        command.begin(folder)  # first: a runner stopped from here on leaves it (command.resume)
        try:
            its = next((one for one in self._projects if one['id'] == job['project']), None)
            if its is None:
                raise Refused(f'This machine does not work on {job["project"]}.')
            ref = job.get('ref') or job['base']  # a phase's command may name the branch it runs in (KAI-321)
            checkout = self.spaces.for_once(  # pushes only to the branch its step moves, if any (KAI-358)
                its['id'], its['repo'], ref, command.PREFIX + job['id'], job.get('to') or ''
            )
            if job.get('commit'):  # a step after another runs on the exact commit that one passed (KAI-316)
                self.spaces.check_out(checkout, job['commit'])
            spec = {**job, 'job': job['id'], 'commit': self.spaces.commit_of(checkout)}
            proc = command.start(folder, checkout, spec, self.config.session_environment())
            result = command.wait(folder, proc)
        except Exception as problem:  # it never started: could not run, and why
            result = {
                'outcome': 'could not run',
                'sentence': plain(problem)[:500],
                'output': '',
                'commit': '',
            }
        if checkout is not None:
            self.spaces.throw_away(checkout)
        command.keep(folder, result)  # so that the next runner hands it in, if this one's report is lost
        self._results[job['id']] = result
        if result['outcome'] == 'success' and job.get('to') and its is not None:
            # A line of the schedule names no ticket branch: its own commit must be there (KAI-384).
            started = (job.get('head') or '') if job.get('branches') else result['commit']
            self._looked[job['id']] = self._look_at_server(its, job, started)

    def _look_at_server(self, its: Row, job: Row, started: str) -> Row | None:
        """What a command that moved a branch did, as the server has it now that the command is over: the hub
        judges it on this, not on a fetch from before the push (KAI-382). None when the server cannot be read
        now: the hub then asks the machines to look (`_see`)."""
        try:
            self.spaces.refresh(its['id'], its['repo'])
            self._fetched[its['id']] = time.monotonic()
            return self.spaces.on_server(its['id'], job.get('branches') or '', job['to'], started)
        except Exception as problem:  # such as a server that is away
            say(f'{its["id"]}: could not look at the server after a command: {plain(problem)}')
            return None

    def _commands_held(self) -> list[str]:
        """The commands this runner holds: a folder of one that is not yet handed in. The hub does not offer
        them again; any other command it took and got no answer for is offered again."""
        return [folder.name for folder in command.unreported(self.config.root)]

    def _hand_in_unreported(self) -> None:
        """Commands an earlier runner of this machine started and did not hand in: they are waited for, and
        their outcome is handed in now. None is started again."""
        for folder in command.unreported(self.config.root):
            threading.Thread(target=self._hand_in, args=(folder,), daemon=True).start()

    def _hand_in(self, folder: Path) -> None:
        pause = REPORT_PAUSE
        while True:
            try:
                result = command.resume(folder)
                break
            except Exception as problem:  # such as a full disk: until it is handed in, the factory waits
                self._fault(problem)
                if self.over.wait(pause):
                    return  # the next runner finds it
                pause = min(pause * 2, 60)
        self.spaces.throw_away_command(folder.name)  # the command is over, as in `_command`
        if result is None:
            return
        self._jobs[folder.name] = {'error': '', 'away': False, 'reason': '', 'result': result}
        self._finished(folder.name)

    def _start(self, job: Row) -> None:
        running = self._open(job, first=job['prompt'])
        try:
            self._give(running, job['prompt'], job['id'])
        except Refused as no:
            # The hub may have heard `working` just before the words did not reach the program. It then takes
            # the job's error for a late one, and the session would stay at work for ever: so it is said here.
            if not self.over.is_set() and not self._still_away(running.id):
                news = {'state': 'failed', 'waiting': no.said, 'away': False, 'reason': no.why}
                self.tell(running.id, news)
            raise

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
            why = running.why()
            raise Refused(why or 'The program was gone before it heard anything.', why=running.reason(why))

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
            # Only to say the farewell. A stop never opens a session: it only tells the work to end.
            running = self._follow(id, again)
        running.bid_farewell(bool(job.get('owner')))
        return True

    def _look(self, job: Row) -> None:
        """This runner was away, and the work of this session went on elsewhere: it is followed again."""
        id = job['session']
        if (running := self.running.get(id)) and running.alive:
            return
        if not self._kept(id):
            raise Refused('This machine no longer has the notes of that session.', why='machine')
        if again := self._still_away(id):
            self._follow(id, again)
        else:
            self.tell(id, {'state': 'idle', 'away': False})

    def _follow(self, id: str, again: tuple[CodingAgent, Order]) -> Running:
        """A program for work that goes on outside this machine. The copy of a session on a schedule goes when
        this program ended, as when it began here."""
        running = self._program(id, lambda: Running(*again, self.tell, self._fault))
        if again[1].folder.parent.name == ONCE:
            self._thrown[id] = running
        return running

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

    def _wait_for_list(self) -> None:
        """Work is taken from the first moment, so a job may come before the first list of projects: this
        waits for that list. A runner that ends meanwhile leaves the job (`Leave`) for the next runner."""
        while not self._listed.wait(LISTED):
            if self.over.is_set():
                raise Leave()

    def _see(self, job: Row) -> None:
        """Looks at a repository's server now, not at the next round, and tells what is there. Work is
        taken from the first moment, so this may come before the first list of projects: it waits for that."""
        self._wait_for_list()
        its = next((one for one in self._projects if one['id'] == job['project']), None)
        if its is None:
            raise Refused(f'This machine does not work on {job["project"]}.')
        self.spaces.refresh(its['id'], its['repo'])
        if job.get('to'):  # about a push from before this fetch began (KAI-382)
            looked = self.spaces.on_server(its['id'], job['branches'], job['to'], job.get('head') or '')
            self._looked[job['id']] = looked
        self.report()

    def _open(self, job: Row, first: str = '') -> Running:
        kept = self._kept(job['session'])
        # It goes on with the agent it began with: that one has its conversation.
        name = kept.get('agent') or job['agent']
        agent = self.agents.get(name)
        if agent is None:
            raise Refused(f'{name} is not on this machine.', why='setting')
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
        space = job['project']
        folder = self._folder(job, scheduled)
        # Every start and wake-up: a session never runs the settings a branch wrote, unless main has them too.
        self._same_settings(space, job['base'], folder, agent)
        commit = ''
        if job.get(
            'reads_only', False
        ):  # a challenger: the files of the newest main, served before it begins
            commit = reading.tip(git_dir_of(folder))
            reading.probe(git_dir_of(folder), commit, self.config.session_environment())
        notes = self.config.root / 'sessions' / job['session']
        notes.mkdir(parents=True, exist_ok=True, mode=0o700)
        begun = notes / 'begun'
        key = self._key(job['session'])
        order = Order(
            session=job['session'], name=job.get('called') or job['name'], role=job['role'],
            role_text=job['role_text'], folder=folder, notes=notes, hub=self.config.address, key=key['key'],
            headers=self.config.headers, environment=self.config.session_environment(), model=job['model'],
            effort=job.get('effort', ''),  # a hub from before does not say it
            permission_mode=job['permission_mode'], resume=begun.exists(),
            first=first or kept.get('first', ''), lead=job.get('lead', job['role'] == 'orchestrator'),
            reads_only=job.get('reads_only', False), commit=commit,
            scheduled=scheduled, most_cost=job.get('most_cost', 0),
            main=self.spaces.clone(space), main_ref=f'origin/{job["base"]}',
        )  # fmt: skip
        # The program of this session that is still closing ends first: two never run for one session, and the
        # orchestrator is never two. Only then the new one, and what it is told of itself is written.
        self._ended_before(job['session'])
        self.tell(job['session'], {'state': 'starting', 'folder': str(folder)})
        running = self._program(job['session'], lambda: Running(agent, order, self.tell, self._fault))
        fresh = begun.with_suffix('.new')
        fresh.write_text(json.dumps({'agent': agent.id, 'folder': str(folder), 'first': order.first}))
        fresh.replace(begun)
        if scheduled:
            self._thrown[job['session']] = running
        return running

    def _ended_before(self, id: str) -> None:
        """Ends the program that is still closing for this session, if any. Its marker goes with it."""
        if (old := self.running.get(id)) is not None:
            old.stop()
        with self._ending:
            if self.running.get(id) is old:
                self.running.pop(id, None)

    def _program(self, id: str, start: Callable[[], Running]) -> Running:
        """The one program of a session that starts now, and the one the runner keeps. Not once this runner is
        over: the job is then left for the next runner (`Leave`). Whatever ran for the session ends first."""
        self._ended_before(id)
        with self._ending:
            if self.over.is_set():
                raise Leave()
            self.follow.woken(id)
            running = self.running[id] = start()
        # A session in Claude's cloud goes on there: nothing of it is followed.
        if (agent := getattr(running, 'agent', None)) is not None and not getattr(agent, 'far', False):
            self.follow.begin(
                id, running.pid, lambda: running.gone, running.order.notes, running.order.folder
            )
        return running

    def _folder(self, job: Row, scheduled: bool) -> Path:
        space = job['project']
        if scheduled:
            return self.spaces.for_once(space, job['repo'], job['base'], job['session'])
        if job['branch']:
            # A new branch starts where new tickets start; what the session is told stays main's (KAI-320).
            start = job.get('start') or job['base']
            folder = self.spaces.for_branch(space, job['repo'], start, job['branch'])
            # An older hub does not say who builds.
            self.spaces.guard_main(folder, job['base'], job.get('builds', job['role'] == 'builder'))
            if left := self.spaces.bring(folder, job['repo']):
                self.tell(job['session'], {'lines': [{'kind': 'trouble', 'text': text} for text in left]})
            return folder
        return self.spaces.for_reading(space, job['repo'], job['base'])

    def _same_settings(self, space: str, base: str, folder: Path, agent: CodingAgent) -> None:
        """A refusal of the folder's settings is a wrong setting: not tried again by itself. Of a place
        outside this machine it is a start that failed there, as any other: tried again, and then on a device,
        which says the same (KAI-409)."""
        try:
            self.spaces.same_settings(space, base, folder)
        except Refused as no:
            if agent.far:
                raise Refused(f'It cannot go to {agent.place}. {no.said}', no.status, why=CRASH) from None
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
                self._hub_busy = None  # what the factory counted is not known now
            self._say_status()
            self.over.wait(REPORT)

    def _say_status(self) -> None:
        """While an install holds this machine: what is in a turn here, for the install to wait for. The
        factory's count when it answered, else the sessions this runner sees in a turn."""
        if installing.request() is None:
            return
        if self._hub_busy is not None:
            busy, answered = self._hub_busy, True
        else:
            busy, answered = (
                [r.id for r in list(self.running.values()) if r.alive and r.quiet_since is None],
                False,
            )
        with contextlib.suppress(OSError):
            installing.say_status(busy, answered)

    def about(self) -> Row:
        offered = self.agents
        return {
            'name': self.config.name or machine.name(),
            'kind': self.config.kind or machine.kind(),
            'system': machine.system(),
            'run_as': machine.run_as(),
            'runner': __version__,
            'protocol': PROTOCOL,  # what hub and runner say to each other: see CLAUDE.md
            'room': self.config.room,
            'horae': self.config.horae,
            'agents': sorted(offered),
            # Each coding agent: whether it works outside this machine, and what that place is called.
            'where': {k: {'far': a.far, 'place': a.place} for k, a in offered.items()},
            # Each one that works outside this machine: the needs that place has. A hub from before drops it.
            'far_has': {k: list(getattr(a, 'has', ())) for k, a in offered.items() if a.far},
            'offers': {k: a.offers for k, a in offered.items()},  # what the owner can choose for each
            'repos': list(self.config.repos),  # so that the hub gives it nothing it would refuse
            # Which of the needs the factory names this machine has: its system, or a program on the path of
            # its sessions. Only looked for, never run.
            'has': needs.has(self._words, self.config.session_environment()),
            'setup': self._setup,
            **self._state,
        }

    def report(self) -> None:
        self._tell_standing()
        with self._reports:
            told, looked = {**self.about(), 'branches': self._branches()}, time.time()
            if (others := self._others()) is not None:
                told |= {'sessions': others, 'looked': looked}
            if (hold := installing.request()) is not None:
                told['installing'] = hold  # the factory gives no new work here meanwhile, and says why
            seen, told = told['branches'], self._post_report(told)
            self._hub_busy = told.get('busy') if type(told.get('busy')) is list else None
            self._projects = [p for p in told['repos'] if self.config.allows(p['repo'])]
            self._listed.set()
            self._words = _words_of(told)
            if others is not None:  # else somebody may work in a folder, and it cannot be told
                self._tidy(seen, others)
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
        branches = without_files(told['branches'])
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
            state |= agent.state(given)
        self._state = state

    def _others(self) -> list[Row] | None:
        out = []
        given = self.config.session_environment()
        for agent in self.agents.values():
            listed = agent.others(given)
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
                    self._to_tidy.add(project['id'])
                out[project['id']] = self.spaces.branches(
                    project['id'], project['branch'], project.get('branches', [])
                )
                for folder, why in self.spaces.left_out.items():
                    if folder not in self._said_left_out:
                        self._said_left_out.add(folder)
                        say(f'{project["id"]}: {why}')
            except Refused as no:
                say(f'{project["id"]}: {no.said}')
                if self._setup.get(project['id'], {}).get('fetch'):
                    self._setup[project['id']] = {'fetch': no.said, 'push': ''}
        self._setup = {
            id: found for id, found in self._setup.items() if id in {p['id'] for p in self._projects}
        }
        return out

    def _tidy(self, seen: Row, others: list[Row]) -> None:
        """Removes what is finished, once after each fetch of a project. Only after the hub took the report,
        with what it says now: it keeps from that report that a branch was on main, and its last commit. The
        other way round a ticket could never close once its branch is gone. `seen`: the branches of that
        report. `others`: the sessions somebody opened by hand."""
        busy = {str(one.order.folder) for one in list(self.running.values()) if not one.gone}
        busy |= {one['folder'] for one in others}
        for its in self._projects:
            if its['id'] not in self._to_tidy:
                continue
            self._to_tidy.discard(its['id'])
            try:
                # A hub from before this names none. What this report did not tell is not removed.
                if its.get('finished') and its['id'] in seen:
                    for line in self.spaces.remove(its, seen[its['id']], busy):
                        say(f'{its["id"]}: {line}')
                for gone in self.spaces.tidy(its['id'], its['closed'], busy):
                    say(f'{its["id"]}: removed the folder of the finished branch {gone}')
            except (Refused, subprocess.TimeoutExpired) as no:
                why = no.said if isinstance(no, Refused) else 'git did not answer in time.'
                say(f'{its["id"]}: finished branches stay for now. {why}')
            self._say_kept(its['id'])

    def _say_kept(self, project: str) -> None:
        """Why the folder of a finished branch stays, once for each."""
        for folder, why in self.spaces.kept.items():
            if folder not in self._said_kept:
                self._said_kept.add(folder)
                say(f'{project}: {why}')

    def _let_sleep(self) -> None:
        for id, running in list(self.running.items()):
            if running.trouble is not None and running.trouble != self._state.get('trouble', ''):
                self._state['trouble'] = running.trouble
            if running.gone and self.running.get(id) is running:
                self.running.pop(id, None)
        for running in self._to_put_away():
            running.close()
        for running in list(self.running.values()):
            running.end_if_silent()  # it hangs after its input was closed: its runner ends it, once

    def _to_put_away(self) -> list[Running]:
        """All that were quiet for long."""
        return [
            one
            for one in list(self.running.values())
            if one.alive and not one.away and (since := one.quiet_since) and time.monotonic() - since > ASLEEP
        ]

    def _throw_away(self) -> None:
        """The folders of sessions on a schedule whose program ended. One that goes on gets a fresh one. While
        its work goes on outside this machine its folder stays: whatever follows that work runs in it."""
        for id in list(self._thrown):
            with self._turns.setdefault(id, threading.Lock()):  # not while it is opened again
                if self._thrown[id].gone and not self._still_away(id):
                    self.spaces.throw_away(self._thrown.pop(id).order.folder)

    def _sweep(self) -> None:
        """A runner that was killed may have left programs at work. They end before the hub hears that this
        one is there: it hands out anew what they were doing."""
        away = []
        for notes in (self.config.root / 'sessions').glob('*'):
            if notes.is_dir():  # Finder on a Mac leaves a file of its own in a folder that was opened
                end_left_behind(notes)
                away += [notes.name] if self._still_away(notes.name) else []
        self.follow.left_over()  # what the sessions over left running: once their agents are gone
        self.spaces.throw_all_away(self._commands_held(), away)

    def run(self) -> None:
        """Until `over`. The agents stop with it; the hub lets them go on when the runner is back. The root is
        this runner's from before anything in it is touched, until this returns."""
        # a runner that is alive keeps the root: another one refuses, or waits for this one to end
        lock = hold(self.config.root, self.wait, stop=self.over)
        try:
            self._run()
        finally:
            lock.close()
        if self._refused is not None:  # the hub refused this machine's key: its sentence is the exit
            raise self._refused

    def _let_go(self) -> None:
        """Tells the factory that this runner is over, so its open call for work gives up: a job handed to
        that call would be left. Silent when it fails: the work loops have said that the factory fails, and
        the factory then hands over what it hands over (KAI-307)."""
        with contextlib.suppress(httpx.HTTPError, Refused):
            self.post('over', {})

    def _run(self) -> None:
        self._sweep()
        self._hand_in_unreported()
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
        for loop in (self.watch, self.work, self._ask_followed):
            threading.Thread(target=loop, daemon=True).start()
        threading.Thread(target=self.follow.loop, args=(self.over,), daemon=True).start()
        self.over.wait()
        self._let_go()
        with self._ending:  # from here no program starts, so this is every one of them
            stopping = list(self.running.values())
        for running in stopping:  # first all of them, so that none is taken to have failed
            running.closing()
        stops = [threading.Thread(target=running.stop) for running in stopping]
        for thread in stops:
            thread.start()
        for thread in stops:
            thread.join()
