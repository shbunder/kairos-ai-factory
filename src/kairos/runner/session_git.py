"""The runner's side of the session side's git (KAI-259, design/session-git): what it asks a place, and what
counts as an answer.

The runner runs no git on a session folder. Each call goes to a place (slots.py), which runs one verb of
slot_git.py as the session user. The runner reads the answer by its shape: an answer of the wrong shape is
not known (None), and the caller keeps the folder. Each id the runner sends must be on the server; `on_server`
answers that with the runner's own git on its clone of the project.
"""

import re
from collections.abc import Callable
from pathlib import Path

from kairos.errors import Refused
from kairos.runner import slot_git, slots

_HEX = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')  # an object id, sha-1 or sha-256
_BRANCH = re.compile(r'[A-Za-z0-9][\w./-]*')  # the branch rule of the runner (workspace._BRANCH)
_COUNTS = re.compile(r'(0|[1-9][0-9]*)\t(0|[1-9][0-9]*)\n')  # `rev-list --left-right --count`
_STATUS = frozenset(' MTADRCU?!')  # the letters of `status --porcelain`


def _name_ok(name: str) -> bool:
    return (
        bool(name)
        and len(name.encode()) <= slot_git.NAMES_LONGEST
        and all(ord(c) >= 32 and ord(c) != 127 for c in name)
    )


def _one_id(text: str) -> str | None:
    """An answer that is one object id and a newline."""
    line = text[:-1] if text.endswith('\n') else ''
    return line if _HEX.fullmatch(line) else None


def _ids(text: str) -> list[str] | None:
    """An answer that is one object id per line, each with its newline; '' is none."""
    if text == '':
        return []
    if not text.endswith('\n'):
        return None
    lines = text[:-1].split('\n')
    return lines if all(_HEX.fullmatch(line) for line in lines) else None


def _names(text: str) -> list[str] | None:
    """An answer of NUL-separated names, each with its NUL; '' is none."""
    if text == '':
        return []
    if not text.endswith('\0'):
        return None
    names = text[:-1].split('\0')
    return names if all(_name_ok(name) for name in names) else None


def _status(text: str) -> list[str] | None:
    """`status --porcelain -z`: each entry is two letters, a space and a name; a rename adds its old name."""
    if text == '':
        return []
    if not text.endswith('\0'):
        return None
    entries = text[:-1].split('\0')
    names: list[str] = []
    at = 0
    while at < len(entries):
        entry = entries[at]
        if len(entry) < 4 or entry[2] != ' ' or not set(entry[:2]) <= _STATUS:
            return None
        names.append(entry[3:])
        at += 1
        if set(entry[:2]) & {'R', 'C'}:  # a rename or a copy: its old name is the entry after it
            if at >= len(entries):
                return None
            names.append(entries[at])
            at += 1
    return names if all(_name_ok(name) for name in names) else None


