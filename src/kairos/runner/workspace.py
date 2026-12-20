"""Folders to work in: one clone per project, and one worktree per branch.

Everything stays under the runner's own root. Checkouts the owner uses are never touched.
"""

import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from kairos.errors import Refused
from kairos.runner import machine
from kairos.store import Row

PROTOCOLS = 'https:ssh:file'  # not `ext`, which runs a program

_BRANCH = re.compile(r'[A-Za-z0-9][\w./-]*')
_ID = re.compile(r'[a-z][a-z0-9-]*')  # a project

ONCE = 'once'  # the folder with the copies that are thrown away
WORK = 'work'  # the folder with one worktree per branch
CLAUDE = '.claude'  # the folder of settings; on a Mac `.Claude` is the same folder
SETTINGS = (
    'settings'  # the files of .claude/ that Claude Code reads as settings: settings.json, settings.local.json
)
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
        folder = self.root / project / WORK / branch.replace('/', '--')
        with self._lock:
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

    def same_settings(self, project: str, base: str, folder: Path) -> None:
        """Refuses unless the `.claude/settings*` files of this folder are those of the project's main branch.
        Claude Code runs the hooks of such a file outside the permission checks, so a file that a branch
        committed, or that stands here unversioned, would run them. What cannot be compared is refused too.

        Names are compared without regard to capitals, as a Mac takes `.Claude` and `SETTINGS.json` for
        `.claude` and `settings.json`; a name with capitals is refused on every system. The main branch is
        what the last fetch of the repository had: every road to a session fetches first (`refresh`), so
        `origin/<base>` is never older than that start."""
        ref = f'origin/{_branch(base)}'
        try:
            theirs, theirs_dirs = self._settings_on(self.clone(project), ref)
        except Refused:
            raise Refused(_cannot_compare(base)) from None
        dirs = sorted({one.name for one in folder.iterdir() if _is_claude(one.name)} | theirs_dirs)
        differ = [
            f'{name} is written with capitals; the folder is {CLAUDE}' for name in dirs if name != CLAUDE
        ]
        now, here = self._settings_now(folder, dirs, base)
        differ += here + _compare(now, theirs, base)
        if differ:
            raise Refused(_refuse(differ, base, _step(folder, base)))

    def _settings_now(
        self, folder: Path, dirs: list[str], base: str
    ) -> tuple[dict[str, tuple[str, str]], list[str]]:
        """The settings files here, by lower-case name: (name as it is, blob or what it is instead). And what
        is wrong with a `.claude` folder that is a link."""
        now: dict[str, tuple[str, str]] = {}
        links: list[str] = []
        for name in dirs:
            path = folder / name
            if path.is_symlink():
                links.append(_differs(name, 'a link', '', base))
            elif path.is_dir():
                for one in path.iterdir():
                    if _is_settings(one.name):
                        now[one.name.lower()] = (one.name, self._settings_here(folder, one))
        return now, links

    def _settings_on(self, main: Path, ref: str) -> tuple[dict[str, str], set[str]]:
        """The blob of each settings file that `ref` has directly in a `.claude` folder, and the names of
        those folders, whatever their capitals: the top of the repository is listed for them."""
        dirs = {one for one in self._git(main, 'ls-tree', '--name-only', ref).splitlines() if _is_claude(one)}
        theirs: dict[str, str] = {}
        for name in dirs:
            for line in self._git(main, 'ls-tree', '-r', ref, '--', name).splitlines():
                meta, path = line.split('\t', 1)
                inside = path.removeprefix(f'{name}/')
                if '/' not in inside and _is_settings(inside):
                    theirs[inside] = meta.split()[2]
        return theirs, dirs

    def _settings_here(self, folder: Path, path: Path) -> str:
        """The blob of this file, or what it is instead: a link, a folder, or '' for no file."""
        if path.is_symlink():
            return 'a link'
        if path.is_dir():
            return 'a folder'
        if path.is_file():
            return self._git(folder, 'hash-object', '--no-filters', str(path))
        return ''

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

    def tidy(self, project: str, base: str, closed: list[str]) -> list[str]:
        """Removes the folders of finished branches: nothing uncommitted, and everything in the repository."""
        main = self.clone(project)
        gone = []
        with self._lock:
            for branch, folder in self._folders(main).items():
                if branch not in closed or self.root not in Path(folder).parents or self._dirty(folder):
                    continue
                if self._git(main, 'rev-list', '--max-count=1', branch, '--not', '--remotes=origin'):
                    continue
                self._git(main, 'worktree', 'remove', folder)
                gone.append(branch)
        return gone

    def _dirty(self, folder: str | None) -> bool:
        if not folder or not Path(folder).is_dir():
            return False
        return bool(self._git(Path(folder), '--no-optional-locks', 'status', '--porcelain'))


