"""Puts reviewed branches on main: each is merged onto the newest main, checked, and pushed (KAI-323).

`make land BRANCHES="story/a"`, or the names in KAIROS_BRANCHES (separated by spaces or commas). The branches
land one after another, each on its own: the run ends with a failure at the first that does not land, and
what landed before it stays.

For each branch, in a folder of its own that git makes at the newest origin/main and removes after:
- a branch that origin/main holds already is skipped, and named;
- the merge onto origin/main must go through without a clash, and `make check` must pass on the result;
- when origin/main moved meanwhile, the merge and the check are made again, ATTEMPTS times at most;
- the commit that was checked is pushed to main, as it is, and only if main is still the one it was merged
  onto.

Nothing else changes: the folder that runs this keeps its branch, its files and its commit, and no install is
run. Where KAIROS_RESULT names a file, `retry` is written there when the cause lies outside the branch (origin
out of reach, or main moving at every try), so whoever started this can start it again. The check runs without
KAIROS_RESULT and the other names the runner hands a command, so only this script speaks for the landing.

Standard library only, as scripts/install.py. Nothing here reads a key or a sign-in.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = 'refs/remotes/origin/main'
ATTEMPTS = 3  # the merge and the check are made again when main moved, at most this many times
# What the runner hands the command that runs this. The check does not get them: it never speaks for the
# landing, as by a `retry` in KAIROS_RESULT (KAI-358).
COMMAND_NAMES = ('KAIROS_RESULT', 'KAIROS_BRANCHES', 'KAIROS_TICKETS', 'KAIROS_COMMIT', 'KAIROS_TO')


class Stop(Exception):
    """Said to the owner as it is, and the run ends with it. `retry`: the cause lies outside the branch."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        """Keeps the sentence, and whether a retry is due."""
        super().__init__(message)
        self.retry = retry


def main(argv: list[str]) -> None:
    """Lands the branches named in `argv`, or else in KAIROS_BRANCHES. Ends with a failure at the first that
    does not land."""
    names = _names(argv or [os.environ.get('KAIROS_BRANCHES', '')])
    try:
        if not names:
            raise Stop('Name the branch to land: make land BRANCHES="story/a", or set KAIROS_BRANCHES.')
        for name in names:
            land(name)
    except Stop as stop:
        print(stop, file=sys.stderr)
        if stop.retry and os.environ.get('KAIROS_RESULT'):
            Path(os.environ['KAIROS_RESULT']).write_text('retry')
        sys.exit(1)


def land(branch: str) -> None:
    """Puts one branch on main: merged, checked, pushed. Nothing lands unless all of that holds."""
    if branch.startswith('-'):
        raise Stop(f'{branch} is not a branch name, so nothing landed.')
    _fetch()
    ref = f'refs/remotes/origin/{branch}'
    if _git('rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}').returncode:
        raise Stop(f'There is no branch {branch} on origin: push it, then land it. Nothing landed.')
    if _is_ancestor(ref, MAIN):
        print(f'{branch} is on main already: skipped.')
        return
    for _ in range(ATTEMPTS):
        base = _sha(MAIN)
        checked = _merge_and_check(branch, ref, base)
        _fetch()
        if _sha(MAIN) != base:
            print(f'main moved during the check of {branch}: merging and checking again.')
            continue
        if _push(checked, base):
            print(f'Landed {branch} on main as {checked[:7]}: the commit that was checked.')
            return
        print(f'main moved before the push of {branch}: merging and checking again.')
    raise Stop(f'main moved at each of {ATTEMPTS} tries, so nothing landed. Land {branch} again.', retry=True)


def _merge_and_check(branch: str, ref: str, base: str) -> str:
    """Merges the branch onto `base` in a folder of its own, runs make check there, and returns the commit
    that was checked. The folder is removed afterwards, whatever happened."""
    folder = Path(tempfile.mkdtemp(prefix='kairos-land-'))
    try:
        added = _git('worktree', 'add', '--detach', str(folder), base)
        if added.returncode:
            raise Stop(f'Could not make a folder for the check, so nothing landed: {added.stderr.strip()}')
        _merge(branch, ref, folder)
        without = {name: value for name, value in os.environ.items() if name not in COMMAND_NAMES}
        if subprocess.run(['make', 'check'], cwd=folder, env=without, check=False).returncode:
            raise Stop(
                f'make check fails on {branch} merged onto main, so nothing landed. Fix it on {branch}, '
                'then land it again.'
            )
        return _git('rev-parse', 'HEAD', cwd=folder).stdout.strip()
    finally:
        _remove(folder)


def _merge(branch: str, ref: str, folder: Path) -> None:
    """Merges the branch into the checkout in `folder`. A clash is said by its files, and is left unmerged."""
    done = _git('merge', '--no-ff', '--no-edit', '-m', f'Land {branch}', ref, cwd=folder)
    if not done.returncode:
        return
    clashed = _git('diff', '--name-only', '--diff-filter=U', cwd=folder).stdout.split()
    _git('merge', '--abort', cwd=folder)
    if clashed:
        raise Stop(
            f'{branch} clashes with main in {", ".join(clashed)}, so nothing landed. Merge main into '
            f'{branch} by hand, then land it again.'
        )
    raise Stop(
        f'{branch} does not merge onto main, so nothing landed: {(done.stderr or done.stdout).strip()}'
    )


def _push(checked: str, base: str) -> bool:
    """Pushes the checked commit to main. False when main moved meanwhile, so the caller merges and checks
    again. A push refused for any other reason ends the run."""
    done = _git('push', 'origin', f'{checked}:refs/heads/main')
    if not done.returncode:
        return True
    if 'rejected' not in done.stderr:
        raise Stop(
            f'The push to origin did not go through, so nothing landed: {done.stderr.strip()}', retry=True
        )
    _fetch()
    if _sha(MAIN) != base:
        return False
    print(done.stderr.strip(), file=sys.stderr)
    raise Stop('origin refused the push to main, so nothing landed. The reason is above.')


def _fetch() -> None:
    done = _git('fetch', 'origin')
    if done.returncode:
        raise Stop(f'Could not fetch from origin, so nothing landed: {done.stderr.strip()}', retry=True)


def _is_ancestor(commit: str, of: str) -> bool:
    return _git('merge-base', '--is-ancestor', commit, of).returncode == 0


def _sha(ref: str) -> str:
    return _git('rev-parse', ref).stdout.strip()


def _remove(folder: Path) -> None:
    """Removes the folder of the check, and its record in the checkout that runs this."""
    _git('worktree', 'remove', '--force', str(folder))
    shutil.rmtree(folder, ignore_errors=True)
    _git('worktree', 'prune')


def _names(given: list[str]) -> list[str]:
    return [name for text in given for name in re.split(r'[\s,]+', text) if name]


def _git(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True, check=False)


if __name__ == '__main__':
    main(sys.argv[1:])
