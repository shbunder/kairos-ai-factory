"""Looks at the checks on the main branch of each project that asks for it, and tells the hub what it saw.

Only reading. A key for that is this machine's own: it stays in a file here, and goes nowhere but to the
server it is for. What goes wrong is told as one word of `kairos.checks.WHYS`, never as the text of an error.
"""

import json
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from kairos.checks import MOST_RUNS
from kairos.errors import Refused
from kairos.projects import repo_key
from kairos.runner.config import config_path
from kairos.store import Row

EVERY, EVERY_WITH_KEY = 600.0, 300.0  # without a key GitHub answers sixty questions an hour
# Only what those who may write to the repository start, or its clock. GitHub files runs under the main branch
# that anybody can start too: for an issue, a comment, a star, or after somebody's pull request.
EVENTS = ('push', 'schedule', 'workflow_dispatch')
# Of one event: how many runs are on a page; how many pages are read at most, which is as far as GitHub goes;
# and how many at most to find the newest runs of a check that is rare.
PAGE, PAGES, RARE = 100, 10, 3
FIRST, FIRST_WITH_KEY = 10, 30  # of one event: how many are looked at in any case
LOOK = 240.0  # seconds for the runs of one repository; the next look goes on with the rest
TRIES, BREATH = 2, 1.0  # for one log or the jobs of a run, and the seconds between them
AGAIN = 120.0  # after a look that went wrong
PAUSE = 20.0
API = 'https://api.github.com'
REPO = re.compile(r'github\.com/([a-z0-9_.-]+/[a-z0-9_.-]+)')
LONGEST, PATIENCE = 3_000_000, 60.0  # of one answer: what is kept, its end, and how many seconds it may take
LOGS, TESTS = 5, 20  # of one run: how many logs are read; of one job: how many tests are named
FAILED = ('failure', 'timed_out', 'startup_failure')

# How the usual programs name a test that failed, on a line of their own.
NAMED = [
    re.compile(one)
    for one in (
        r'(?:FAILED|ERROR) (\S+::.+?)(?: - .*)?',  # pytest
        r'(?:FAIL|ERROR): (\w+ \([\w.]+\))',  # unittest
        r'\s*--- FAIL: (\S+) \(.*\)',  # go
        r'test (\S+) \.\.\. FAILED',  # cargo
        r'\s*● (\S.* › \S.*)',  # jest
        r'\s*(?:FAIL|×)\s+(\S+\.\w+ > \S.*)',  # vitest
        r'\s*✖ (\S.*) \([\d.]+ms\)',  # node
        r'\s*not ok \d+ - (\S.*)',  # TAP
    )
]


class Unreadable(Exception):
    """`why`: a word of `kairos.checks.WHYS`. `gone`: the server answers that this is not there."""

    def __init__(self, why: str, gone: bool = False) -> None:
        super().__init__(why)
        self.why, self.gone = why, gone


# The read keys of this machine


def _keys_path() -> Path:
    return config_path().with_name('read-keys.json')


def keys() -> dict[str, str]:
    """By repository. A file that cannot be read holds none."""
    try:
        told = json.loads(_keys_path().read_text())
    except (OSError, ValueError):
        return {}
    return told if isinstance(told, dict) and all(isinstance(one, str) for one in told.values()) else {}


def keep(repo: str, key: str) -> Path:
    """Readable for this user only, from the first moment. An empty key takes the old one away."""
    path, every = _keys_path(), keys()
    every.pop(repo, None)
    if key:
        every[repo] = key
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fresh = path.with_suffix('.new')
    fresh.unlink(missing_ok=True)
    fresh.touch(mode=0o600)
    fresh.write_text(json.dumps(every))
    fresh.replace(path)
    return path


def a_repo(text: str) -> str:
    """Says nothing of what it was given: that may be a key, in the wrong place."""
    repo = repo_key(text)
    if not REPO.fullmatch(repo):
        raise Refused('Give the repository like github.com/me/thing. The key is asked for after that.')
    return repo


def a_read_key(text: str) -> str:
    key = text.strip()
    if not re.fullmatch(r'[\x21-\x7e]{20,400}', key) or key.startswith('kairos_'):
        raise Refused('That is not a read key of GitHub. Copy it whole from the page that made it.')
    return key


