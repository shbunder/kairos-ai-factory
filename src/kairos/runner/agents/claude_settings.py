"""Whether a commit may go to Claude's cloud with the Claude settings it has (KAI-368).

The cloud loads the settings of the repository, and the commands they name as hooks run there by themselves.
The owner accepts them on the project's main branch. So a commit goes there only when its settings, and every
file its hooks use, are as main has them.

A hook is a shell command, and may start another file, which may start another. They are followed as far as
they can be told: a small part of the shell, with programs that start nothing themselves (HARMLESS). Anything
outside that is refused, never guessed: a new thing in the settings, `make`, a script in another language,
a path put together while it runs, the whole project folder given to a program that may read it,
a file named through a link, a search through folders, a value given to a program that reads, the output
of a command put into another. This finds a change that nobody meant to run unseen. It is no wall against
settings on main that mean to hide what they start: those the owner accepted.
"""

import json
import re
from collections.abc import Callable, Iterator
from pathlib import PurePosixPath
from typing import Any

SETTINGS = re.compile(r'\.claude/settings[^/]*\.json')  # what Claude Code reads from a repository (KAI-213)
# Keys of the settings that start nothing. Any other, such as `env`, `statusLine` or `enabledPlugins`, may.
STARTS_NOTHING = {
    '$schema', 'alwaysThinkingEnabled', 'attribution', 'cleanupPeriodDays', 'disableAllHooks', 'effortLevel',
    'hooks', 'includeCoAuthoredBy', 'includeGitInstructions', 'language', 'model', 'permissions',
    'respectGitignore',
}  # fmt: skip
# What a hook may say beside its command without starting something else.
OF_A_HOOK = {'type', 'command', 'timeout', 'statusMessage', 'async', 'once', 'if', 'onFailure'}
# Programs and words of the shell that start no other program, whatever they are given.
HARMLESS = {
    ':', '[', 'basename', 'break', 'cat', 'continue', 'cut', 'date', 'dirname', 'echo', 'exit', 'false',
    'for', 'grep', 'head', 'jq', 'local', 'mkdir', 'printf', 'pwd', 'read', 'return', 'rm', 'set', 'shift',
    'sleep', 'tail', 'test', 'touch', 'tr', 'true', 'uniq', 'wc',
}  # fmt: skip
BEFORE_A_COMMAND = {'if', 'then', 'elif', 'else', 'while', 'until', 'do', 'done', 'fi', '!', '{', '}'}
RUNS_A_FILE = {'sh', 'bash', '.', 'source'}
SHELL = re.compile(r'#!\s*(/usr/bin/env |/usr/bin/|/bin/)(ba|da)?sh( -[eux]+)?\s*')
PROJECT = re.compile(r'\$(CLAUDE_PROJECT_DIR\b|\{CLAUDE_PROJECT_DIR\})/')
WHOLE = re.compile(r'\$(CLAUDE_PROJECT_DIR|\{CLAUDE_PROJECT_DIR\})')
# Programs that may be given the whole project folder: they read none of its files. `jq .` is no folder.
LOOK_AT_A_FOLDER = {'[', 'test', 'echo', 'printf', 'dirname', 'basename', 'mkdir', 'touch'}
# Programs that may be given a value whose words are not known before the hook runs: they read no file.
TAKE_A_VALUE = {*LOOK_AT_A_FOLDER, ':', 'exit', 'return', 'shift', 'sleep', 'for', 'true', 'false'}
# Options of grep that do not make it search through folders. Any other long one may, also shortened.
GREP_LONG = {
    '--', '--basic-regexp', '--count', '--extended-regexp', '--files-with-matches', '--fixed-strings',
    '--ignore-case', '--invert-match', '--line-regexp', '--no-messages', '--only-matching', '--perl-regexp',
    '--quiet', '--silent', '--word-regexp',
}  # fmt: skip
GIVEN = re.compile(r'(\w+)=(.*)', re.DOTALL)
# One piece of a shell text. What does not fit, such as a backtick, a `$(` between quotes, a wildcard or a
# text that follows (`<<`), cannot be told. A `#` in the middle of a word begins no comment.
VALUE = r'\$(?:\{\w++\}|\w++|[?#@!*$-])'  # `++`: a text that does not fit is found so at once
PIECE = re.compile(
    r'(?P<space>[ \t]+|\\\n|(?<![^\s;&|()])\#[^\n]*)'
    r'|(?P<to>>>|>&?|<(?!<)&?)'
    r'|(?P<mark>\$\(|[;&|()\n])'
    rf"""|(?P<word>(?:{VALUE}|\\[^\n]|'[^']*'|"(?:[^"\\`$]|\\.|{VALUE}|\$(?=["\s|)]))*"|[\w./:=,@%+\#^-])+"""
    r'|\[\[?(?=\s)|\]\]?(?=[\s;&|)]|$)|[!{}](?=[\s;&|)]|$))',
    re.DOTALL,
)

Git = Callable[..., str]


class Untold(Exception):
    """Which files a hook uses cannot be told, and why."""


