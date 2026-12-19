"""Folders to work in: one clone per project, and one worktree per branch.

Everything stays under the runner's own root. Checkouts the owner uses are never touched.
"""

import contextlib
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from kairos.errors import Refused
from kairos.runner import machine
from kairos.store import Row

PROTOCOLS = 'https:ssh:file'  # not `ext`, which runs a program

_BRANCH = re.compile(r'[A-Za-z0-9][\w./-]*')
_ID = re.compile(r'[a-z][a-z0-9-]*')  # a project

GIVEN = 300.0  # seconds in which a folder that was just handed out is not tidied away
AGAIN = 3600.0  # after this a finished branch that could not go is tried again
UNHEARD = 180.0  # so long a server that did not answer is left alone
AT_ONCE = 10  # finished branches in one round: a session that starts waits for it
ONCE = 'once'  # the folder with the copies that are thrown away
# Where git is told to push from such a copy: no address, and it says why.
NO_PUSH = '/a-session-on-a-schedule-does-not-push'
NO_PUSH_HOOK = '#!/bin/sh\necho "A session on a schedule does not push." >&2\nexit 1\n'


class Workspaces:
    def __init__(self, root: Path, rewrite: dict[str, str] | None = None) -> None:
        self.root = root
        self.rewrite = rewrite or {}
        self._lock = threading.Lock()
        self._counts: dict[tuple[str, str], tuple[int, int]] = {}
        self._changed: dict[tuple[str, str], list[str]] = {}
        self._adds: dict[tuple[str, str], bool] = {}
        self._given: dict[Path, float] = {}  # when each folder was last handed out
        self._kept: dict[tuple[str, str], float] = {}  # finished branches that could not go, and since when
        self._unheard: dict[str, float] = {}  # projects whose server did not answer, and when
        self._landed: set[str] = set()  # commits whose work was seen on the main branch: it stays there

    def _git(self, folder: Path, *words: str, wait: float = 300) -> str:
        own = [
            part for given, used in self.rewrite.items() for part in ('-c', f'url.{used}.insteadOf={given}')
        ]
        done = subprocess.run(
            ['git', *own, '-C', str(folder), *words],
            capture_output=True,
            text=True,
            timeout=wait,
            stdin=subprocess.DEVNULL,
            env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': PROTOCOLS},
        )
        if done.returncode:
            raise Refused(f'git {words[0]}: {done.stderr.strip()[-600:]}')
        return done.stdout.strip()

    def clone(self, project: str) -> Path:
        if not _ID.fullmatch(project):
            raise Refused(f'{project} is not a project id.')
        return self.root / project / 'main'

    def refresh(self, project: str, repo: str) -> Path:
        """The project's clone, with what is new on the server of the repository."""
        folder = self.clone(project)
        with self._lock:
            if not (folder / '.git').exists():
                folder.parent.mkdir(parents=True, exist_ok=True)
                self._git(folder.parent, 'clone', '--quiet', '--', repo, folder.name)
            for given, used in self.rewrite.items():  # the sessions that work here use git themselves
                self._git(folder, 'config', f'url.{used}.insteadOf', given)
            self._git(folder, 'fetch', '--quiet', '--prune', 'origin')
        return folder

    def cannot_push(self, project: str) -> str:
        """Why a session here could not push its work, or nothing. Asks the repository's server and sends
        nothing."""
        try:
            self._git(
                self.clone(project),
                'push',
                '--dry-run',
                '--quiet',
                'origin',
                'HEAD:refs/heads/kairos/try',
                wait=60,
            )
        except Refused as no:
            return no.said
        except subprocess.TimeoutExpired:
            return 'The server of the repository did not answer.'
        return ''

    def for_reading(self, project: str, repo: str, base: str) -> Path:
        """The clone itself, standing on the newest main branch. Nobody builds here."""
        folder = self.refresh(project, repo)
        with self._lock:
            self._git(folder, 'checkout', '--quiet', '--force', '--detach', f'origin/{_branch(base)}')
        return folder

    def for_branch(self, project: str, repo: str, base: str, branch: str) -> Path:
        """A folder of its own for this branch. The same branch always gets the same folder."""
        branch = _branch(branch)
        main = self.refresh(project, repo)
        folder = self._own_folder(project, branch)
        with self._lock:
            self._given[folder.resolve()] = time.monotonic()
            known = self._refs(main)
            start = f'origin/{branch if f"refs/remotes/origin/{branch}" in known else _branch(base)}'
            new = [] if f'refs/heads/{branch}' in known else ['--no-track', '-b', branch]
            if (folder / '.git').exists():
                if self._left_it(folder):
                    with contextlib.suppress(Refused):  # it stands in another folder: this one stays as it is
                        self._git(folder, 'checkout', '--quiet', *new, start if new else branch)
                return folder
            self._git(main, 'worktree', 'prune')
            self._git(main, 'worktree', 'add', '--quiet', *new, str(folder), start if new else branch)
        return folder

    def _left_it(self, folder: Path) -> bool:
        """Whether the folder stands on no branch, as after a landing, with nothing in it that is its own."""
        if machine.ask('git', '-C', str(folder), 'symbolic-ref', '--quiet', 'HEAD') or self._dirty(folder):
            return False
        own = self._git(folder, 'rev-list', '--max-count=1', 'HEAD', '--not', '--branches', '--remotes')
        return not own

    def for_once(self, project: str, repo: str, base: str, session: str) -> Path:
        """A copy of its own for a session on a schedule, on the newest main branch and on no branch. Its
        commits and branches reach no other folder here. A push is refused twice: by a hook, and, for when
        hooks are skipped, because git rewrites every address it pushes to into none. That stops a mistake.
        It does not stop a session that means to: it works as the user of this machine, with that user's
        git. What gets through stands in docs/how-it-works.md."""
        main = self.refresh(project, repo)
        folder = self.root / project / ONCE / session
        with self._lock:
            if (folder / '.git').exists():
                return folder
            self.throw_away(folder)  # half of one
            folder.parent.mkdir(parents=True, exist_ok=True)
            self._git(folder.parent, 'clone', '--quiet', '--no-checkout', '--', str(main), folder.name)
            for given, used in self.rewrite.items():
                self._git(folder, 'config', f'url.{used}.insteadOf', given)
            self._git(folder, 'remote', 'set-url', 'origin', repo)
            self._git(folder, 'remote', 'set-url', '--push', 'origin', NO_PUSH)
            # Every address begins with nothing. The longest beginning wins, so this repository is named too:
            # the machine's own git may rewrite a part of its address.
            for address in ('', repo.removesuffix('.git')):
                self._git(folder, 'config', '--add', f'url.{NO_PUSH}/.pushInsteadOf', address)
            tip = self._git(main, 'rev-parse', f'origin/{_branch(base)}')
            self._git(folder, 'update-ref', f'refs/remotes/origin/{base}', tip)
            hook = folder / '.git' / 'hooks' / 'pre-push'
            hook.parent.mkdir(exist_ok=True)
            hook.write_text(NO_PUSH_HOOK)
            hook.chmod(0o755)
            # The machine's own git may look for hooks elsewhere.
            self._git(folder, 'config', 'core.hooksPath', str(hook.parent.resolve()))
            self._git(folder, 'checkout', '--quiet', '--detach', tip)
        return folder

    def throw_away(self, folder: Path) -> None:
        if folder.parent.name == ONCE:
            shutil.rmtree(folder, ignore_errors=True)

    def throw_all_away(self) -> None:
        """What a runner that is gone left. No program works there any more."""
        for folder in self.root.glob(f'*/{ONCE}/*'):
            self.throw_away(folder)

    def branches(self, project: str, base: str) -> list[Row]:
        """Each branch, here or on the repository's server: how far from the main branch, and where."""
        main = self.clone(project)
        if not (main / '.git').exists():
            return []
        folders = self._folders(main)
        parts = '%(refname)%09%(objectname)%09%(committerdate:unix)%09%(contents:subject)'
        lines = self._git(main, 'for-each-ref', f'--format={parts}', 'refs/heads', 'refs/remotes/origin')
        found: dict[str, Row] = {}
        server: dict[str, Row] = {}  # the commit each branch has there
        for line in sorted(lines.splitlines(), reverse=True):  # remotes first, then what is here wins
            ref, commit, at, subject = line.split('\t', 3)
            name = re.sub(r'^refs/(heads|remotes/origin)/', '', ref)
            if name in ('HEAD', base):
                continue
            ahead, behind = self._distance(main, f'origin/{base}', commit)
            one = {
                'commit': commit, 'at': int(at), 'ahead': ahead,
                'landed': not ahead or self._is_in(main, f'origin/{base}', commit),
            }  # fmt: skip
            if ref.startswith('refs/remotes'):
                server[name] = one
            there = server.get(name)
            found[name] = {
                'name': name, **one, 'subject': subject[:200], 'behind': behind,
                'files': self._files(main, f'origin/{base}', commit) if ahead else [],
                'remote': there is not None,
                'pushed': there is not None and not self._distance(main, there['commit'], commit)[0],
                'there': there if there != one else None,
                'folder': folders.get(name, ''), 'dirty': self._dirty(folders.get(name)),
            }  # fmt: skip
        return list(found.values())

    def _folders(self, main: Path) -> dict[str, str]:
        out, here = {}, ''
        for line in self._git(main, 'worktree', 'list', '--porcelain').splitlines():
            if line.startswith('worktree '):
                here = line[9:]
            elif line.startswith('branch refs/heads/'):
                out[line[18:]] = here
        return out

    def _distance(self, main: Path, base: str, commit: str) -> tuple[int, int]:
        tip = self._git(main, 'rev-parse', base)
        if (tip, commit) not in self._counts:
            behind, ahead = self._git(
                main, 'rev-list', '--left-right', '--count', f'{tip}...{commit}'
            ).split()
            self._counts[tip, commit] = int(ahead), int(behind)
        return self._counts[tip, commit]

    def _is_in(self, main: Path, base: str, commit: str) -> bool:
        """Whether the work is there as other commits, as after a squash: merging it would change nothing.
        Needs git 2.38; an older one says no."""
        tip = self._git(main, 'rev-parse', base)
        if commit not in self._landed and (tip, commit) not in self._adds:
            merged = machine.ask('git', '-C', str(main), 'merge-tree', '--write-tree', tip, commit)
            self._adds[tip, commit] = merged != self._git(main, 'rev-parse', f'{tip}^{{tree}}')
            if not self._adds[tip, commit]:
                self._landed.add(commit)
        return commit in self._landed

    def _files(self, main: Path, base: str, commit: str) -> list[str]:
        """The files it changes, so two branches that will meet in one file are seen before they land."""
        tip = self._git(main, 'rev-parse', base)
        if (tip, commit) not in self._changed:
            # A branch with a beginning of its own meets nothing: everything in it is different.
            start = self._start(main, tip, commit)
            names = self._git(main, 'diff', '--name-only', start, commit) if start else ''
            self._changed[tip, commit] = names.splitlines()[:300]
        return self._changed[tip, commit]

    def _start(self, main: Path, base: str, tip: str) -> str:
        """Where the two parted; empty when they never were together."""
        return machine.ask('git', '-C', str(main), 'merge-base', base, tip)

    def tidy(
        self, project: str, base: str, told: list[Row], closed: list[str], free: list[str], busy: set[str]
    ) -> list[str]:
        """Removes what is finished, and says what went. Of a branch that nobody has and that is on the main
        branch with every commit: its folder, the branch here and the branch on the server. Of a closed ticket
        whose work did not land: only the folder, once all of it is on the server.

        `told` is what the hub already heard of each branch here. Only a branch that still stands as it was
        told goes: the hub keeps that it was on the main branch, and cannot ask for it later. `busy`: folders
        where a program is at work."""
        main, said, off, aside = self.clone(project), [], [], []
        with self._lock:
            todo = [
                one
                for one in self._finished(project, told, closed, free, busy)
                if self._as_told(main, base, *one)  # one that may not go takes no place and costs no look
            ]
            if not todo or time.monotonic() - self._unheard.get(project, -UNHEARD) < UNHEARD:
                return []
            # Somebody may have pushed, or taken back what was on the main branch, since the last look.
            try:
                self._git(main, 'fetch', '--quiet', '--prune', 'origin', wait=60)
            except (Refused, subprocess.TimeoutExpired):
                self._unheard[project] = time.monotonic()
                return ['finished branches stay for now: the server of the repository does not answer.']
            for one, folder, whole in todo[:AT_ONCE]:
                name = one['name']
                try:
                    if not self._as_told(main, base, one, folder, whole):
                        continue
                    if folder:
                        aside.append(self._put_aside(main, project, Path(folder)))
                    if whole and f'refs/heads/{name}' in self._refs(main):
                        self._git(main, 'branch', '--quiet', '-D', name)
                except Refused as no:  # this one stays; the others go on
                    self._kept[name, one['commit']] = time.monotonic()
                    said.append(f'{name} stays here: {no.said}')
                    continue
                said.append(f'removed {name} here' if whole else f'removed the folder of {name} here')
                if whole and one['remote']:
                    off.append(one)
            said += self._take_off(main, off) if off else []
        for folder in aside:  # this may take long, and nobody waits for it
            self.throw_away(folder)
        return said

    def _finished(
        self, project: str, told: list[Row], closed: list[str], free: list[str], busy: set[str]
    ) -> list[tuple[Row, str, bool]]:
        """What may go, by what the hub heard: the branch, its folder, and whether all of it goes."""
        out = []
        for one in told:
            whole = one['name'] in free and _all_there(one)
            safe = one['folder'] and one['name'] in closed and (one['pushed'] or one['landed'])
            if not (whole or safe) or one['dirty'] or self._asked_lately(one):
                continue
            folder = self._folder_of(project, one)
            if not self._in_use(project, folder, busy):
                out.append((one, folder, whole))
        return out

    def _folder_of(self, project: str, one: Row) -> str:
        """The folder of a branch, also when what stands in it now is not the branch, as after a landing."""
        own = self._own_folder(project, one['name'])
        return one['folder'] or (str(own) if own.exists() else '')

    def _own_folder(self, project: str, branch: str) -> Path:
        return self.root / project / 'work' / branch.replace('/', '--')

    def _asked_lately(self, one: Row) -> bool:
        return time.monotonic() - self._kept.get((one['name'], one['commit']), -AGAIN) < AGAIN

    def _in_use(self, project: str, folder: str, busy: set[str]) -> bool:
        if not folder:
            return False
        at = Path(folder).resolve()
        if at.parent != (self.root / project / 'work').resolve():
            return True  # somebody's own
        if time.monotonic() - self._given.get(at, -GIVEN) < GIVEN:
            return True  # a session gets it now, which the hub's list may not know yet
        return any(at in (there := Path(one).resolve()).parents or at == there for one in busy)

    def _as_told(self, main: Path, base: str, one: Row, folder: str, whole: bool) -> bool:
        """Whether a branch still stands as the hub heard, and nothing in its folder would be lost."""
        if folder and Path(folder).exists() and not Path(folder, '.git').exists():
            return False  # no worktree: whatever it is, it is not ours to judge
        refs = self._refs(main)
        here, there = refs.get(f'refs/heads/{one["name"]}'), refs.get(f'refs/remotes/origin/{one["name"]}')
        on_server = (one['there'] or one)['commit'] if one['remote'] else None
        if (here or there) != one['commit'] or there != on_server or self._dirty(folder):
            return False
        commits = {one['commit'], on_server or one['commit']} if whole else set()
        if folder and not one['folder']:
            if machine.ask('git', '-C', folder, 'symbolic-ref', '--quiet', 'HEAD'):
                return False  # another branch stands in it
            commits.add(self._git(Path(folder), 'rev-parse', 'HEAD'))
        return not (
            commits and self._git(main, 'rev-list', '--max-count=1', *commits, '--not', f'origin/{base}')
        )

    def _put_aside(self, main: Path, project: str, folder: Path) -> Path:
        """Out of the way in one step, so that what cannot be deleted, such as a file of another user, never
        leaves half a folder where the next session of this branch comes."""
        aside = self.root / project / ONCE / f'{folder.name}-{uuid.uuid4().hex[:8]}'
        if not folder.exists():
            self._git(main, 'worktree', 'prune')
            return aside
        if Path(self._git(folder, 'rev-parse', '--absolute-git-dir'), 'locked').exists():
            raise Refused('its folder is locked.')
        self._git(main, 'worktree', 'prune')
        trees = self._git(main, 'worktree', 'list', '--porcelain').splitlines()
        if any(folder.resolve() in Path(line[9:]).parents for line in trees if line.startswith('worktree ')):
            raise Refused('another worktree stands in its folder.')
        try:
            aside.parent.mkdir(parents=True, exist_ok=True)
            folder.rename(aside)
        except OSError as no:
            raise Refused(f'its folder cannot be moved ({no.strerror}).') from None
        self._git(main, 'worktree', 'prune')
        return aside

    def _take_off(self, main: Path, off: list[Row]) -> list[str]:
        """Finished branches go from the server, in one push. Each only when it still stands there as it was
        seen: somebody may have pushed more. The project's hooks check what is pushed, and this is nothing."""
        seen = {one['name']: (one['there'] or one)['commit'] for one in off}
        leases = [f'--force-with-lease=refs/heads/{name}:{commit}' for name, commit in seen.items()]
        why = ''
        try:
            gone = [f':refs/heads/{name}' for name in seen]
            self._git(main, 'push', '--quiet', '--no-verify', *leases, 'origin', *gone, wait=60)
        except Refused as no:
            why = no.said
        except subprocess.TimeoutExpired:
            why = 'The server of the repository did not answer.'
        refs = self._refs(main)
        stays = [one for one in off if f'refs/remotes/origin/{one["name"]}' in refs]
        self._kept |= {(one['name'], one['commit']): time.monotonic() for one in stays}
        went = [one['name'] for one in off if one not in stays]
        said = [f'removed from the server: {", ".join(went)}'] if went else []
        return said + ([f'not removed from the server: {len(stays)}. {why}'] if stays else [])

    def _refs(self, main: Path) -> dict[str, str]:
        lines = self._git(main, 'for-each-ref', '--format=%(refname) %(objectname)').splitlines()
        return dict(line.split(' ', 1) for line in lines)

    def _dirty(self, folder: str | Path | None) -> bool:
        if not folder or not Path(folder).is_dir():
            return False
        return bool(self._git(Path(folder), '--no-optional-locks', 'status', '--porcelain'))


def _branch(name: str) -> str:
    if not _BRANCH.fullmatch(name) or '..' in name or name.endswith(('/', '.lock')):
        raise Refused(f'{name} is not a branch name.')
    return name


def _all_there(one: Row) -> bool:
    """Every commit of it is itself on the main branch, here and on the server, so removing it loses nothing.
    Work that landed as another commit (a squash) keeps its branch: its own commits are nowhere else."""
    return not one['ahead'] and not (one['there'] or one)['ahead']