def try_key(repo: str, key: str) -> None:
    try:
        with GitHub(repo, key) as place:
            place.ask(f'{place.base}/actions/runs', per_page=1)
    except Unreadable as no:
        raise Refused(
            'GitHub does not open the checks of that repository to this key. It needs the repository, and'
            ' under Permissions: Actions, read-only.'
            if no.why == 'bad_key'
            else 'GitHub cannot be asked now, so the key was not kept. Try again later.'
        ) from None


# Reading them


class GitHub:
    def __init__(self, repo: str, key: str = '') -> None:
        found = REPO.fullmatch(repo)
        if not found:
            raise Unreadable('place')
        self.base, self._key = f'/repos/{found[1]}', key
        self.whole = 0  # after a look that left out nothing: the id of the newest run it saw, chosen or not
        headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
        if key:
            headers['Authorization'] = f'Bearer {key}'
        # On the way to another server, such as the one that keeps the logs, httpx leaves the key out.
        self._web = httpx.Client(base_url=API, headers=headers, timeout=20, follow_redirects=True)

    def __enter__(self) -> 'GitHub':
        return self

    def __exit__(self, *_: object) -> None:
        self._web.close()

    def _read(self, path: str, **query: Any) -> bytes:
        """The end of the answer, when it is longer than is kept."""
        until, kept = time.monotonic() + PATIENCE, bytearray()
        try:
            with self._web.stream('GET', path, params=query) as answer:
                if not answer.is_success:
                    raise Unreadable(self._why(answer), answer.status_code in (404, 410))
                for part in answer.iter_bytes():
                    kept += part
                    del kept[:-LONGEST]
                    if time.monotonic() > until:
                        raise Unreadable('connection')
        except httpx.HTTPError:
            raise Unreadable('connection') from None
        return bytes(kept)

    def _why(self, answer: httpx.Response) -> str:
        status, left = answer.status_code, answer.headers.get('x-ratelimit-remaining')
        if status == 429 or (status == 403 and (left == '0' or 'retry-after' in answer.headers)):
            return 'limit'
        if status in (401, 403, 404):
            return 'bad_key' if self._key else 'no_key'
        return 'connection'

    def ask(self, path: str, **query: Any) -> Any:
        try:
            return json.loads(self._read(path, **query))
        except ValueError:
            raise Unreadable('connection') from None

    def _twice[T](self, read: Callable[..., T], path: str, **query: Any) -> T:
        """A server that did not answer as it should is asked once more, after a breath."""
        for _ in range(TRIES - 1):
            try:
                return read(path, **query)
            except Unreadable as no:
                if no.gone or no.why != 'connection':
                    raise
                time.sleep(BREATH)
        return read(path, **query)

    def look(
        self,
        branch: str,
        names: list[str],
        seen: set[str],
        unnamed: list[str] | None = None,
        upto: int = 0,
    ) -> tuple[str, list[Row]]:
        """The runs on this branch that are finished and were not seen yet, at most MOST_RUNS; and why that
        is not all of them. The oldest first, so that a look that is cut short leaves no hole: the next one
        goes on from there. At the very first look the newest first: how it stands now is what counts.
        `unnamed`: runs that were seen, with a log that could not be read. With a key they are read again.
        `upto`: what `whole` was after an earlier look for the same."""
        out: list[Row] = []
        why = ''
        try:
            found = [self._runs(event, branch, names, seen, upto) for event in EVENTS]
            runs = [one for chosen, _ in found for one in chosen]
            new = [
                one
                for one in runs
                if f'{one["id"]}.{one["run_attempt"]}' not in seen
                and (one['conclusion'] in FAILED or one['conclusion'] == 'success')
            ]
            new.sort(key=lambda one: one['id'], reverse=not seen)  # a younger run has a higher one
        except Unreadable as no:
            return no.why, out
        except (KeyError, TypeError, ValueError, AttributeError):  # not the answer it should be
            return 'connection', out
        until = time.monotonic() + LOOK
        for one in new[:MOST_RUNS]:
            if time.monotonic() > until:
                break
            try:
                out.append(self._run(one, one['conclusion'] in FAILED))
            except Unreadable as no:  # one that cannot be read holds up no other
                why = no.why
                if why == 'limit':
                    break
            except (KeyError, TypeError, ValueError, AttributeError):
                why = 'connection'
        if len(out) == len(new):
            self.whole = max(last for _, last in found)
        if self._key and why != 'limit':
            out += self._again(unnamed or [], until)
        return why or ('' if runs else 'none'), out

    def _again(self, marks: list[str], until: float) -> list[Row]:
        """What cannot be read here is left out, and says nothing of the checks: it may be gone by now."""
        out: list[Row] = []
        for mark in marks:
            if time.monotonic() > until:
                break
            id, _, attempt = mark.partition('.')
            try:
                one = self.ask(f'{self.base}/actions/runs/{id}/attempts/{attempt}')
                out.append(self._run(one, True))
            except Unreadable as no:
                if no.why == 'limit':
                    break
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        return out

    def _runs(
        self, event: str, branch: str, names: list[str], seen: set[str], upto: int
    ) -> tuple[list[Row], int]:
        """The finished runs that this event started, the newest first, as far back as the newest one that was
        seen of any event, or `upto`; and the newest few in any case: a slow run can end after a younger one
        was seen. Also the id of the newest run there is, chosen or not. GitHub is asked for one event at a
        time, so no run of another kind takes the place of these."""
        few = FIRST_WITH_KEY if self._key else FIRST
        known = {int(mark.partition('.')[0]) for mark in seen}
        since = max(upto, *known, 0)
        out: list[Row] = []
        newest = 0
        for page in range(1, PAGES + 1):
            told = self.ask(
                f'{self.base}/actions/runs', event=event, branch=branch, status='completed',
                per_page=PAGE, page=page, exclude_pull_requests='true',
            )['workflow_runs']  # fmt: skip
            out += [one for one in told if _is_on(one, branch) and _is_chosen(one, names)]
            newest = max([newest, *(one['id'] for one in told)])
            if len(told) < PAGE:
                break
            # Who did not look for these checks before goes on for the newest few, as they can be rare.
            if (not since or told[-1]['id'] <= since) and (upto or len(out) >= few or page >= RARE):
                break
        fresh = [at for at, one in enumerate(out) if one['id'] in known or (since and one['id'] > since)]
        return out[: max(fresh[-1] + 1 if fresh else 0, few)], newest

    def _run(self, one: Row, failed: bool) -> Row:
        """A failed one whose jobs do not come is told all the same, as a whole: later it can be too late, as
        the check may have passed by then. One that did not fail waits: it may have skipped a job."""
        try:
            jobs = self._jobs(one, failed)
        except (Unreadable, KeyError, TypeError, ValueError, AttributeError) as no:
            why = no.why if isinstance(no, Unreadable) else 'connection'
            if not failed or why == 'limit':
                raise
            gone = isinstance(no, Unreadable) and no.gone
            jobs = [{'name': '', 'result': 'failed', 'unread': 'gone' if gone else why}]
        if not any(job['result'] == 'failed' for job in jobs):  # the run itself is one too, without a name
            jobs.append({'name': '', 'result': 'failed' if failed else 'passed'})
        return {
            'id': one['id'], 'check': one['path'], 'called': one['name'] or one['path'],
            'number': one['run_number'], 'attempt': one['run_attempt'], 'url': one['html_url'],
            'at': int(datetime.fromisoformat(one['run_started_at']).timestamp()),
            'passed': not failed, 'jobs': jobs,
        }  # fmt: skip

    def _jobs(self, run: Row, failed: bool) -> list[Row]:
        out, logs = [], 0
        at = f'{self.base}/actions/runs/{run["id"]}/attempts/{run["run_attempt"]}'
        for page in range(1, 6):
            told = self._twice(self.ask, f'{at}/jobs', per_page=100, page=page)['jobs']
            for job in told:
                came = job['conclusion']
                if came == 'skipped':
                    out.append({'name': job['name'], 'result': 'skipped'})
                elif failed and came in FAILED:
                    steps = [s['name'] for s in job.get('steps') or [] if s.get('conclusion') in FAILED]
                    tests, unread = self._tests(job['id']) if logs < LOGS else ([], 'many')
                    logs += 1
                    out.append(
                        {'name': job['name'], 'result': 'failed', 'step': (steps or [''])[0], 'tests': tests,
                         'unread': unread}
                    )  # fmt: skip
                elif came == 'success' or (came in FAILED and not failed):  # one that is allowed to fail
                    out.append({'name': job['name'], 'result': 'passed'})
            if len(told) < 100:
                break
        return out

    def _tests(self, job: int) -> tuple[list[str], str]:
        """The tests that failed, from the log, or from what the check wrote beside the code; and why the log
        was not read: a word of `kairos.checks.UNREAD`. GitHub shows no log without a key, also of a public
        repository."""
        unread = 'no_key'
        if self._key:
            text, unread = self._log(job)
            if found := failed_tests(text):
                return found, ''
        try:
            notes = self.ask(f'{self.base}/check-runs/{job}/annotations', per_page=50)
        except Unreadable as no:
            if no.why == 'limit':
                raise
            return [], unread
        titles = [one['title'] for one in notes if one['annotation_level'] == 'failure' and one['title']]
        return list(dict.fromkeys(titles))[:TESTS], unread

    def _log(self, job: int) -> tuple[str, str]:
        """What it says, or why it was not read. Only at the limit does the run wait for the next look."""
        try:
            text = self._twice(self._read, f'{self.base}/actions/jobs/{job}/logs')
        except Unreadable as no:
            if no.why == 'limit':
                raise
            return '', 'gone' if no.gone else no.why
        return text.decode('utf-8', 'replace'), ''