class Side:
    """The session side of one project on a machine: its clone and its worktrees, made, read and removed by a
    place. `on_server(commit)` says whether the runner's own git finds that commit on the server."""

    def __init__(self, places: slots.Places, on_server: Callable[[str], bool]) -> None:
        """The side of one project, asked through `places`; `on_server` checks a commit with runner git."""
        self.places = places
        self.on_server = on_server

    def _ask(
        self, verb: str, clone: Path, folder: Path, args: dict[str, object] | None = None
    ) -> tuple[int, str]:
        request = {'verb': verb, 'clone': str(clone), 'folder': str(folder), 'args': args or {}}
        return self.places.git(list(dict.fromkeys([clone, folder])), request)

    def _commit(self, commit: str) -> str:
        """An id the runner sends: a commit of the server, or nothing is sent."""
        if not _HEX.fullmatch(commit) or not self.on_server(commit):
            raise Refused('A commit that the server does not have is not sent to the session side.')
        return commit

    # Verbs that change the session side: a refusal when the place does not do them.

    def clone(self, folder: Path, url: str) -> None:
        """Makes the project's clone in `folder` from the server, as the session user."""
        code, _ = self._ask('clone', folder, folder, {'url': url})
        if code:
            raise Refused('The session side did not clone the project from the server.')

    def fetch(self, clone: Path) -> None:
        """Fetches the server's branches into the clone, as the session user."""
        code, _ = self._ask('fetch', clone, clone)
        if code:
            raise Refused('The session side did not fetch the project from the server.')

    def add_worktree(self, clone: Path, folder: Path, branch: str, base: str) -> None:
        """Makes a worktree of the clone in `folder`, on a new branch that starts at the commit `base`."""
        if not _BRANCH.fullmatch(branch):
            raise Refused('A branch name that is not one is not made into a worktree.')
        code, _ = self._ask('worktree add', clone, folder, {'branch': branch, 'base': self._commit(base)})
        if code:
            raise Refused(f'The session side did not make a worktree for {branch}.')

    def remove_worktree(self, clone: Path, folder: Path) -> None:
        """Removes the worktree in `folder`; git refuses it when work in it is not committed."""
        code, _ = self._ask('worktree remove', clone, folder)
        if code:
            raise Refused(f'The session side did not remove {folder}.')

    def prune(self, clone: Path) -> None:
        """Drops the clone's records of worktrees whose folders are gone."""
        code, _ = self._ask('worktree prune', clone, clone)
        if code:
            raise Refused('The session side did not prune its worktrees.')

    def checkout(self, clone: Path, folder: Path, commit: str) -> None:
        """Moves the worktree in `folder` to `commit`, detached: its branch does not move."""
        code, _ = self._ask('checkout --detach', clone, folder, {'commit': self._commit(commit)})
        if code:
            raise Refused(f'The session side did not check out a commit in {folder}.')

    # Looks: what the place answers, or None when the answer is not known (its shape, its status).

    def status(self, clone: Path, folder: Path) -> list[str] | None:
        """The names of the files that differ from HEAD in the worktree, or None when not known."""
        code, text = self._ask('status', clone, folder)
        return None if code else _status(text)

    def head(self, clone: Path, folder: Path) -> str | None:
        """The commit HEAD of the worktree is at, or None when not known."""
        code, text = self._ask('rev-parse HEAD', clone, folder)
        return None if code else _one_id(text)

    def branch(self, clone: Path, folder: Path) -> str | None:
        """The branch the worktree is on; '' when it is on none."""
        code, text = self._ask('branch --show-current', clone, folder)
        if code:
            return None
        if text in ('', '\n'):  # on no branch: git prints nothing at all, or an empty line
            return ''
        name = text[:-1] if text.endswith('\n') else ''
        return name if _BRANCH.fullmatch(name) else None

    def counts(self, clone: Path, folder: Path, tip: str) -> tuple[int, int] | None:
        """How many commits the tip has that HEAD has not, and how many HEAD has that the tip has not."""
        code, text = self._ask('rev-list --left-right --count', clone, folder, {'tip': self._commit(tip)})
        found = None if code else _COUNTS.fullmatch(text)
        return None if found is None else (int(found.group(1)), int(found.group(2)))

    def unpushed(self, clone: Path, folder: Path, tips: list[str]) -> list[str] | None:
        """The commits HEAD has that no tip of `tips` has: those are not on the server."""
        sent = {'tips': [self._commit(tip) for tip in tips]}
        code, text = self._ask('rev-list HEAD --not', clone, folder, sent)
        return None if code else _ids(text)

    def changed(self, clone: Path, folder: Path, base: str) -> list[str] | None:
        """The names that differ between `base` and HEAD."""
        code, text = self._ask('diff --name-only -z', clone, folder, {'base': self._commit(base)})
        return None if code else _names(text)

    def merge_base(self, clone: Path, folder: Path, one: str, two: str) -> str | None:
        """The best common ancestor of two commits, or None when not known."""
        code, text = self._ask(
            'merge-base', clone, folder, {'one': self._commit(one), 'two': self._commit(two)}
        )
        return None if code else _one_id(text)

    def finished(self, clone: Path, folder: Path, tips: list[str]) -> bool:
        """Whether a worktree may be removed: nothing changed in it, and each commit it has is on the server.
        An answer that is not known counts as changed and unpushed, so the folder is kept."""
        status = self.status(clone, folder)
        if status is None or status:
            return False
        left = self.unpushed(clone, folder, tips)
        return left == []

    def pushable(self, clone: Path, folder: Path, branch: str) -> bool | None:
        """Whether git would push the branch to the server: a dry run, which sends nothing."""
        if not _BRANCH.fullmatch(branch):
            return None
        code, text = self._ask('push --dry-run', clone, folder, {'branch': branch})
        if code:
            return False
        return True if text == '' else None