def _branch(name: str) -> str:
    if not _BRANCH.fullmatch(name) or '..' in name or name.endswith(('/', '.lock')):
        raise Refused(f'{name} is not a branch name.')
    return name


def _compare(now: dict[str, tuple[str, str]], theirs: dict[str, str], base: str) -> list[str]:
    """Each settings file here against main's, matched without regard to capitals. A name with capitals is
    refused, so a match on the lower case is never taken for the file itself."""
    differ = [
        f'.claude/{name} is written with capitals; the name has to be in lower case'
        for name in sorted({n for n, _ in now.values()} | set(theirs))
        if name != name.lower()
    ]
    want = {name.lower(): (name, blob) for name, blob in theirs.items()}
    for key in sorted(now.keys() | want.keys()):
        shown = (now.get(key) or want[key])[0]
        have = now.get(key, ('', ''))[1]
        main_has = want.get(key, ('', ''))[1]
        if have != main_has:
            differ.append(_differs(f'.claude/{shown}', have, main_has, base))
    return differ


def _differs(name: str, now: str, want: str, base: str) -> str:
    """`now` and `want` are blobs, or '' for no file; `now` may also say what it is instead."""
    if now in ('a link', 'a folder'):
        return f'{name} is {now} here'
    if not now:
        return f'{name} is missing here, and {base} has it'
    if not want:
        return f'{name} is here, and {base} does not have it'
    return f'{name} differs from {base}'


def _is_claude(name: str) -> bool:
    return name.lower() == CLAUDE


def _is_settings(name: str) -> bool:
    return name.lower().startswith(SETTINGS)


def _cannot_compare(base: str) -> str:
    return (
        f'The Claude settings of this folder cannot be compared with {base}, so no session starts here: '
        f'the branch {base} of the project could not be read. Check that this machine can reach the '
        'repository and that the branch exists, then start again.'
    )


def _step(folder: Path, base: str) -> str:
    """The step that works for this kind of folder: each is made again or changed by hand."""
    if folder.parent.name == ONCE:
        return (
            'This folder is kept for a session on a schedule. If it holds nothing you need, remove '
            f'{folder}: the next run of that session makes it again from the newest {base}. Work in it that '
            'was never pushed goes with it.'
        )
    if folder.parent.name == WORK:
        return (
            f'If this branch is behind {base}, merge {base} into it and start again. Otherwise put back what '
            f'{base} has in .claude on this branch (remove each file that {base} does not have), or have the '
            f'owner bring the change to {base} by hand.'
        )
    return (
        f'Put back what {base} has in .claude here: remove each file here that {base} does not have, and '
        f'restore the others. Or have the owner bring the change to {base} by hand.'
    )


def _refuse(differ: list[str], base: str, step: str) -> str:
    return (
        f'This folder has Claude settings that differ from {base}, the main branch of the project: '
        f'{"; ".join(differ)}. Claude Code runs the hooks in such a file outside the permission checks, so '
        f'no session starts here. {step}'
    )
