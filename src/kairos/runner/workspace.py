"""Folders to work in: one clone per project, and one worktree per branch.

Everything stays under the runner's own root. Checkouts the owner uses are never touched.

Every git call the runner makes names the git folder the runner owns for the folder it works on, with
`--git-dir` and `--work-tree` (`git_words`). A session can write the `.git` of its folder and point it at a
folder of its own, where a `core.fsmonitor` or a hook would run, so that `.git` is never named by the runner.
The runner fetches from the address the hub gave for the project, and takes main and what is pushed from the
tips its last fetch recorded, never from a ref a session can move.

The runner takes one thing from the git settings of the user's own `~/.gitconfig`: its credential helpers,
which it hands to git itself (`_helper_pairs`), so an https address with a sign-in works as it did. Where it
copies files into a new folder (`bring`), it also asks git which ignore file the user has, and copies what
that says. Nothing else of that file is read.

Not closed here: the files the runner's git reads that a session can write, as the same user. They are the git
configuration of a clone (which its worktrees share) and of a copy in `once-git`; a worktree's `commondir`,
`gitdir` and `config.worktree`; and the user's `~/.gitconfig`. A program named in a setting of those can run
through the runner's git. Hooks do not: `git_env` sets `core.hooksPath` to nothing. Sessions run as the
user of the runner, so nothing stops them writing these. docs/how-it-works.md says the same.

The start check (`Workspaces` and `_differ`): a session starts with no settings source, so no hook,
permission, skill or rule of `.claude` runs in it, and the project's memory comes from main. Before each start
and wake-up the folder's `.claude` is compared with main as the runner last fetched it, by name, kind and git
object id. A difference that could run something refuses the start and names the one step that brings it back
(`_refuse`). Only `rules/`, `output-styles/` and `worktrees/` may differ, and entries that main's `.gitignore`
ignores do not count unless Claude Code reads their name. The runner fetches from the address the hub gave,
and takes main and what is pushed from the tips its last fetch recorded, never from a ref a session can move.
"""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from fnmatch import fnmatchcase
from itertools import islice
from pathlib import Path

from kairos.address import repo_key
from kairos.errors import Refused
from kairos.runner import copies, machine
from kairos.runner.command import PREFIX as COMMAND_PREFIX
from kairos.store import Row

PROTOCOLS = 'https:ssh:file'  # not `ext`, which runs a program
ENVIRONMENT = {  # what every git call of the runner is given: its own configuration, and nothing optional
    'GIT_CONFIG_NOSYSTEM': '1',
    'GIT_CONFIG_GLOBAL': os.devnull,
    'GIT_OPTIONAL_LOCKS': '0',
    'GIT_TERMINAL_PROMPT': '0',
    'GIT_ASKPASS': '',  # no program that asks for a password either: empty also passes over SSH_ASKPASS
    'GIT_ALLOW_PROTOCOL': PROTOCOLS,
}

_BRANCH = re.compile(r'[A-Za-z0-9][\w./-]*')
_ID = re.compile(r'[a-z][a-z0-9-]*')  # a project
_COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')  # an object id, sha-1 or sha-256

GIVEN = 300.0  # seconds in which a folder that was just handed out is not removed: a session starts in it
TRY_AGAIN = 3600.0  # after this a finished branch that could not go is tried again
AT_ONCE = 10  # finished branches of a project in one round: a session that starts there waits for it
ONCE = 'once'  # the folder with the copies that are thrown away
ONCE_GIT = 'once-git'  # the git folders of those copies: the runner's, not in the copy
SUBJECTS = 50  # of a branch's own commits, the newest whose subject it reports
MAIN = 'main'  # the clone of a project: its git folder is its own `.git`, in a folder no session writes
NEW = 'kairos-new'  # in the git folder of a branch's folder, until the listed files are copied (`bring`)
WORK = 'work'  # the folder with one worktree per branch
CLAUDE = '.claude'  # the folder of Claude's settings
# What Claude Code keeps in .claude and runs nothing from: rules/ and output-styles/. Skills, commands and
# agents can define hooks and permissions that act in a session, and workflows/ runs code, so none of them is
# on the list. Looked up in the Claude Code docs, "The .claude directory"
# (https://code.claude.com/docs/en/claude-directory). No session started by the runner reads rules/ or
# output-styles/ either: `--setting-sources` is empty, and the prompt carries only the memory files (see
# `_memory` in claude_code.py). So a change there changes nothing a session does; the folder is still kept as
# main has it.
# `worktrees` is where Claude Code keeps the git worktrees it makes (`claude --worktree`), and where a
# landing of the owner's keeps its folder. The docs name nothing run from it ("The .claude directory" does not
# mention it), and no session reads settings from `.claude`, so it is kept as it is and not compared.
INERT = ('output-styles', 'rules', 'worktrees')
# The names Claude Code reads from `.claude`, by "The .claude directory": an untracked entry of these stops a
# start even when main's `.gitignore` ignores it. Matched without case, as a file system would.
READS = (
    'settings*.json',
    'hooks',
    'skills',
    'commands',
    'agents',
    'workflows',
    'CLAUDE.md',
    'AGENTS.md',
    'agent-memory',
)
# Where git is told to push from such a copy: no address, and it says why.
NO_PUSH = '/a-session-on-a-schedule-does-not-push'
NO_PUSH_HOOK = '#!/bin/sh\necho "A session on a schedule does not push." >&2\nexit 1\n'
# The hook of a command whose step names the branch it moves (KAI-358): a push to that branch, and to no
# other, nor its removal. MOVES is a branch name: letters, digits and ./_- only (`_branch`).
ONLY_MOVES_HOOK = """\
#!/bin/sh
# Kairos: this command pushes to MOVES only.
while read -r from _ to _; do
  if [ "$to" != 'refs/heads/MOVES' ] || [ "$from" = '(delete)' ]; then
    echo 'This command pushes to MOVES only, the branch its step moves: nothing was pushed.' >&2
    exit 1
  fi
done
exit 0
"""
# The hooks of a folder for a branch (`guard_main`). Git looks for them in one place, so each stands for the
# project's own of that name, looked up when it runs: a project may name its place later.
HOOKS = (
    'applypatch-msg',
    'pre-applypatch',
    'post-applypatch',
    'pre-commit',
    'pre-merge-commit',
    'prepare-commit-msg',
    'commit-msg',
    'post-commit',
    'pre-rebase',
    'post-checkout',
    'post-merge',
    'pre-push',
    'post-rewrite',
    'reference-transaction',
    'post-index-change',
    'pre-auto-gc',
    'sendemail-validate',
)
OWN_HOOK = """\
own=
for level in --local --global --system; do
  [ -n "$own" ] || own=$(git config "$level" --includes --type=path core.hooksPath)
done
[ -n "$own" ] || own=$(git rev-parse --git-common-dir)/hooks
own=$own/${0##*/}
[ -x "$own" ] || exit 0
"""
PASS_ON = f'#!/bin/sh\n# Kairos: runs the hook of the project.\n{OWN_HOOK}exec "$own" "$@"\n'
# BASE is the project's main branch: letters, digits and ./_- only (`_branch`).
NO_MAIN = f"""\
#!/bin/sh
# Kairos: a builder does not push to the main branch. Then runs the hook of the project.
pushed=$(cat)
while read -r _ _ to _; do
  if [ "$to" = 'refs/heads/BASE' ]; then
    echo 'A builder does not push to BASE: finished work is reviewed first, and then landed.' >&2
    echo 'Nothing was pushed. Push your own branch, and hand the ticket on.' >&2
    exit 1
  fi
done <<END
$pushed
END
{OWN_HOOK}[ -z "$pushed" ] || pushed="$pushed
"
printf %s "$pushed" | "$own" "$@"
"""
# An https address that asks for a sign-in. The runner hands git the credential helpers of the user's
# ~/.gitconfig and no other setting of it. When no helper serves the address, or it fails, the project is
# refused with this sentence, which names both ways out.
HTTPS_SIGN_IN = (
    'The repository of this project is at an https address that asks for a sign-in, and no credential helper '
    'in the git settings of this machine (~/.gitconfig) signs in to it, or the one there fails. Either set a '
    'working credential helper for that address there, and start again; or give the project a repository '
    'address that begins with git@ and signs in with an ssh key, and start again.'
)
_HELPERS: dict[
    str, tuple[tuple[int, int, int], list[tuple[str, str]]]
] = {}  # the file's stamp, and its words, per path
SIGN_IN_WORDS = ('terminal prompts disabled', 'could not read Username', 'Authentication failed')