def _is_on(run: Row, branch: str) -> bool:
    """Looked at here too, and not only asked for: a copy of the repository can have a branch of this name."""
    own = (run.get('head_repository') or {}).get('full_name') == (run.get('repository') or {}).get(
        'full_name'
    )
    return own and run['head_branch'] == branch and run['event'] in EVENTS


def _is_chosen(run: Row, names: list[str]) -> bool:
    return not names or run['name'] in names or run['path'] in names


def failed_tests(log: str) -> list[str]:
    out: dict[str, None] = {}
    for line in log.splitlines():
        line = re.sub(r'\x1b\[[0-9;]*m', '', line[:2000])
        line = re.sub(r'^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ', '', line).rstrip()
        for how in NAMED:
            if found := how.fullmatch(line):
                out[found[1]] = None
                break
        if len(out) == TESTS:
            break
    return list(out)


# The loop


class Checks:
    """`post`: to the hub. `repos`: what the hub last said of each repository this machine may work on."""

    def __init__(self, post: Callable[[str, Row], Any], repos: Callable[[], list[Row]]) -> None:
        self._post, self._repos = post, repos
        self._next: dict[str, tuple[float, object]] = {}
        self._whole: dict[str, tuple[object, int]] = {}  # how it was looked at, and `GitHub.whole` after it

    def watch(self, over: threading.Event) -> None:
        while not over.is_set():
            for its in self._repos():
                if its.get('checks') and not over.is_set():
                    try:
                        self.look(its)
                    except Exception as problem:  # the others are looked at all the same
                        print(
                            f'kairos: {its["id"]}: the checks were not told: {type(problem).__name__}',
                            flush=True,
                        )
            over.wait(PAUSE)

    def look(self, its: Row) -> None:
        """When it is time, or when the key or what is asked changed since."""
        repo, asked = repo_key(its['repo']), its['checks']
        key = keys().get(repo, '')
        how = (repo, its['branch'], asked['where'], asked['names'], key)
        due, before = self._next.get(its['id'], (0.0, None))
        if before == how and time.monotonic() < due:
            return
        self._next[its['id']] = (time.monotonic() + AGAIN, how)
        why, runs = 'place', []
        looked, upto = self._whole.get(its['id'], (None, 0))
        upto = upto if looked == how else 0
        if asked['where'] == 'github' and REPO.fullmatch(repo):
            with GitHub(repo, key) as place:
                why, runs = place.look(
                    its['branch'], asked['names'], set(asked['seen']), asked['unnamed'], upto
                )
                upto = max(upto, place.whole)
        self._post('checks', {'space': its['id'], 'why': why, 'runs': runs})
        self._whole[its['id']] = (how, upto)  # only now: what the hub did not hear was not told
        if why != 'connection' or not key:  # without a key the server answers too few questions to hurry
            self._next[its['id']] = (time.monotonic() + (EVERY_WITH_KEY if key else EVERY), how)
