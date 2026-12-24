"""Files git does not know, such as a local settings file, that the owner has copied into each new folder of a
ticket. Only `runner.toml` on the machine says which files, and from which folder: nothing of it is taken from
the hub, a project or a session. The contents go nowhere but into the folder: no message here holds them.
`Workspaces.bring` does the copying."""

import os
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from kairos.address import repo_key
from kairos.errors import Refused


@dataclass(frozen=True)
class Copy:
    """What is copied for one repository. `source`: a folder on this machine. `files`: paths in the
    repository, which are also the paths in `source`."""

    source: Path
    files: tuple[str, ...]


def read(told: Mapping[str, Any]) -> dict[str, Copy]:
    """The [copy] part of runner.toml, by the short form of each repository's address."""
    out = {}
    for repo, one in told.items():
        if not repo or repo_key(repo) != repo.lower() or re.search(r'[*?\[]', repo):
            raise Refused(
                'each heading under `copy` names one repository in its short form, between quotes, like '
                '[copy."github.com/me/thing"].'
            )
        if type(one) is not dict or set(one) != {'from', 'files'}:
            raise Refused('each repository under `copy` has two lines, `from` and `files`, and no other.')
        source, files = one['from'], one['files']
        if type(source) is not str or not source.startswith(('/', '~/')):
            raise Refused('`from` under `copy` must be a whole path, like "~/kairos-files/thing".')
        if type(files) is not list or any(type(file) is not str for file in files):
            raise Refused('`files` under `copy` must be a list of paths, like files = [".env"].')
        out[repo.lower()] = Copy(Path(source).expanduser(), tuple(_a_path(file) for file in files))
    return out


def _a_path(text: str) -> str:
    path = PurePosixPath(text)
    if not text.isprintable() or path.is_absolute() or not path.parts or '..' in path.parts:
        raise Refused(
            'a path in `files` under `copy` leads outside the repository, or is no path: write it from the '
            'top of the repository, like "config/local.toml".'
        )
    if any(part.casefold() == '.git' for part in path.parts) or path.parts[0].casefold() == '.claude':
        raise Refused(
            'a path in `files` under `copy` is in .git or .claude: nothing is copied there, as no session '
            'starts in a folder whose .claude differs from the main branch.'
        )
    return str(path)


def places(copy: Copy, folder: Path) -> dict[str, tuple[Path, Path]]:
    """Of each file, by its path: where it is copied from, and to, every link on the way followed.
    Refused when one of them is outside the named folder or outside `folder`."""
    source, top = copy.source.resolve(), folder.resolve()
    out = {}
    for file in copy.files:
        there = (source / file).resolve()
        here = (top / file).parent.resolve() / PurePosixPath(file).name
        if not there.is_relative_to(source):
            raise _outside(file, 'the folder it is copied from')
        if not here.is_relative_to(top):
            raise _outside(file, "the repository's folder")
        out[file] = there, here
    return out


def _outside(file: str, where: str) -> Refused:
    return Refused(
        f'`{file}`, which runner.toml on this machine lists under `copy`, leads outside {where} through a '
        'link, so nothing is copied and no session starts here. Take that link away, or take the file off '
        'the list, then start again.',
        why='setting',
    )


def pattern(path: str) -> str:
    """The line of an ignore file that names exactly this path, from the top of the repository."""
    return '/' + re.sub(r'([\\*?\[ ])', r'\\\1', path)


def put(there: Path, here: Path) -> None:
    """Copies one file, with who may read it. Never over what is there, and never half of one."""
    with there.open('rb') as source:
        here.parent.mkdir(parents=True, exist_ok=True)
        made = os.open(here, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(made, 'wb') as target:
                shutil.copyfileobj(source, target)
                os.fchmod(target.fileno(), os.fstat(source.fileno()).st_mode & 0o777)
        except OSError:
            here.unlink(missing_ok=True)
            raise
