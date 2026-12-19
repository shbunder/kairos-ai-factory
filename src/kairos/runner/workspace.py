"""Folders to work in: one clone per project, and one worktree per branch.

Everything stays under the runner's own root. Checkouts the owner uses are never touched.
"""

import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from kairos.errors import Refused
from kairos.runner import machine
from kairos.store import Row

PROTOCOLS = 'https:ssh:file'  # not `ext`, which runs a program

_BRANCH = re.compile(r'[A-Za-z0-9][\w./-]*')
_ID = re.compile(r'[a-z][a-z0-9-]*')  # a project

GIVEN = 300.0  # seconds in which a folder that was just handed out is not tidied away
AGAIN = 3600.0  # after this the server is asked again to remove a branch it kept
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
        self._given: dict[str, float] = {}  # when each folder was last handed out
        self._kept: dict[tuple[str, str], float] = {}  # finished branches the server kept, and since when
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
        folder = self.root / project / 'work' / branch.replace('/', '--')
        with self._lock:
            self._given[str(folder)] = time.monotonic()
            if (folder / '.git').exists():
                return folder
            self._git(main, 'worktree', 'prune')
            known = self._git(main, 'for-each-ref', '--format=%(refname)')
            if f'refs/heads/{branch}' in known.splitlines():
                self._git(main, 'worktree', 'add', '--quiet', str(folder), branch)
            else:
                there = f'refs/remotes/origin/{branch}' in known.splitlines()
                start = f'origin/{branch}' if there else f'origin/{_branch(base)}'
                self._git(main, 'worktree', 'add', '--quiet', '--no-track', '-b', branch, str(folder), start)
        return folder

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
        self, project: str, told: list[Row], closed: list[str], free: list[str], busy: set[str]
    ) -> list[str]:
        """Removes what is finished, and says what went. Of a branch that nobody has and that is on the main
        branch with every commit: its folder, the branch here and the branch on the server. Of a closed ticket
        whose work did not land: only the folder, once all of it is on the server.

        `told` is what the hub already heard of each branch here. Only a branch that still stands as it was
        told goes: the hub keeps that it was on the main branch, and cannot ask for it later. `busy`: folders
        where a program is at work."""
        main, said, off = self.clone(project), [], []
        with self._lock:
            for one in told:
                name, folder = one['name'], one['folder']
                whole = name in free and _all_there(one)
                if not whole and not (folder and name in closed and (one['pushed'] or one['landed'])):
                    continue
                if folder in busy or not self._as_told(main, one):
                    continue
                try:
                    if went := self._remove_here(main, one, whole):
                        said.append(f'{name}: removed {went} here')
                except Refused as no:  # this one stays; the others go on
                    said.append(f'{name} stays here: {no.said}')
                    continue
                at = (name, (one['there'] or one)['commit'])
                if whole and one['remote'] and time.monotonic() - self._kept.get(at, -AGAIN) >= AGAIN:
                    off.append(at)
                if max(len(said), len(off)) >= AT_ONCE:
                    break
            return said + self._take_off(main, off)

    def _as_told(self, main: Path, one: Row) -> bool:
        """Whether a branch still stands as the hub heard, and its folder is ours, clean and not given out."""
        folder = one['folder']
        if folder and (self.root not in Path(folder).parents or self._dirty(folder)):
            return False
        if folder and time.monotonic() - self._given.get(folder, -GIVEN) < GIVEN:
            return False  # a session gets it now, which the hub's list may not know yet
        refs = self._refs(main)
        here, there = refs.get(f'refs/heads/{one["name"]}'), refs.get(f'refs/remotes/origin/{one["name"]}')
        on_server = (one['there'] or one)['commit'] if one['remote'] else None
        return (here or there) == one['commit'] and there == on_server

    def _remove_here(self, main: Path, one: Row, whole: bool) -> str:
        went = []
        if one['folder']:
            self._git(main, 'worktree', 'remove', one['folder'])
            went.append('the folder')
        if whole and f'refs/heads/{one["name"]}' in self._refs(main):
            self._git(main, 'branch', '--quiet', '-D', one['name'])
            went.append('the branch')
        return ' and '.join(went)

    def _take_off(self, main: Path, off: list[tuple[str, str]]) -> list[str]:
        """Finished branches go from the server, in one push. Each only when it still stands there as it was
        seen: somebody may have pushed more. The project's hooks check what is pushed, and this is nothing."""
        if not off:
            return []
        leases = [f'--force-with-lease=refs/heads/{name}:{commit}' for name, commit in off]
        names = [f':refs/heads/{name}' for name, _ in off]
        why = ''
        try:
            self._git(main, 'push', '--quiet', '--no-verify', *leases, 'origin', *names, wait=60)
        except Refused as no:
            why = no.said
        except subprocess.TimeoutExpired:
            why = 'The server of the repository did not answer.'
        refs = self._refs(main)
        stays = [one for one in off if f'refs/remotes/origin/{one[0]}' in refs]
        self._kept |= dict.fromkeys(stays, time.monotonic())  # another machine was first, or this one may not
        gone = [one[0] for one in off if one not in stays]
        said = [f'removed from the server: {", ".join(gone)}'] if gone else []
        return said + ([f'not removed from the server: {len(stays)}. {why}'] if stays else [])

    def _refs(self, main: Path) -> dict[str, str]:
        lines = self._git(main, 'for-each-ref', '--format=%(refname) %(objectname)').splitlines()
        return dict(line.split(' ', 1) for line in lines)

    def _dirty(self, folder: str | None) -> bool:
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