def why_not(git: Git, main: str, base: str) -> str:
    """Why HEAD may not go to the cloud with its Claude settings; '' when it may. `main`: the commit of the
    project's branch `base`, as the runner fetched it; '' when that is not known. `git` runs git there."""
    here = _entries(git, 'HEAD')
    if here.get('.claude', '') not in ('', 'tree'):
        return _refusal('.claude is no folder here, so its settings cannot be read')
    settings = [path for path in here if SETTINGS.fullmatch(path)]
    if not main:
        return _refusal(f'they cannot be compared with {base}, which could not be read') if settings else ''
    if changed := sorted(path for path in _changed(git, main) if SETTINGS.fullmatch(path)):
        return _refusal(f'{", ".join(changed)} is not as {base} has it')
    hooks = _Hooks(git, base, here, _changed(git, main))
    for path in settings:
        try:
            hooks.settings(path)
        except Untold as why:
            return _refusal(f'{path}: {why}')
    return ''


def _refusal(why: str) -> str:
    return (
        "The Claude settings of this branch keep it out of Claude's cloud, which would load them and run"
        f' their hooks: {why}.'
    )


def _entries(git: Git, commit: str) -> dict[str, str]:
    """Each path of the commit, folders too: `file`, `link`, `tree`, or `commit` for a submodule."""
    out = {}
    for line in filter(None, git('ls-tree', '-r', '-t', '-z', commit).split('\0')):
        about, path = line.split('\t', 1)
        mode, kind, _ = about.split()
        out[path] = 'link' if mode == '120000' else 'file' if kind == 'blob' else kind
    return out


def _changed(git: Git, main: str) -> list[str]:
    """Each file that is added, changed or gone in HEAD, against main."""
    said = git('diff-tree', '-r', '-z', '--no-renames', '--name-only', main, 'HEAD')
    return [path for path in said.split('\0') if path]


class _Hooks:
    def __init__(self, git: Git, base: str, here: dict[str, str], changed: list[str]) -> None:
        self.git, self.base, self.here = git, base, here
        # A link may lead to a file that did change, so it counts as one, and so does a file under it.
        self.links = [path for path, kind in here.items() if kind == 'link']
        self.other = [*changed, *self.links]
        self.read: set[str] = set()

    def settings(self, path: str) -> None:
        if self.here[path] != 'file':
            raise Untold('it is a link')
        try:
            told = json.loads(self.git('cat-file', 'blob', f'HEAD:{path}'))
            commands = list(_commands(told))
        except (ValueError, TypeError, AttributeError, KeyError):
            raise Untold('it cannot be read as settings') from None
        for command in commands:
            self.shell(command, f'the hook `{command[:200]}`')

    def shell(self, text: str, where: str) -> None:
        """Follows a shell text: each command in it starts nothing of the repository, or a file as on main."""
        pieces = list(_pieces(text, where))
        # A function counts from where it is defined: before that, its name is a program of the machine.
        own: set[str] = set()
        begins, runs, after = True, False, False  # a command begins; the next word is a file it runs; `>`
        command = ''  # the first word of the command this word belongs to
        for at, (kind, word) in enumerate(pieces):
            if kind == 'word' and [mark for _, mark in pieces[at + 1 : at + 3]] == ['(', ')']:
                own.add(word)
            if kind == 'mark':
                if runs:
                    raise Untold(f'{where} starts a shell, and what that reads cannot be told')
                begins = True
            elif kind == 'to':
                after = True
            else:
                command, given_to = _given_to(word, begins and not after and not runs, command)
                self._reads(word, where, given_to, own)
                self._same(word, where, given_to)
                if after:
                    after = False
                elif runs:
                    self._file(word, where)
                    runs = False
                elif begins:
                    begins, runs = self._command(word, where, own)
        if runs:
            raise Untold(f'{where} starts a shell, and what that reads cannot be told')

    def _command(self, word: str, where: str, own: set[str]) -> tuple[bool, bool]:
        """The first word of a command: whether the next one is a first word too, and whether it is a file
        that this one runs."""
        given = GIVEN.fullmatch(word)
        if word in BEFORE_A_COMMAND:
            return True, False
        # A name in capitals may be one that programs look at, as PATH and BASH_ENV are.
        if given and given[1] == given[1].lower():
            return True, False
        if word in RUNS_A_FILE:
            return False, True
        if word not in HARMLESS and word not in own:
            self._file(word, where)
        return False, False

    def _file(self, word: str, where: str) -> None:
        """A file that a hook runs. Its name must begin at the project's folder: a hook runs in the folder the
        session is in then, where another file can have the same name."""
        plain = _bare(word)
        path = PROJECT.sub('', plain, count=1) if PROJECT.match(plain) else ''
        if self.here.get(path) != 'file':
            raise Untold(
                f'{where} starts {word[:200]}, and which files that uses cannot be told. Only shell scripts'
                ' of the repository, named from "$CLAUDE_PROJECT_DIR"/, can be followed'
            )
        if path in self.read:
            return
        self.read.add(path)
        text = self.git('cat-file', 'blob', f'HEAD:{path}')
        if text.startswith('#!') and not SHELL.fullmatch(text.splitlines()[0]):
            raise Untold(f'{path}, which a hook starts, is no shell script, so what it uses cannot be told')
        self.shell(text, path)

    def _reads(self, word: str, where: str, command: str | None, own: set[str]) -> None:
        """What a program that reads files is given must be known before the hook runs: a value may be any
        file, or an option such as -r. And grep must not search through folders, whatever folder it names or
        leaves out: with none named it searches the one it runs in."""
        if command in (None, '=') or command in TAKE_A_VALUE or command in own:
            return
        if _holds_a_value(word):
            raise Untold(f'{where} gives {word[:200]} to {command}, and what that is cannot be told')
        plain = _bare(word)
        if command == 'grep' and (
            re.match(r'-[^-]*[rRd]', plain)
            or 'recurse' in plain
            or (plain.startswith('--') and plain.partition('=')[0] not in GREP_LONG | {'--regexp', '--file'})
        ):
            raise Untold(
                f'{where} gives grep {word[:200]}, which may search the whole folder, so any file of it may'
                ' be used, and which cannot be told'
            )

    def _same(self, word: str, where: str, command: str | None) -> None:
        """Nothing this word may name is other than on main. A hook runs in any folder, so a name counts for
        each path that has it, whole or in part. `command`: the program the word is given to; None when the
        word is that program."""
        # Words for a person or a program, such as those of jq: no name to follow, but maybe one to compare.
        loose = word.startswith("'") and re.search(r'\s', word)
        plain = _bare(word)
        for name in filter(None, {plain, plain.partition('=')[2]}):
            project = PROJECT.match(name) or WHOLE.fullmatch(name)
            rest = PROJECT.sub('', name, count=1) if PROJECT.match(name) else '' if project else name
            if not loose and '/' in name and '$' in rest and not re.search(r'\s', rest):
                raise Untold(f'{where} puts the name {word[:200]} together while it runs')
            path = str(PurePosixPath(rest)).strip('/')
            if not loose and '..' in PurePosixPath(rest).parts:
                raise Untold(f'{where} names {word[:200]}, which cannot be followed')
            if path in ('', '.'):
                looks = command in LOOK_AT_A_FOLDER or (command == 'jq' and not project)
                if command is not None and not looks:
                    raise Untold(
                        f'{where} gives {word[:200]}, the whole folder, so any file of it may be used'
                    )
                continue
            for other in self.other:
                if f'/{path}/' in f'/{other}/':
                    raise Untold(f'{where} uses {other}, which is a link or not as {self.base} has it')
            parts = path.split('/')
            for link in self.links:
                if any(f'/{link}/'.endswith(f'/{"/".join(parts[:end])}/') for end in range(1, len(parts))):
                    raise Untold(f'{where} uses {link}, which is a link')