PAST = 200  # the most commits a turn's end names of its folder: enough to know a push of this session by


def git_dir_of(folder: Path) -> Path:
    """The git folder the runner owns for `folder`: never the `.git` in it, which a session can write. A
    clone's is its own `.git`; a worktree's is the folder its clone keeps for it, found by where the clone's
    own record says the worktree's `.git` is; a copy on a schedule's is in `once-git`. Refused for any other
    folder: the runner runs no git in one."""
    if folder.parent.name == WORK and _is_clone(folder.parent.parent / MAIN):
        return _admin_of(folder.parent.parent / MAIN, folder)
    if folder.parent.name == ONCE:
        return folder.parent.parent / ONCE_GIT / folder.name
    if folder.name == MAIN:
        return folder / '.git'
    raise Refused(f'{folder} is not a folder the runner keeps, so no git runs in it.')


def git_words(folder: Path) -> list[str]:
    """The start of a git command on `folder`: the runner's git folder for it, and `folder` as its work tree.
    Nothing else is on the command line: the runner's configuration is in the environment (`git_env`)."""
    return ['git', '--git-dir', str(git_dir_of(folder)), '--work-tree', str(folder)]


def past_of(folder: Path) -> list[str]:
    """The commit a session's folder stands on now, and after it the commits it builds on: the newest PAST,
    and PAST along its own line, where a merge of main counts as one. An old branch that took in a long main
    has its own older commits far behind main's by date (KAI-438). Read through the runner's own git folder
    for it. Empty for a folder the runner does not keep, or when git cannot say."""
    try:
        words = git_words(folder)
    except Refused:
        return []
    out: list[str] = []
    for line in ([], ['--first-parent']):
        ask = (*words, 'rev-list', f'--max-count={PAST}', *line, 'HEAD', '--')
        out += machine.ask(*ask, folder=folder, env=git_env()).split()
    return list(dict.fromkeys(out))


# The variables by which git is given configuration in its environment: COUNT, and KEY_n and VALUE_n. The
# runner's own come after those the starting environment carries (an owner's `environment` for sessions, in a
# check of a push), so they win where a key is the same.
_CONFIG_VARS = re.compile(r'GIT_CONFIG_(COUNT|KEY_[0-9]+|VALUE_[0-9]+)')
NO_HOOKS = ('core.hooksPath', os.devnull)  # no hook of a folder runs for the runner's own git calls


def _with_pairs(base: Mapping[str, str], pairs: list[tuple[str, str]]) -> dict[str, str]:
    """The environment git runs with: `base`, with the configuration it carries first, then `pairs`, all as
    GIT_CONFIG_COUNT, KEY_n and VALUE_n, and the runner's ENVIRONMENT. The pairs are never on a command line,
    where other users of the machine could read them in the list of processes."""
    theirs = [
        (base[f'GIT_CONFIG_KEY_{number}'], base[f'GIT_CONFIG_VALUE_{number}'])
        for number in range(int(base.get('GIT_CONFIG_COUNT', '0') or 0))
        if f'GIT_CONFIG_KEY_{number}' in base and f'GIT_CONFIG_VALUE_{number}' in base
    ]
    kept = {name: value for name, value in base.items() if not _CONFIG_VARS.fullmatch(name)}
    pairs = [*theirs, *pairs]
    env = {**kept, **ENVIRONMENT, 'GIT_CONFIG_COUNT': str(len(pairs))}
    for number, (key, value) in enumerate(pairs):
        env[f'GIT_CONFIG_KEY_{number}'] = key
        env[f'GIT_CONFIG_VALUE_{number}'] = value
    return env