def _given_to(word: str, first: bool, command: str) -> tuple[str, str | None]:
    """The first word of the command a word belongs to, and the program the word is given to: None when the
    word is that program."""
    if GIVEN.fullmatch(word):
        return command, '='  # a name such as x=.: what uses it is not known yet
    if first:
        return (command if word in BEFORE_A_COMMAND else word), None
    return command, command


def _holds_a_value(word: str) -> bool:
    """Whether the word holds a value of the shell, other than the project's folder at its start."""
    plain = re.sub(r'\\.|\'[^\']*\'|"', '', word, flags=re.DOTALL)
    return '$' in re.sub(r'^\$(CLAUDE_PROJECT_DIR\b|\{CLAUDE_PROJECT_DIR\})', '', plain, count=1)


def _commands(settings: Any) -> Iterator[str]:
    """The commands of the hooks in a settings file. Refused when it holds more that may start something."""
    if more := sorted(set(settings) - STARTS_NOTHING):
        raise Untold(f'it has `{more[0]}`, and what that starts cannot be told')
    for groups in settings.get('hooks', {}).values():
        for group in groups:
            for hook in group['hooks']:
                if hook['type'] == 'prompt':  # a question to the model: it starts nothing
                    continue
                if hook['type'] != 'command' or set(hook) - OF_A_HOOK:
                    raise Untold(f'which files the hook {json.dumps(hook)[:200]} uses cannot be told')
                yield str(hook['command'])


def _pieces(text: str, where: str) -> Iterator[tuple[str, str]]:
    at, given = 0, -1  # `given`: where a word such as x= ends, whose value may be what a command says
    while at < len(text):
        found = PIECE.match(text, at)
        if not found:
            line = text[at:].splitlines()[0][:80]
            raise Untold(f'which files {where} uses cannot be told from `{line}`')
        if found[0] == '$(' and found.start() != given:
            raise Untold(f'{where} puts what a command says into another, and what that is cannot be told')
        if found.lastgroup == 'word' and GIVEN.fullmatch(found[0]) and found[0].endswith('='):
            given = found.end()
        at = found.end()
        if found.lastgroup != 'space':
            yield str(found.lastgroup), found[0]


def _bare(word: str) -> str:
    """The word without its quotes."""
    return re.sub(r'\\(.)|["\']', lambda m: m[1] or '', word, flags=re.DOTALL)