def git_env(
    rewrite: Mapping[str, str] | None = None, given: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The environment of every git call of the runner, with its configuration in it: no hook runs
    (`core.hooksPath`, whatever a session wrote in a clone's or a worktree's git folder), the credential
    helpers of the user's own `~/.gitconfig`, and the addresses the owner rewrites (`rewrite`: given -> used).
    `given`: the environment the call starts from, the runner's own by default."""
    pairs = [
        NO_HOOKS,
        *_helper_pairs(),
        *((f'url.{used}.insteadOf', name) for name, used in (rewrite or {}).items()),
    ]
    return _with_pairs(os.environ if given is None else given, pairs)


def _helper_pairs() -> list[tuple[str, str]]:
    """The credential helpers of the user's own `~/.gitconfig`, in the order the file gives them. Only
    `credential.helper` and `credential.<address>.helper` are read, with `--no-includes`, so nothing else of
    the file, nor of any file it includes, is handed to git. Git then applies them as it does: to the address
    each names, and an empty one clears those before it. A file that cannot be read gives none, and the
    project is refused with HTTPS_SIGN_IN when it asks for a sign-in. Read again when the file changes."""
    path = Path.home() / '.gitconfig'
    try:
        stat = path.stat()
    except OSError:
        return []
    stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
    seen = _HELPERS.get(str(path))
    if seen and seen[0] == stamp:
        return seen[1]
    done = subprocess.run(
        [
            'git',
            'config',
            '--file',
            str(path),
            '--no-includes',
            '-z',
            '--get-regexp',
            r'^credential\.(.*\.)?helper$',
        ],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=30,
        check=False,
        env=_with_pairs(os.environ, [NO_HOOKS]),
    )
    pairs: list[tuple[str, str]] = []
    if done.returncode == 0:
        for entry in done.stdout.decode('utf-8', 'surrogateescape').split('\0'):
            key, found, value = entry.partition('\n')
            if found:  # an entry with no value is not a helper
                pairs.append((key, value))
    _HELPERS[str(path)] = (stamp, pairs)
    return pairs


def submodules_in(folder: Path) -> bool:
    """Whether a folder has a submodule. Git does not look into one here, so its changes would not be seen: a
    folder with one is kept as changed, and nothing of the submodule's own `.git` is read."""
    if (folder / '.gitmodules').exists():
        return True
    listed = _git_run(git_words(folder), folder, ('ls-files', '--stage'), 300, None)
    return any(line.startswith('160000 ') for line in listed.splitlines())


def _is_clone(folder: Path) -> bool:
    return (folder / '.git').is_dir()


def _admin_of(main: Path, folder: Path) -> Path:
    """The folder the clone keeps for this worktree: the one whose record names this folder's `.git`."""
    there = str(folder / '.git')
    for admin in sorted((main / '.git' / 'worktrees').glob('*')):
        record = admin / 'gitdir'
        if record.is_file() and record.read_text().strip() == there:
            return admin
    raise Refused(f'{folder} is not a worktree of the runner.')


# What the runner says of a git call that failed while it carried the owner's credential helper. Git's own
# text is read only to choose one of these, and is kept nowhere: a helper can print its own words in pieces.
# No sentence shows an address: the project's address stands in its settings, and is named by its name only.
SIGN_IN_FAULT = (
    "The server of this project's repository asks for a sign-in, and it was refused, or the credential "
    "helper of this machine's ~/.gitconfig for it failed or gave none. Make a helper that works for it "
    'there, or give the project an ssh (git@) address with an ssh key, and start again. Its address stands '
    'in the settings of the project.'
)
NO_ANSWER_FAULT = (
    "The server of this project's repository did not answer this machine. Check from this machine that its "
    'address answers, and start again. Its address stands in the settings of the project.'
)
OTHER_FAULT = (
    "git could not do what the runner asked for this project's repository, and the runner keeps no more "
    "of git's words than this. Check its address and git on this machine, and start again. Its address "
    'stands in the settings of the project.'
)
_SIGN_IN_WORDS = (
    'terminal prompts disabled',
    'could not read Username',
    'could not read Password',
    'Authentication failed',
    'returned error: 401',
    'returned error: 403',
    'cannot run',
    'No such file',
    'credential',
)
_NO_ANSWER_WORDS = (
    'Could not resolve host',
    'Failed to connect',
    'Connection refused',
    'Connection timed out',
    'Operation timed out',
    'Network is unreachable',
    "Couldn't connect",
    'timed out',
)


def failure_said(words: Sequence[str], stderr: str, tail: int = 600) -> str:
    """What the runner says of a git call that failed. A call that carried the owner's credential helper says
    only the runner's own words: one of three, for the fault, and no address. Any other call says git's text,
    as before."""
    if not _helper_pairs():
        return f'git {words[0]}: {stderr.strip()[-tail:]}'
    text = stderr.lower()
    if any(word.lower() in text for word in _SIGN_IN_WORDS):
        return SIGN_IN_FAULT
    if any(word.lower() in text for word in _NO_ANSWER_WORDS):
        return NO_ANSWER_FAULT
    return OTHER_FAULT


def _git_run(
    start: list[str],
    folder: Path,
    words: tuple[str, ...],
    wait: float,
    environ: Mapping[str, str] | None,
    rewrite: Mapping[str, str] | None = None,
) -> str:
    """What git prints, run in `folder`. `environ`: what git runs with, the runner's own by default; a check
    of what a session can do passes what a session is given, so that it asks the way a session asks. The
    runner's configuration is added by `git_env`."""
    done = subprocess.run(
        [*start, *words],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=wait,
        stdin=subprocess.DEVNULL,
        env=git_env(rewrite, environ),
    )
    if done.returncode:
        raise Refused(failure_said(words, done.stderr))
    return done.stdout.strip()


class Workspaces:
    def __init__(
        self,
        root: Path,
        rewrite: dict[str, str] | None = None,
        copy: Mapping[str, copies.Copy] | None = None,
    ) -> None:
        self.root = root
        self.copy = copy or {}
        self.rewrite = rewrite or {}
        self._lock = threading.Lock()
        self._counts: dict[tuple[str, str], tuple[int, int]] = {}
        self._changed: dict[tuple[str, str], list[str]] = {}
        self._subjects_of: dict[tuple[str, str], list[str]] = {}  # the subjects of a branch's own commits
        self._adds: dict[tuple[str, str], bool] = {}
        self.kept: dict[str, str] = {}  # finished branches whose folder stays, by folder: the reason
        self.left_out: dict[str, str] = {}  # worktrees of a clone that are no folder of the runner: the words
        self._given: dict[Path, float] = {}  # when each folder was last handed out
        self._tried: dict[tuple[str, str], float] = {}  # finished branches that could not go, and since when
        self._landed: set[str] = set()  # commits whose work was seen on the main branch: it stays there
        # The branches of each project's server as the last fetch of the runner had them. Main is read from
        # here, never from a ref a session could have moved.
        self._tips: dict[str, dict[str, str]] = {}

    def _git(
        self, folder: Path, *words: str, wait: float = 300, environ: Mapping[str, str] | None = None
    ) -> str:
        """git in a folder the runner keeps, through the git folder the runner owns for it."""
        return _git_run(git_words(folder), folder, words, wait, environ, self.rewrite)

    def _in_root(self, parent: Path, *words: str) -> str:
        """git in a folder that holds clones and has no git folder of its own: only to make a clone there."""
        return _git_run(['git', '-C', str(parent)], parent, words, 300, None, self.rewrite)

    def clone(self, project: str) -> Path:
        if not _ID.fullmatch(project):
            raise Refused(f'{project} is not a project id.')
        return self.root / project / MAIN

    def refresh(self, project: str, repo: str) -> Path:
        """The project's clone, with what is new on the server at `repo`, the address the hub gave. Records
        what each branch of that server is, as this fetch found it: that is what main means to the runner from
        here on. The clone's `origin` is not used: a session can change its address."""
        folder = self.clone(project)
        with self._lock:
            if not (folder / '.git').exists():
                folder.parent.mkdir(parents=True, exist_ok=True)
                _from_server(
                    repo, lambda: self._in_root(folder.parent, 'clone', '--quiet', '--', repo, folder.name)
                )
            for given, used in self.rewrite.items():  # the sessions that work here use git themselves
                self._git(folder, 'config', f'url.{used}.insteadOf', given)
            self._tips[project] = _from_server(repo, lambda: self._fetch(folder, repo))
        return folder

    def _fetch(self, folder: Path, repo: str) -> dict[str, str]:
        """Fetches every branch of `repo`, and returns the commit each branch is on the server. The branches
        are listed first: the fetch brings the commits they name, so each one is in the clone, or it fails."""
        tips = {}
        for line in self._git(folder, 'ls-remote', '--heads', '--', repo).splitlines():
            commit, found, name = line.partition('\t')
            if not (found and _COMMIT.fullmatch(commit) and name.startswith('refs/heads/')):
                raise Refused(
                    'The server gave a list of its branches that is not whole: nothing is taken from it.'
                )
            tips[name.removeprefix('refs/heads/')] = commit
        self._git(folder, 'fetch', '--quiet', '--prune', '--', repo, '+refs/heads/*:refs/remotes/origin/*')
        for commit in tips.values():  # each one is in the clone now, or nothing is recorded
            try:
                self._git(folder, 'cat-file', '-e', commit)
            except Refused:
                raise Refused(
                    'A commit of the server is not in the clone after the fetch: nothing is recorded.'
                ) from None
        return tips

    def _tip(self, project: str, base: str) -> str:
        """The commit the main branch of the server was at, at the last fetch of the runner."""
        tip = self._tips.get(project, {}).get(_branch(base), '')
        if not tip:
            raise Refused(f'The branch {base} of the project could not be read: fetch it first.')
        return tip

    def _is_empty(self, project: str) -> bool:
        """A repository with no commit yet: its server had no branch at the last fetch, and the clone never
        had a commit either. One that lost its branches is not such: its clone has files from before."""
        if self._tips.get(project) != {}:
            return False
        try:
            self._git(self.clone(project), 'rev-parse', '--verify', '--quiet', 'HEAD^{commit}')
        except Refused:
            return True
        return False

    def cannot_push(self, project: str, repo: str, environ: Mapping[str, str]) -> str:
        """Why a session here could not push its work, or nothing. `environ` is what a session is given, so
        the push is tried the way a session's is, to the address the hub gave. Sends nothing."""
        try:
            self._git(
                self.clone(project),
                'push',
                '--dry-run',
                '--quiet',
                '--',
                repo,
                'HEAD:refs/heads/kairos/try',
                wait=60,
                environ=environ,
            )
        except Refused as no:
            return no.said
        except subprocess.TimeoutExpired:
            return 'The server of the repository did not answer.'
        return ''

    def commit_of(self, folder: Path) -> str:
        """The commit a folder of the runner's is on."""
        return self._git(folder, 'rev-parse', 'HEAD').strip()

    def check_out(self, folder: Path, commit: str) -> None:
        """Puts a folder of the runner's on exactly this commit: a step after another runs on the commit that
        step passed (KAI-316). Refused when the clone does not have that commit, so the step does not run."""
        if not _COMMIT.fullmatch(commit):
            raise Refused(f'{commit[:12]} is not a commit, so the step cannot run on it.')
        self._git(folder, 'cat-file', '-e', f'{commit}^{{commit}}')
        self._git(folder, 'checkout', '--quiet', '--force', '--detach', commit)

    def for_reading(self, project: str, repo: str, base: str) -> Path:
        """The clone itself, standing on the newest main branch. Nobody builds here. Of a repository with no
        commit yet it is the clone as it is, with no files (KAI-193)."""
        folder = self.refresh(project, repo)
        with self._lock:
            if self._is_empty(project):
                return folder
            self._git(folder, 'checkout', '--quiet', '--force', '--detach', self._tip(project, base))
        return folder

    def for_branch(self, project: str, repo: str, base: str, branch: str) -> Path:
        """A folder of its own for this branch. The same branch always gets the same folder. It has what the
        server has of the branch, or this refuses (`_catch_up`)."""
        branch = _branch(branch)
        main = self.refresh(project, repo)
        folder = self._own_folder(project, branch)
        with self._lock:
            self._given[folder] = time.monotonic()
            if not (folder.is_dir() and _known_worktree(main, folder)):
                self._git(main, 'worktree', 'prune')
                known = self._git(main, 'for-each-ref', '--format=%(refname)', 'refs/heads')
                if f'refs/heads/{branch}' in known.splitlines():
                    self._git(main, 'worktree', 'add', '--quiet', str(folder), branch)
                else:  # the server's commit of the branch, as the last fetch recorded it, else main
                    start = self._tips.get(project, {}).get(branch) or self._tip(project, base)
                    self._git(
                        main, 'worktree', 'add', '--quiet', '--no-track', '-b', branch, str(folder), start
                    )
                (git_dir_of(folder) / NEW).touch()
            self._catch_up(folder, branch, self._tips.get(project, {}).get(branch, ''))
        return folder

    def bring(self, folder: Path, repo: str) -> list[str]:
        """Copies the files that this machine's runner.toml lists for `repo` into a folder of a ticket, once:
        when it is new. Says of each file that could not be copied which one it is, and why, never what is in
        it. A file that is there already is kept. A path that leads outside is refused, before anything is
        copied, and the folder stays new for the next start."""
        new = git_dir_of(folder) / NEW
        if not new.exists():
            return []
        left = []
        if copy := self.copy.get(repo_key(repo)):
            places = copies.places(copy, folder)
            absent = {file: at for file, at in places.items() if not os.path.lexists(at[1])}
            with self._lock:
                self._keep_out(folder, [here for _, here in absent.values()])
                left = [why for file, at in absent.items() if (why := self._bring_one(folder, file, *at))]
        new.unlink()
        return left

    def _bring_one(self, folder: Path, file: str, there: Path, here: Path) -> str:
        """Copies one file; the sentence that says why not, or nothing."""
        start = f'`{file}`, which this machine copies into each new folder, was not copied: '
        if not os.path.isfile(there):  # also when it may not be looked at
            return f'{start}there is no such file in the folder that runner.toml names.'
        try:
            self._git(folder, 'check-ignore', '--quiet', '--', str(here.relative_to(folder.resolve())))
        except Refused:
            return (
                f"{start}the project's own .gitignore says git must see it, so it could end up in a commit."
            )
        try:
            copies.put(there, here)
        except OSError as problem:
            return f'{start}{problem.strerror or "it could not be read or written"}.'
        return ''

    def _keep_out(self, folder: Path, files: list[Path]) -> None:
        """Has git ignore these files in this one folder. Git's own `info/exclude` counts for every folder of
        a clone, so an ignore file is named in the settings of this worktree. It stands in place of the user's
        own ignore file there, so what that one says is taken along."""
        if not files:
            return
        env = {name: value for name, value in os.environ.items() if not name.startswith('GIT_')}
        words = ('config', '--includes', '--type=path', '--get', 'core.excludesFile')
        own = machine.ask(*git_words(folder), *words, folder=folder, env=env)
        home = os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config'
        lines = b''
        with contextlib.suppress(OSError):  # most users have none
            lines = (folder / (own or Path(home, 'git/ignore'))).read_bytes() + b'\n'
        top = folder.resolve()
        for file in files:
            lines += os.fsencode(copies.pattern(str(file.relative_to(top)))) + b'\n'
        ignore = git_dir_of(folder) / 'kairos-ignore'
        ignore.write_bytes(lines)  # after a start that was cut off `own` is this one, and it is added to
        self._git(folder, 'config', 'extensions.worktreeConfig', 'true')
        self._git(folder, 'config', '--worktree', 'core.excludesFile', str(ignore.resolve()))

    def guard_main(self, folder: Path, base: str, builds: bool) -> None:
        """Whether a push to the main branch is refused in this folder of a branch: for a builder, and not for
        a reviewer, who may land. Said at each start and wake-up, as both get the same folder. A hook refuses
        it, named in the settings of this one worktree, so no other folder or repository is held to it. The
        project's own hooks run as before. That stops a mistake, not a session that means to: `--no-verify`
        goes past it, and the session can write the hook."""
        hooks = git_dir_of(folder) / 'kairos-hooks'
        with self._lock:
            if not builds and not hooks.is_dir():
                return
            hooks.mkdir(exist_ok=True)
            for name in HOOKS:
                refuses = builds and name == 'pre-push'
                fresh = hooks / f'{name}.new'  # a git of a session may run the old one now
                fresh.write_text(NO_MAIN.replace('BASE', _branch(base)) if refuses else PASS_ON)
                fresh.chmod(0o755)
                fresh.replace(hooks / name)
            self._git(folder, 'config', 'extensions.worktreeConfig', 'true')
            self._git(folder, 'config', '--worktree', 'core.hooksPath', str(hooks.resolve()))

    def _catch_up(self, folder: Path, branch: str, tip: str) -> None:
        """Moves a folder that is behind the server's commit of its branch forward to it, so that nobody
        judges or builds on old code. Forward only, and only where git writes over nothing of the folder.
        Otherwise this refuses and leaves it all as it is. A folder that had the server's commit before is
        left as it is too: a builder that rewrote its commits, or is in the middle of that, misses nothing."""
        if not tip or not self._lacks(folder, tip, 'HEAD'):
            return  # the same, or with commits that are not pushed yet
        on_branch = self._on(folder) == branch
        own = self._lacks(folder, 'HEAD', tip)
        if on_branch and not own:
            try:
                # An ignored file counts as well: git would write over one without a word.
                self._git(folder, 'merge', '--quiet', '--ff-only', '--no-overwrite-ignore', tip)
                return
            except Refused:
                pass
        if not self._lacks(folder, tip, *self._named(folder, branch)):
            return
        if not on_branch:
            way = 'is not on that branch'
        elif own:
            way = 'has commits of its own that the server does not have'
        else:
            way = 'has changed files of its own that the newer commits would write over'
        raise Refused(
            f'The branch {branch} has newer commits on the server, and its folder on this machine, {folder}, '
            f'{way}, so no session starts here: bring that folder up to date by hand, then start again.',
            why='setting',
        )

    def _on(self, folder: Path) -> str:
        """The branch this folder is on; empty when it is on none."""
        return self._git(folder, 'branch', '--show-current')

    def _lacks(self, folder: Path, commit: str, *those: str) -> bool:
        """Whether `commit`, or one before it, is in none of `those`."""
        return bool(self._git(folder, 'rev-list', '--max-count=1', commit, '--not', *those))

    def _named(self, folder: Path, branch: str) -> list[str]:
        """What HEAD and the branch of this folder are now, and every commit their reflogs say they were."""
        named = {'HEAD', f'refs/heads/{branch}'}
        for ref in ('HEAD', f'refs/heads/{branch}'):
            named.update(self._git(folder, 'reflog', 'show', '--format=%H', ref).split())
        return sorted(named)

    def for_once(self, project: str, repo: str, base: str, session: str, moves: str = '') -> Path:
        """A copy of its own for a session on a schedule, on the newest main branch and on no branch. Its
        commits and branches reach no other folder here. Its git folder is the runner's, in `once-git`, not in
        the copy, so a `.git` the session writes points nowhere the runner reads. Its configuration is in that
        git folder and the session can write it, as the same user; a hook there runs on none of the
        runner's own calls. A push is refused twice: by a hook, and, for when
        hooks are skipped, because git rewrites every address it pushes to into none. That stops a mistake.
        It does not stop a session that means to: it works as the user of this machine, with that user's
        git. What gets through stands in docs/how-it-works.md.

        `moves`: the branch a command's step moves, which the owner named (KAI-358). Then `origin` pushes to
        the project's repository, as the machine rewrites its address, and the hook lets a push to that
        branch through and refuses any other. Every other address is still rewritten into none: an address
        git is given for a push is rewritten, the one `origin` names for its pushes is not."""
        moves = moves and _branch(moves)
        main = self.refresh(project, repo)
        folder = self.root / project / ONCE / session
        gitdir = self.root / project / ONCE_GIT / session
        with self._lock:
            if folder.is_dir() and (gitdir / 'HEAD').is_file():
                return folder
            self.throw_away(folder)  # half of one
            tip = self._tip(project, base)
            folder.parent.mkdir(parents=True, exist_ok=True)
            gitdir.parent.mkdir(parents=True, exist_ok=True)
            self._in_root(
                folder.parent,
                'clone',
                '--quiet',
                '--no-checkout',
                f'--separate-git-dir={gitdir}',
                '--',
                str(main),
                folder.name,
            )
            for given, used in self.rewrite.items():
                self._git(folder, 'config', f'url.{used}.insteadOf', given)
            self._git(folder, 'remote', 'set-url', 'origin', repo)
            self._git(folder, 'remote', 'set-url', '--push', 'origin', repo if moves else NO_PUSH)
            # Every address begins with nothing. The longest beginning wins, so this repository is named too:
            # the machine's own git may rewrite a part of its address.
            for address in ('', repo.removesuffix('.git')):
                self._git(folder, 'config', '--add', f'url.{NO_PUSH}/.pushInsteadOf', address)
            self._git(folder, 'update-ref', f'refs/remotes/origin/{base}', tip)
            hook = gitdir / 'hooks' / 'pre-push'
            hook.parent.mkdir(exist_ok=True)
            hook.write_text(ONLY_MOVES_HOOK.replace('MOVES', moves) if moves else NO_PUSH_HOOK)
            hook.chmod(0o755)
            # The machine's own git may look for hooks elsewhere.
            self._git(folder, 'config', 'core.hooksPath', str(hook.parent.resolve()))
            self._git(folder, 'checkout', '--quiet', '--detach', tip)
        return folder

    def throw_away(self, folder: Path) -> None:
        if folder.parent.name == ONCE:
            shutil.rmtree(folder, ignore_errors=True)
            shutil.rmtree(folder.parent.parent / ONCE_GIT / folder.name, ignore_errors=True)

    def throw_all_away(self, held: Collection[str] = (), away: Collection[str] = ()) -> None:
        """What a runner that is gone left. No program works there any more, but for the commands `held`: such
        a command is found again, and its checkout goes when it is over (`throw_away_command`). `away`: the
        sessions whose work goes on outside this machine, which this runner follows from their folder."""
        kept = {COMMAND_PREFIX + job for job in held} | set(away)
        for folder in self.root.glob(f'*/{ONCE}/*'):
            if folder.name not in kept:
                self.throw_away(folder)
        for gitdir in self.root.glob(f'*/{ONCE_GIT}/*'):
            if gitdir.name not in kept:
                shutil.rmtree(gitdir, ignore_errors=True)

    def throw_away_command(self, job: str) -> None:
        """The checkout of a command an earlier runner took, and its git folder, whole or half made. Its
        project is not needed: the name of a job is in one project only."""
        for kind in (ONCE, ONCE_GIT):
            for folder in self.root.glob(f'*/{kind}/{COMMAND_PREFIX}{job}'):
                shutil.rmtree(folder, ignore_errors=True)

    def same_settings(self, project: str, base: str, folder: Path) -> None:
        """Refuses unless what stands in this folder's `.claude`, and at the top under any name a file
        system could take for it, is what main has there. Claude Code runs the hooks and settings of `.claude`
        outside the permission checks, so a branch that changed them runs them. The folders on the list
        (`INERT`) run nothing and are not compared; nothing inside them is read.

        Each entry is compared by its exact name and kind, and a file by the object git would store for it.
        Git's own filters run on the folder's copy (line ends, and what the folder's attributes say), so a
        difference in line ends alone counts only where git stores it. No name is folded to match another.
        Main is the commit the last fetch of the runner recorded, read from git's store by that commit: a ref
        that a session moved (`origin/<base>`) is not read at all.

        What the branch did not change is no change of the branch: an entry the same as in the commit the
        branch left main at, or the same as main, stops nothing. So a branch that is only behind main starts.
        An untracked entry that main's `.gitignore` ignores stops nothing either, unless Claude Code reads its
        name (`READS`). Main's `.gitignore` alone counts: the branch's own does not. Of a repository with no
        commit yet main has nothing, so anything there stops the start."""
        main = self.clone(project)
        try:
            if self._is_empty(project):
                tip = self._git(main, 'hash-object', '-t', 'tree', '/dev/null')  # git's name for no files
            else:
                tip = self._tip(project, base)
            fork = self._fork_claude(main, tip, folder)
            theirs = self._main_claude(main, tip)
            here = _folder_claude(folder, _gate(theirs, fork), lambda rel: self._stored(folder, rel))
            exempt = self._exempt(main, tip, folder, here, theirs, fork)
        except (Refused, OSError, ValueError, subprocess.SubprocessError):
            raise Refused(_cannot_compare(base)) from None
        differ = _differ(here, theirs, fork, base, exempt)
        if differ:
            held = [
                p for p, _ in differ if here.get(p, ('', ''))[0] == 'folder' and _holds_worktree(folder / p)
            ]
            raise Refused(_refuse([text for _, text in differ], base, _step(folder, base), held))

    def _fork_claude(self, main: Path, tip: str, folder: Path) -> dict[str, tuple[str, str]]:
        """What `.claude` has in the commit the folder's branch left main at. Empty when that commit cannot be
        found: then nothing is the same as then, and every change counts as the branch's."""
        try:
            head = self._git(folder, 'rev-parse', 'HEAD')
        except Refused:
            return {}
        fork = self._start(main, tip, head)
        return self._main_claude(main, fork) if fork else {}

    def _exempt(
        self,
        main: Path,
        tip: str,
        folder: Path,
        here: dict[str, tuple[str, str]],
        theirs: dict[str, tuple[str, str]],
        fork: dict[str, tuple[str, str]],
    ) -> set[str]:
        """The entries of `.claude` that stop nothing: untracked, ignored by main's `.gitignore`,
        and not a name Claude Code reads. Main and the fork have neither of them."""
        names = [p for p in here if p not in theirs and p not in fork and not _read_by_claude(p)]
        rules = self._gitignore(main, tip)
        if not names or rules is None:
            return set()
        tracked = set()  # the folder's index, and every folder above what is in it
        for path in self._git(folder, 'ls-files', '-z', '--', CLAUDE).split('\0'):
            parts = path.split('/')
            tracked.update('/'.join(parts[:n]) for n in range(1, len(parts) + 1))
        untracked = [p for p in names if p not in tracked]
        ignored = _ignored(rules, [p + '/' if here[p][0] == 'folder' else p for p in untracked])
        return {p for p in untracked if p in ignored or p + '/' in ignored}

    def _gitignore(self, main: Path, tip: str) -> bytes | None:
        """The `.gitignore` at the top of main's commit, as committed; None when there is none, or no file."""
        line = self._git(main, 'ls-tree', '-z', tip, '--', '.gitignore')
        if not line:
            return None
        meta, _ = line.split('\t', 1)
        mode, kind, sha = meta.split()
        if kind != 'blob' or mode == '120000':
            return None
        return self._object(main, sha)

    def _stored(self, folder: Path, rel: str) -> str:
        """The object id git stores for this file of the folder, with git's filters run as on a commit."""
        return self._git(folder, 'hash-object', f'--path={rel}', '--', rel)

    def _main_claude(self, main: Path, commit: str) -> dict[str, tuple[str, str]]:
        """What `commit` has under any name a file system could take for `.claude`, by path: its kind and,
        for a file, the object id git stores for it. Read from git's tree, so no filter runs."""
        out: dict[str, tuple[str, str]] = {}
        for line in self._git(main, 'ls-tree', '-r', '-t', '-z', commit).split('\0'):
            if not line:
                continue
            meta, path = line.split('\t', 1)
            mode, kind, sha = meta.split()
            if not _is_claude_name(path.split('/')[0]) or _inside_inert(path):
                continue
            if kind == 'tree':
                out[path] = ('folder', '')
            elif mode == '120000':
                out[path] = ('link', self._object(main, sha).decode('utf-8', 'surrogateescape'))
            elif kind == 'blob':
                out[path] = ('file', sha)
            else:
                out[path] = ('other', '')
        return out

    def _object(self, main: Path, sha: str) -> bytes:
        """The bytes git stores for this object, as committed: no filter, so no line ends are changed."""
        done = subprocess.run(
            [*git_words(main), 'cat-file', 'blob', sha],
            cwd=main,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=300,
            check=False,
            env=git_env(),
        )
        if done.returncode:
            raise Refused('git cat-file: an object could not be read')
        return done.stdout

    def branches(self, project: str, base: str, listed: Collection[str] = ()) -> list[Row]:
        """Each branch, here or on the repository's server: how far from the main branch, and where. `listed`:
        the branches the project names, when it names them (KAI-320). Then the main branch is told too, so the
        hub sees where it is, and each branch says in `on_branches` whether all of it is on each other one of
        them that the server has. A worktree the runner did not make, such as one a session made in its own
        folder, is not looked into: its branch is told without a folder, and `left_out` says so."""
        main = self.clone(project)
        if not (main / '.git').exists():
            return []
        tip = self._tip(project, base)
        folders = self._kept_folders(project, main)
        server = self._tips.get(project, {})  # each branch of the server, as the last fetch recorded it
        when = self._commits(main, set(server.values()))  # the commit's time and subject, for those
        parts = '%(refname:strip=2)%09%(objectname)%09%(committerdate:unix)%09%(contents:subject)'
        lines = self._git(main, 'for-each-ref', f'--format={parts}', 'refs/heads')
        here: dict[str, tuple[str, int, str]] = {}  # the branches of this clone
        for line in lines.splitlines():
            name, commit, at, subject = line.split('\t', 3)
            here[name] = (commit, int(at), subject)
        found: dict[str, Row] = {}
        others = {name: server[name] for name in listed if name != base and name in server}
        left_out = {'HEAD'} if base in listed else {'HEAD', base}
        for name in sorted((set(here) | set(server)) - left_out):
            if name in here:
                commit, at, subject = here[name]
            else:
                commit = server[name]
                at, subject = when[commit]
            ahead, behind = self._distance(main, tip, commit)
            one = self._state(main, tip, commit, at, others)
            there = None
            if name in server:
                there = self._state(main, tip, server[name], when[server[name]][0], others)
            found[name] = {
                'name': name, **one, 'subject': subject[:200], 'behind': behind,
                'files': self._files(main, tip, commit) if ahead else [],
                'subjects': self._subjects(main, tip, commit) if ahead else [],
                'remote': there is not None,
                'pushed': there is not None and not self._distance(main, there['commit'], commit)[0],
                'there': there if there != one else None,
                'folder': folders.get(name, ''), 'dirty': self._dirty(folders.get(name)),
            }  # fmt: skip
        return list(found.values())

    def on_server(self, project: str, branch: str, to: str, started: str = '') -> Row:
        """Whether the work of `branch` is on `to`, as the server had both at the last fetch (`refresh`
        first): what a command that moves a branch is judged on (KAI-382). Where the server has no `branch`
        (it may delete one once it is merged), or where `branch` is '', as for a line of the schedule,
        `started` is judged: the commit the command was given. It always says one or the other: work of which
        this clone has no commit, or that belongs on a branch the server does not have, is not there."""
        main = self.clone(project)
        tips = self._tips.get(project, {})
        commit = tips.get(branch, '')
        if not commit and started and self._has(main, started):
            commit = started
        if not commit or _branch(to) not in tips:
            return {'branch': branch, 'to': to, 'commit': commit, 'ahead': 0, 'landed': False, 'tip': ''}
        tip = self._tip(project, to)
        state = self._state(main, tip, commit, 0)
        return {
            'branch': branch,
            'to': to,
            'commit': commit,
            'ahead': state['ahead'],
            'landed': state['landed'],
            'tip': tip,  # where `to` is: a job moves it to exactly the commit it proved (KAI-320)
        }

    def _has(self, main: Path, commit: str) -> bool:
        try:
            self._git(main, 'cat-file', '-e', f'{commit}^{{commit}}')
        except Refused:
            return False
        return True

    def _state(
        self, main: Path, tip: str, commit: str, at: int, others: Mapping[str, str] | None = None
    ) -> Row:
        ahead, _ = self._distance(main, tip, commit)
        out = {
            'commit': commit, 'at': at, 'ahead': ahead,
            'landed': not ahead or self._is_in(main, tip, commit),
        }  # fmt: skip
        if others:
            out['on_branches'] = {name: self._holds(main, there, commit) for name, there in others.items()}
        return out

    def _holds(self, main: Path, tip: str, commit: str) -> bool:
        """Whether all of `commit` is in the commit `tip` of another branch: it is in its past, or merging it
        would change nothing. Unlike `_is_in`, it keeps nothing as landed on the main branch."""
        if not self._distance(main, tip, commit)[0]:
            return True
        if (tip, commit) not in self._adds:
            words = (*git_words(main), 'merge-tree', '--write-tree', tip, commit)
            merged = machine.ask(*words, folder=main, env=git_env(self.rewrite))
            self._adds[tip, commit] = merged != self._git(main, 'rev-parse', f'{tip}^{{tree}}')
        return not self._adds[tip, commit]

    def _commits(self, main: Path, commits: set[str]) -> dict[str, tuple[int, str]]:
        """The committer time and the subject of each commit given, as git has them in the clone."""
        if not commits:
            return {}
        lines = self._git(
            main, 'log', '--no-walk=unsorted', '--format=%H%x09%ct%x09%s', *sorted(commits), '--'
        )
        return {
            sha: (int(at), subject)
            for sha, at, subject in (line.split('\t', 2) for line in lines.splitlines())
        }

    def _folders(self, main: Path) -> dict[str, str]:
        out, here = {}, ''
        for line in self._git(main, 'worktree', 'list', '--porcelain').splitlines():
            if line.startswith('worktree '):
                here = line[9:]
            elif line.startswith('branch refs/heads/'):
                out[line[18:]] = here
        return out

    def _kept_folders(self, project: str, main: Path) -> dict[str, str]:
        """Of `_folders`, the clone itself and the folders the runner made. By where they are: a session can
        give a worktree of its own any name."""
        out, work = {}, (self.root / project / WORK).resolve()
        for branch, folder in self._folders(main).items():
            where = Path(folder)
            if where.parent.resolve() == work or where.resolve() == main.resolve():
                out[branch] = folder
            elif where.is_dir():
                self.left_out[folder] = (
                    f'{folder} is not a folder the runner keeps, so it is left out of the report. '
                    f'Its branch {branch} is told without a folder.'
                )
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
            merged = machine.ask(
                *git_words(main),
                'merge-tree',
                '--write-tree',
                tip,
                commit,
                folder=main,
                env=git_env(self.rewrite),
            )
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

    def _subjects(self, main: Path, base: str, commit: str) -> list[str]:
        """The subjects of its commits that the main branch lacks, newest first: by these the hub sees that
        each ticket of a group has a commit that names it (KAI-319)."""
        tip = self._git(main, 'rev-parse', base)
        if (tip, commit) not in self._subjects_of:
            lines = self._git(main, 'log', f'--max-count={SUBJECTS}', '--format=%s', f'{tip}..{commit}', '--')
            self._subjects_of[tip, commit] = [line[:200] for line in lines.splitlines()]
        return self._subjects_of[tip, commit]

    def _start(self, main: Path, base: str, tip: str) -> str:
        """Where the two parted; empty when they never were together."""
        return machine.ask(*git_words(main), 'merge-base', base, tip, folder=main, env=git_env(self.rewrite))

    def tidy(self, project: str, closed: Collection[str], busy: Collection[str] = ()) -> list[str]:
        """Removes the folders of finished branches: nothing uncommitted, and everything in the repository.
        "In the repository" means in a commit the server had at the last fetch of the runner, so a ref a
        session moved changes nothing here: every commit the folder's HEAD, its branch and their reflogs name
        is checked, so a commit moved out of both is still kept (KAI-250). A branch with no recorded tip has
        nothing pushed. The folder is removed as files, and never by git inside it: git would read the `.git`
        the session wrote. A folder that cannot be checked stays. The clone then forgets the worktree. A
        folder with a git worktree or a clone in it stays too: git does not show what is in one that is
        ignored, and its work would go unseen. `kept` says why a folder stays. `busy`: the folders somebody
        works in."""
        main = self.clone(project)
        gone, aside = [], []
        with self._lock:
            server = list(self._tips.get(project, {}).values())
            for branch, folder in self._folders(main).items():
                where = Path(folder)
                if branch not in closed or not where.is_dir() or not self._is_free(project, where, busy):
                    continue
                if why := self._holds_work(where, branch, server):
                    self._keep(where, branch, why)
                    continue
                try:
                    aside.append(self._put_aside(main, project, where))
                except (Refused, OSError):
                    self._keep(where, branch, 'it could not be moved')
                    continue
                self.kept.pop(folder, None)
                gone.append(branch)
        for folder in aside:  # this may take long, and nobody waits for it
            self.throw_away(folder)
        return gone

    def remove(self, its: Row, told: list[Row], busy: Collection[str]) -> list[str]:
        """Removes the finished branches of a project whole: the folder, the branch here and the branch on the
        server (KAI-208). Says what went, and what the server did not let go. `its`: the project as the hub
        gave it, with in `finished` those whose tickets are closed and that nobody works on. `told`: what the
        hub heard of each branch here. Only one that stands as it was told goes: the hub keeps its last
        commit, and that its work was on main, and cannot ask for either later. AT_ONCE at a time."""
        project, base, repo = its['id'], its['branch'], its['repo']
        main = self.clone(project)
        said: list[str] = []
        aside: list[Path] = []
        off: dict[str, str] = {}  # what goes from the server, with the commit it was seen at
        with self._lock:
            may = [one for one in told if one['name'] in its['finished'] and not self._tried_lately(one)]
            may = list(islice((o for o in may if not self._why_not_removed(project, base, o, busy)), AT_ONCE))
            if not may:
                return []
            # Somebody may have pushed, or taken back what was on the main branch, since the last look.
            self._tips[project] = _from_server(repo, lambda: self._fetch(main, repo))
            for one in may:
                if self._why_not_removed(project, base, one, busy):
                    continue
                try:
                    said += self._remove_here(project, one, aside)
                except (Refused, OSError) as no:  # this one stays; the others go on
                    self._tried[one['name'], one['commit']] = time.monotonic()
                    why = no.said if isinstance(no, Refused) else no.strerror
                    said.append(f'{one["name"]} stays here: {why}')
                    continue
                if there := self._tips[project].get(one['name']):
                    off[one['name']] = there
            if off:
                said += self._take_off(project, repo, off)
        for folder in aside:
            self.throw_away(folder)
        return said

    def _remove_here(self, project: str, one: Row, aside: list[Path]) -> list[str]:
        """The folder and the branch in this clone. `aside`: where the folder went, to be deleted later."""
        main, name = self.clone(project), one['name']
        here = self._here(main, name)
        if (folder := self._folder_of(project, name)) is not None:
            aside.append(self._put_aside(main, project, folder))
        self._git(main, 'worktree', 'prune')  # of a folder somebody deleted
        if not here:
            return []
        self._git(main, 'update-ref', '-d', f'refs/heads/{name}', here)
        return [f'removed the finished branch {name} here; its last commit is {one["commit"]}']

    def _why_not_removed(self, project: str, base: str, one: Row, busy: Collection[str]) -> str:
        """Why this branch stays, or nothing. What cannot be checked stays. When its folder holds something,
        a person has to look at it, and `kept` says so."""
        name, others = one['name'], self._others_than(project, one['name'])
        folder = self._folder_of(project, name)
        if folder is not None and not self._is_free(project, folder, busy):
            return 'somebody works in its folder, or it is no folder of the runner'
        try:
            if why := self._why_unsafe(project, base, one):
                return why
            if folder is None:
                return self._was_elsewhere(project, name, others)
            if self._on(folder) not in (name, ''):  # '': on no branch, as after a landing
                return 'another branch stands in its folder'
        except (Refused, subprocess.TimeoutExpired):
            return 'it could not be checked'
        if why := self._holds_work(folder, name, others):
            self._keep(folder, name, why)
        return why

    def _why_unsafe(self, project: str, base: str, one: Row) -> str:
        """Why the branch itself stays: it is not at the commits the hub heard of, or one is not on main."""
        main, name = self.clone(project), one['name']
        here, there = self._here(main, name), self._tips.get(project, {}).get(name, '')
        heard = (one['there'] or one)['commit'] if one['remote'] else ''
        if (here or there) != one['commit'] or there != heard:
            return 'it moved since the factory heard of it'
        tip = self._tip(project, base)
        if any(self._lacks(main, commit, tip) for commit in {here, there} - {''}):
            return f'not every commit of it is on {base}'
        return ''

    def _others_than(self, project: str, branch: str) -> list[str]:
        """The commits the server has when `branch` is gone from it."""
        return [commit for name, commit in self._tips.get(project, {}).items() if name != branch]

    def _was_elsewhere(self, project: str, branch: str, safe: list[str]) -> str:
        """Of a branch without a folder: whether it was at a commit that is nowhere else, such as one that was
        amended. With a folder `_holds_work` asks this."""
        main = self.clone(project)
        if not self._here(main, branch):
            return ''
        past = self._git(main, 'reflog', 'show', '--format=%H', f'refs/heads/{branch}').split()
        lost = past and self._git(main, 'rev-list', '--max-count=1', *past, '--not', *safe)
        return 'it was at commits that are nowhere else' if lost else ''

    def _holds_work(self, where: Path, branch: str, safe: list[str]) -> str:
        """What would be lost with this folder, or why that cannot be seen; empty when nothing would."""
        try:
            if self._dirty(str(where)):
                return 'it has changes that are not committed'
            if self._unpushed(where, branch, safe):
                return 'it has, or had, commits that are nowhere else'
            if (git_dir_of(where) / 'locked').exists():
                return 'git has it locked'
        except (Refused, subprocess.TimeoutExpired):
            return 'it could not be checked'
        if held := next((one for one in sorted(where.iterdir()) if _holds_worktree(one)), None):
            return (
                f'there is a git worktree or a clone in its {held.name}, which may hold work. Remove that by '
                'hand first'
            )
        return ''

    def _keep(self, folder: Path, branch: str, why: str) -> None:
        self.kept[str(folder)] = f'kept the folder of the finished branch {branch}, {folder}: {why}.'

    def _is_free(self, project: str, folder: Path, busy: Collection[str]) -> bool:
        """Whether this is a folder the runner made for a branch, and nobody works in it, nor is about to."""
        if folder.is_symlink() or folder.parent != self.root / project / WORK:
            return False
        if time.monotonic() - self._given.get(folder, -GIVEN) < GIVEN:
            return False
        at = folder.resolve()
        return not any(Path(one).resolve().is_relative_to(at) for one in busy)

    def _folder_of(self, project: str, branch: str) -> Path | None:
        """The folder of a branch, also when it stands on no branch now, as after a landing."""
        listed = self._folders(self.clone(project)).get(branch, '')
        folder = Path(listed) if listed else self._own_folder(project, branch)
        return folder if os.path.lexists(folder) else None

    def _own_folder(self, project: str, branch: str) -> Path:
        return self.root / project / WORK / branch.replace('/', '--')

    def _here(self, main: Path, branch: str) -> str:
        """The commit of the branch in this clone; empty when it has none of that name."""
        return self._git(main, 'for-each-ref', '--format=%(objectname)', f'refs/heads/{branch}')

    def _tried_lately(self, one: Row) -> bool:
        return time.monotonic() - self._tried.get((one['name'], one['commit']), -TRY_AGAIN) < TRY_AGAIN

    def _put_aside(self, main: Path, project: str, folder: Path) -> Path:
        """Out of the way in one step: a file that cannot be deleted, such as one of another user, then never
        leaves half a folder where the next session of this branch comes."""
        aside = self.root / project / ONCE / f'removed-{uuid.uuid4().hex}'
        aside.parent.mkdir(parents=True, exist_ok=True)
        folder.rename(aside)
        self._git(main, 'worktree', 'prune')
        return aside

    def _take_off(self, project: str, repo: str, off: dict[str, str]) -> list[str]:
        """Branches go from the server, in one push. Each only when it still stands there at the commit it was
        seen at: what somebody pushed meanwhile stays. One the server keeps is tried again after TRY_AGAIN."""
        main, why = self.clone(project), ''
        leases = [f'--force-with-lease=refs/heads/{name}:{commit}' for name, commit in off.items()]
        gone = [f':refs/heads/{name}' for name in off]
        try:
            self._git(main, 'push', '--quiet', '--no-verify', *leases, '--', repo, *gone, wait=60)
            self._tips[project] = {n: c for n, c in self._tips[project].items() if n not in off}
        except (Refused, subprocess.TimeoutExpired) as no:
            why = no.said if isinstance(no, Refused) else 'The server of the repository did not answer.'
            with contextlib.suppress(Refused, subprocess.TimeoutExpired):  # some of them may be gone
                self._tips[project] = self._fetch(main, repo)
        stays = [name for name in off if name in self._tips[project]]
        self._tried |= {(name, off[name]): time.monotonic() for name in stays}
        went = [name for name in off if name not in stays]
        said = [f'removed from the server: {", ".join(went)}'] if went else []
        return said + ([f'the server kept {", ".join(stays)}: {why}'] if stays else [])

    def _unpushed(self, where: Path, branch: str, server: list[str]) -> bool:
        """Whether a commit of this folder is not on the server at the last fetch. Not only what the branch
        and HEAD say now, which a session can move: also every commit that their reflogs name, so a commit
        moved out of both is still here (KAI-250). A branch with no recorded tip is not pushed."""
        named = self._named(where, branch)
        return bool(self._git(where, 'rev-list', '--max-count=1', *named, '--not', *server))

    def _dirty(self, folder: str | None) -> bool:
        if not folder or not Path(folder).is_dir():
            return False
        where = Path(folder)
        if submodules_in(where):  # kept as changed: git does not look into a submodule here
            return True
        return bool(self._git(where, 'status', '--porcelain', '--ignore-submodules=all'))

    def repo_and_branch(self, folder: Path) -> tuple[str, str]:
        """The address and the branch of a folder the runner keeps, as git says them there. Nothing else is
        asked: a folder the runner does not keep is named by nothing, and no program runs in it."""
        try:
            git_dir_of(folder)
        except Refused:
            return '', ''
        return (
            machine.ask(
                *git_words(folder), 'remote', 'get-url', 'origin', folder=folder, env=git_env(self.rewrite)
            ),
            machine.ask(
                *git_words(folder), 'branch', '--show-current', folder=folder, env=git_env(self.rewrite)
            ),
        )


def _from_server[T](repo: str, call: Callable[[], T]) -> T:
    """What `call` gets from the server at `repo`. An https address that asks for a sign-in is refused with
    one sentence that says what to do, instead of git's words. A server that does not answer in time is
    refused too, so the runner goes on with the others."""
    try:
        return call()
    except subprocess.TimeoutExpired:
        raise Refused('The server of the repository did not answer.') from None
    except Refused as no:
        if repo.startswith('https:') and any(word in no.said for word in SIGN_IN_WORDS):
            raise Refused(HTTPS_SIGN_IN) from None
        raise


def _known_worktree(main: Path, folder: Path) -> bool:
    try:
        return _admin_of(main, folder).is_dir()
    except Refused:
        return False


def _branch(name: str) -> str:
    if not _BRANCH.fullmatch(name) or '..' in name or name.endswith(('/', '.lock')):
        raise Refused(f'{name} is not a branch name.')
    return name


def _fold(name: str) -> str:
    return unicodedata.normalize('NFKC', name).casefold()


def _is_claude_name(name: str) -> bool:
    """Whether a file system could take this name for `.claude`: casefold, Unicode normalised, compared."""
    return _fold(name) == _fold(CLAUDE)


def _is_inert_folder(path: str) -> bool:
    return path in {f'{CLAUDE}/{name}' for name in INERT}


def _inside_inert(path: str) -> bool:
    """Below a folder of the list: not read as settings, and so not compared."""
    return any(path.startswith(f'{CLAUDE}/{name}/') for name in INERT)


def _folder_claude(
    folder: Path, theirs: dict[str, tuple[str, str]], stored: Callable[[str], str]
) -> dict[str, tuple[str, str]]:
    """What stands in this folder under any name a file system could take for `.claude`, by path, as
    `Workspaces._main_claude` has main's. `stored` gives the object id of a file, by its path in the
    folder. Only what main has as a folder is looked into, and only a file main has as a file is stored:
    anything else is different from main already, and `_differ` names it once, not with what is in it."""
    out: dict[str, tuple[str, str]] = {}
    for top in folder.iterdir():
        if _is_claude_name(top.name):
            _entry(top, top.name, out, stored, theirs)
    return out


def _entry(
    path: Path,
    rel: str,
    out: dict[str, tuple[str, str]],
    stored: Callable[[str], str],
    theirs: dict[str, tuple[str, str]],
) -> None:
    if path.is_symlink():
        out[rel] = ('link', os.readlink(path))
    elif path.is_dir():
        out[rel] = ('folder', '')
        if not _is_inert_folder(rel) and (rel == CLAUDE or theirs.get(rel) == ('folder', '')):
            for child in sorted(path.iterdir()):
                _entry(child, f'{rel}/{child.name}', out, stored, theirs)
    elif path.is_file():
        is_main_file = theirs.get(rel, ('', ''))[0] == 'file'
        out[rel] = ('file', stored(rel) if is_main_file else '')
    else:
        out[rel] = ('other', '')


def _word(entry: tuple[str, str]) -> str:
    return {'file': 'a file', 'link': 'a link', 'folder': 'a folder'}.get(entry[0], 'something else')


def _gate(theirs: dict[str, tuple[str, str]], fork: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """The kind of each path main or the fork has, for `_folder_claude`: a folder if either has it as one, so
    that what is in it is looked into; a file if either has it as one, so that its object id is stored."""
    out: dict[str, tuple[str, str]] = {}
    for path in {**theirs, **fork}:
        kinds = {side[path][0] for side in (theirs, fork) if path in side}
        out[path] = (
            ('folder', '') if 'folder' in kinds else ('file', '') if 'file' in kinds else ('other', '')
        )
    return out


def _read_by_claude(path: str) -> bool:
    """Whether Claude Code reads the entry of `.claude` that `path` is in (`READS`)."""
    parts = path.split('/')
    if len(parts) < 2:
        return True
    return any(fnmatchcase(_fold(parts[1]), _fold(name)) for name in READS)


def _ignored(rules: bytes, paths: list[str]) -> set[str]:
    """The paths that `rules`, a `.gitignore` of its own, ignores, by git's own matching. Run in an empty
    repository, with no ignore file of the user's or of the folder's, so only `rules` counts. The paths need
    not exist; a folder is given with its slash. Nothing ignored when git cannot run."""
    if not paths:
        return set()
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, '.gitignore').write_bytes(rules)
        env = git_env()
        machine.ask('git', 'init', '-q', tmp, env=env)
        out = machine.ask(
            'git',
            '--git-dir',
            str(Path(tmp, '.git')),
            '--work-tree',
            tmp,
            '-c',
            f'core.excludesFile={os.devnull}',
            'check-ignore',
            '--no-index',
            '--',
            *paths,
            folder=Path(tmp),
            env=env,
        )
    return {p.rstrip('/') for p in out.splitlines() if p}


def _holds_worktree(path: Path) -> bool:
    """Whether a folder is a git worktree, or holds one at any depth: a `.git` in it. No links followed."""
    if path.is_symlink() or not path.is_dir():
        return False
    return any('.git' in dirs or '.git' in files for _, dirs, files in os.walk(path))


def _differ(
    here: dict[str, tuple[str, str]],
    theirs: dict[str, tuple[str, str]],
    fork: dict[str, tuple[str, str]],
    base: str,
    exempt: set[str],
) -> list[tuple[str, str]]:
    """Each path the branch changed, or that differs from main, as (path, words). A path the same as the fork
    or as main is no difference; neither is one in `exempt`. A folder of the list, and `.claude` itself
    when it is a real folder that main does not have as something else, are judged by their own entries. A
    folder here that main does not have is named once, without what is in it."""
    differ: list[tuple[str, str]] = []
    extra: list[str] = []  # folders here that main does not have: named once, not with all that is in them
    for path in sorted(set(here) | set(theirs) | set(fork)):
        have, want, was = here.get(path), theirs.get(path), fork.get(path)
        if have in (was, want) or path in exempt:
            continue
        if any(path.startswith(folder + '/') for folder in extra):
            continue
        if have == ('folder', '') and (_is_inert_folder(path) or (path == CLAUDE and want in (None, have))):
            continue
        if have is None:
            differ.append((path, f'{path} is missing here, and {base} has it'))
        elif want is None:
            differ.append((path, f'{path} is {_word(have)} here, and {base} does not have it'))
            if have[0] == 'folder':
                extra.append(path)
        elif have[0] != want[0]:
            differ.append((path, f'{path} is {_word(have)} here, and {base} has {_word(want)}'))
        else:
            differ.append((path, f'{path} differs from {base}'))
    return differ


def _cannot_compare(base: str) -> str:
    return (
        f'The Claude settings of this folder cannot be compared with {base}, so no session starts here: '
        f'the branch {base} of the project could not be read. Check that this machine can reach the '
        'repository and that the branch exists, then start again.'
    )


def _step(folder: Path, base: str) -> str:
    """The step that works for this kind of folder, for each entry the refusal names. Each is followed by hand
    in the tests."""
    if folder.parent.name == ONCE:
        return (
            'This folder is kept for a session on a schedule. If it holds nothing you need, check first that '
            f'nothing works in it, then remove {folder}: the next run of that session makes it again '
            f'from the '
            f'newest {base}. Work in it that was never pushed goes with it.'
        )
    if folder.parent.name == WORK:
        return (
            f'In {folder}, for each entry named above (but not one that is, or holds, a git worktree: see '
            'above): where '
            f'{base} has it, run `rm -rf <entry>` and then `git checkout origin/{base} -- <entry>`; '
            f'where {base} '
            'does not, run `git rm -rf --ignore-unmatch <entry>` and then `rm -rf <entry>`. Then commit what '
            'changed, if anything, and start again. Or have the owner bring the change to '
            f'{base} by hand.'
        )
    return (
        f'In {folder}, for each entry named above (but not one that is, or holds, a git worktree: '
        'see above): '
        f'run `rm -rf <entry>`, and where {base} has it, run `git checkout origin/{base} -- <entry>`. '
        'Then start '
        'again.'
    )


NAMED = 20  # entries a refusal names: people read it, and the hub keeps it


def _refuse(differ: list[str], base: str, step: str, held: list[str]) -> str:
    more = len(differ) - NAMED
    rest = f'; and {more} more, named once these are as {base} has them' if more > 0 else ''
    worktree = (
        f'Git worktrees, or folders that hold one, are never removed with rm -rf: '
        f'for {", ".join(held[:NAMED])}, '
        'first check that nothing works there, then run `git worktree remove <entry>` in the clone of the '
        'project. '
        if held
        else ''
    )
    return (
        f'This folder has Claude settings that differ from {base}, the main branch of the project: '
        f'{"; ".join(differ[:NAMED])}{rest}. A session reads nothing from .claude, but the runner keeps that'
        f' folder as main has it, so no session starts here. {worktree}{step}'
    )
