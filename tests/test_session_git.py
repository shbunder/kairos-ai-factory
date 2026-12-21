"""The session side's git (KAI-259, design/session-git): a place makes the project's clone from the server
and a worktree in it, looks at them and removes the worktree, as the session user, by the fixed verbs of
slot_git.py.

Tested with the stand-in in this user (a scope of systemd for each call) and with a made-up server, a bare
repository in the test's folder. Nothing here reaches a real server or a second user.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from test_session_places import FakeCtl, place_listens

from kairos.errors import Refused
from kairos.runner import run as run_mod
from kairos.runner import slot, slot_git, slots
from kairos.runner.agents.claude_code import ClaudeCode
from kairos.runner.config import Config
from kairos.runner.run import Runner
from kairos.runner.session_git import Side

IDENTITY = {
    'GIT_AUTHOR_NAME': 'T',
    'GIT_AUTHOR_EMAIL': 't@x',
    'GIT_COMMITTER_NAME': 'T',
    'GIT_COMMITTER_EMAIL': 't@x',
}


def git(cwd: Path | None, *words: str) -> str:
    done = subprocess.run(
        ['git', *words], cwd=cwd, capture_output=True, text=True, check=True, env={**os.environ, **IDENTITY}
    )
    return done.stdout.strip()


@pytest.fixture
def sockets() -> Iterator[Path]:
    folder = Path(tempfile.mkdtemp(prefix='kg-', dir='/tmp'))  # short enough for a socket's path
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def server(tmp_path: Path) -> Path:
    """A made-up server: main with two commits, and a branch story/x with one more on top of main."""
    work = tmp_path / 'made'
    work.mkdir()
    git(work, 'init', '-q', '-b', 'main')
    (work / 'a').write_text('one\n')
    git(work, 'add', 'a')
    git(work, 'commit', '-q', '-m', 'one')
    (work / 'a').write_text('two\n')
    git(work, 'commit', '-q', '-am', 'two')
    git(work, 'checkout', '-q', '-b', 'story/x')
    (work / 'b').write_text('b\n')
    git(work, 'add', 'b')
    git(work, 'commit', '-q', '-m', 'three')
    bare = tmp_path / 'server.git'
    git(None, 'clone', '-q', '--bare', str(work), str(bare))
    git(
        None, '--git-dir', str(bare), 'symbolic-ref', 'HEAD', 'refs/heads/main'
    )  # as a server's default branch
    return bare


def tip(server: Path, branch: str) -> str:
    return git(None, '--git-dir', str(server), 'rev-parse', branch)


def on_server(server: Path) -> Callable[[str], bool]:
    """What the runner asks of its own git on its clone of the project: is the commit there."""

    def there(commit: str) -> bool:
        return (
            subprocess.run(
                ['git', '--git-dir', str(server), 'cat-file', '-e', commit + '^{commit}'], capture_output=True
            ).returncode
            == 0
        )

    return there


class Recording:
    """A place as the runner sees it: every request is written down, and each answer is given by `answer`."""

    def __init__(self, answer: tuple[int, str] = (0, '')) -> None:
        self.answer = answer
        self.requests: list[dict[str, Any]] = []

    def git(self, listed: list[Path], request: dict[str, Any]) -> tuple[int, str]:
        self.requests.append(request)
        return self.answer


@pytest.fixture
def side(server: Path) -> Side:
    return Side(slots.Stand(), on_server(server))


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    """The session side of a project, in the test's folder: the clone, and a worktree for story/x."""
    project = tmp_path / 'session' / 'thing'
    project.mkdir(parents=True)
    return project / 'clone', project / 'work' / 'story--x'


def test_the_place_makes_a_clone_of_the_server_and_marks_it(
    side: Side, server: Path, folders: tuple[Path, Path]
) -> None:
    clone, _ = folders
    side.clone(clone, str(server))
    assert (clone / '.git' / 'kairos-clone').is_file()
    assert git(clone, 'config', 'remote.origin.url') == str(server)
    assert git(clone, '--git-dir', str(clone / '.git'), 'rev-parse', 'refs/remotes/origin/story/x') == tip(
        server, 'story/x'
    )


def test_a_clone_that_the_server_refuses_is_said_and_no_mark_is_left(
    side: Side, tmp_path: Path, folders: tuple[Path, Path]
) -> None:
    clone, _ = folders
    with pytest.raises(Refused, match='did not clone'):
        side.clone(clone, str(tmp_path / 'nowhere.git'))
    assert not (clone / '.git' / 'kairos-clone').exists()


def test_a_worktree_for_a_branch_answers_what_the_document_lists(
    side: Side, server: Path, folders: tuple[Path, Path]
) -> None:
    clone, wt = folders
    side.clone(clone, str(server))
    side.fetch(clone)
    main, story = tip(server, 'main'), tip(server, 'story/x')
    side.add_worktree(clone, wt, 'story/x', story)
    assert side.head(clone, wt) == story
    assert side.branch(clone, wt) == 'story/x'
    assert side.status(clone, wt) == []
    assert side.counts(clone, wt, story) == (0, 0)
    assert side.unpushed(clone, wt, [story]) == []
    assert side.changed(clone, wt, main) == ['b']  # story/x adds b to main
    assert side.merge_base(clone, wt, main, story) == main
    assert side.pushable(clone, wt, 'story/x') is True
    side.checkout(clone, wt, main)
    assert side.branch(clone, wt) == ''  # on no branch now
    assert side.head(clone, wt) == main


def test_a_dirty_worktree_and_a_commit_not_pushed_are_seen(
    side: Side, server: Path, folders: tuple[Path, Path]
) -> None:
    clone, wt = folders
    side.clone(clone, str(server))
    story = tip(server, 'story/x')
    side.add_worktree(clone, wt, 'story/x', story)
    (wt / 'new.txt').write_text('x\n')
    assert side.status(clone, wt) == ['new.txt']
    git(wt, 'add', 'new.txt')
    git(wt, 'commit', '-q', '-m', 'four')
    head = side.head(clone, wt)
    assert head is not None and head != story
    assert side.counts(clone, wt, story) == (0, 1)
    assert side.unpushed(clone, wt, [story]) == [head]


def test_a_worktree_is_removed_by_the_place_and_its_folder_goes(
    side: Side, server: Path, folders: tuple[Path, Path]
) -> None:
    clone, wt = folders
    side.clone(clone, str(server))
    side.add_worktree(clone, wt, 'story/x', tip(server, 'story/x'))
    side.remove_worktree(clone, wt)
    assert not wt.exists()
    side.prune(clone)
    assert (
        git(clone, '--git-dir', str(clone / '.git'), 'worktree', 'list', '--porcelain').count('worktree ')
        == 1
    )


def test_a_commit_the_server_does_not_have_is_not_sent(server: Path, folders: tuple[Path, Path]) -> None:
    clone, wt = folders
    place = Recording()
    side = Side(place, on_server=lambda commit: False)  # type: ignore[arg-type]
    with pytest.raises(Refused, match='does not have'):
        side.add_worktree(clone, wt, 'story/x', 'a' * 40)
    with pytest.raises(Refused, match='does not have'):
        side.checkout(clone, wt, 'a' * 40)
    assert place.requests == []  # nothing is sent


def test_a_branch_name_that_is_not_one_is_not_sent(folders: tuple[Path, Path]) -> None:
    clone, wt = folders
    side = Side(Recording(), on_server=lambda commit: True)  # type: ignore[arg-type]
    for name in ('-x', 'a b', '../x'):
        with pytest.raises(Refused):
            side.add_worktree(clone, wt, name, 'a' * 40)


# The answers. Each is made by a place that says what it answered; the runner reads it by its shape.


def answered(text: str, code: int = 0) -> Side:
    return Side(Recording((code, text)), on_server=lambda commit: True)  # type: ignore[arg-type]


def test_an_answer_of_the_wrong_shape_is_not_known(folders: tuple[Path, Path]) -> None:
    clone, wt = folders
    hex40 = 'a' * 40
    cases = [
        (answered('M  a'), lambda s: s.status(clone, wt)),  # no NUL at its end
        (answered('Q  a\0'), lambda s: s.status(clone, wt)),  # a letter that git never writes
        (answered('M  a\0\0'), lambda s: s.status(clone, wt)),  # an empty name
        (answered('R  b\0'), lambda s: s.status(clone, wt)),  # a rename with no old name
        (answered('abc\n'), lambda s: s.head(clone, wt)),  # not an object id
        (answered(hex40 + '\n' + hex40 + '\n'), lambda s: s.head(clone, wt)),  # two of them
        (answered('a\tb\n'), lambda s: s.counts(clone, wt, hex40)),  # not integers
        (answered('1\t2'), lambda s: s.counts(clone, wt, hex40)),  # no newline
        (answered('bad name\n'), lambda s: s.branch(clone, wt)),  # not a branch
        (answered('a\nb\0'), lambda s: s.changed(clone, wt, hex40)),  # a control character in a name
        (answered('not-an-id\n'), lambda s: s.unpushed(clone, wt, [hex40])),
        (answered('zz\n'), lambda s: s.merge_base(clone, wt, hex40, hex40)),
        (answered('x', code=1), lambda s: s.status(clone, wt)),  # git failed: nothing is known
    ]
    for side, look in cases:
        assert look(side) is None


def test_a_folder_whose_answer_is_not_known_is_kept(folders: tuple[Path, Path]) -> None:
    clone, wt = folders
    hex40 = 'a' * 40
    assert answered('').finished(clone, wt, [hex40]) is True  # clean, and nothing unpushed
    assert answered('M  a').finished(clone, wt, [hex40]) is False  # the status is of the wrong shape: kept
    assert answered('x', code=1).finished(clone, wt, [hex40]) is False  # git failed: kept


def test_the_answers_of_the_right_shape_are_read(folders: tuple[Path, Path]) -> None:
    clone, wt = folders
    hex40 = 'a' * 40
    assert answered('M  a\0?? new\0').status(clone, wt) == ['a', 'new']
    assert answered('R  new\0old\0').status(clone, wt) == ['new', 'old']
    assert answered(hex40 + '\n').head(clone, wt) == hex40
    assert answered('5\t7\n').counts(clone, wt, hex40) == (5, 7)
    assert answered('story/x\n').branch(clone, wt) == 'story/x'
    assert answered('\n').branch(clone, wt) == ''  # on no branch, with an empty line
    assert answered('').branch(clone, wt) == ''  # or with no output at all, as git prints on a detached HEAD
    assert answered('a.txt\0b/c.txt\0').changed(clone, wt, hex40) == ['a.txt', 'b/c.txt']
    assert answered(hex40 + '\n').unpushed(clone, wt, [hex40]) == [hex40]
    assert answered('').unpushed(clone, wt, [hex40]) == []


# The slot's own checks, in-process: every refusal says a sentence and runs no git.


def ask(request: object, listed: list[Path]) -> tuple[int, str, str]:
    """The slot given one line, with `listed` as the folders the runner listed. (status, answer, errors)."""
    with tempfile.TemporaryDirectory(prefix='kairos-test-') as made:
        file = Path(made) / 'listed'
        file.write_text(''.join(f'{folder}\n' for folder in listed))
        out, err = io.StringIO(), io.StringIO()
        real_err = sys.stderr
        sys.stderr = err
        try:
            code = slot.serve(io.StringIO(json.dumps(request) + '\n'), out, file)
        finally:
            sys.stderr = real_err
        return code, out.getvalue(), err.getvalue()


def worktree_of(server: Path, folders: tuple[Path, Path]) -> tuple[Path, Path]:
    """A clone of the server, and a worktree of it for story/x, made by the place."""
    clone, wt = folders
    side = Side(slots.Stand(), on_server(server))
    side.clone(clone, str(server))
    side.add_worktree(clone, wt, 'story/x', tip(server, 'story/x'))
    return clone, wt


def clone_of(server: Path, folders: tuple[Path, Path]) -> Path:
    clone, _ = folders
    Side(slots.Stand(), on_server(server)).clone(clone, str(server))
    return clone


def test_the_slot_refuses_a_verb_it_does_not_have(server: Path, folders: tuple[Path, Path]) -> None:
    clone = clone_of(server, folders)
    for verb in ('push', 'config', 'reset --hard', '-c core.fsmonitor=x status', ''):
        code, said, err = ask({'verb': verb, 'clone': str(clone), 'folder': str(clone), 'args': {}}, [clone])
        assert (code, said) == (2, '')
        assert err.strip()


def test_the_slot_refuses_a_key_or_an_argument_it_does_not_take(
    server: Path, folders: tuple[Path, Path]
) -> None:
    """A worktree's status is answered; each variant that adds a key or an argument is refused instead."""
    clone, wt = worktree_of(server, folders)
    base = {'verb': 'status', 'clone': str(clone), 'folder': str(wt), 'args': {}}
    assert ask(base, [clone, wt])[0] == 0  # the control: the same request, as the verb takes it
    refused = [
        {**base, 'argv': ['git', 'status']},  # a command of the runner's own choosing
        {**base, 'option': '-c'},  # a key the request does not take
        {**base, 'args': {'options': ['--no-optional-locks']}},  # an argument the verb does not take
        {**base, 'args': []},
    ]
    for request in refused:
        code, said, _ = ask(request, [clone, wt])
        assert (code, said) == (2, ''), request


def test_the_slot_refuses_a_folder_the_runner_did_not_list(server: Path, folders: tuple[Path, Path]) -> None:
    """The same worktree request, answered when its folder is listed, refused when only the clone is."""
    clone, wt = worktree_of(server, folders)
    request = {'verb': 'status', 'clone': str(clone), 'folder': str(wt), 'args': {}}
    assert ask(request, [clone, wt])[0] == 0
    code, said, _ = ask(request, [clone])
    assert (code, said) == (2, '')


def test_a_folder_whose_git_the_slot_did_not_make_is_refused(tmp_path: Path) -> None:
    """A plain repository, made by someone else in a listed folder: no verb runs in it."""
    made = tmp_path / 'someone-elses'
    made.mkdir()
    git(made, 'init', '-q')
    code, said, err = ask({'verb': 'status', 'clone': str(made), 'folder': str(made), 'args': {}}, [made])
    assert (code, said) == (2, '')
    assert 'not made by the slot' in err


def test_a_worktree_whose_git_file_names_another_clone_is_refused(
    server: Path, folders: tuple[Path, Path], tmp_path: Path
) -> None:
    clone = clone_of(server, folders)
    other = tmp_path / 'other' / '.git' / 'worktrees' / 'zz'  # a real administration folder, of another clone
    other.mkdir(parents=True)
    fake = tmp_path / 'fake'
    fake.mkdir()
    (fake / '.git').write_text(f'gitdir: {other}\n')
    code, said, _ = ask(
        {'verb': 'status', 'clone': str(clone), 'folder': str(fake), 'args': {}}, [clone, fake]
    )
    assert (code, said) == (2, '')


def test_a_clone_verb_is_not_run_into_a_folder_that_is_there(
    server: Path, folders: tuple[Path, Path]
) -> None:
    clone = clone_of(server, folders)  # already there
    code, said, _ = ask(
        {'verb': 'clone', 'clone': str(clone), 'folder': str(clone), 'args': {'url': str(server)}}, [clone]
    )
    assert (code, said) == (2, '')


def test_an_address_or_a_commit_or_a_branch_that_is_an_option_or_not_an_id_is_refused(
    server: Path, folders: tuple[Path, Path]
) -> None:
    clone = clone_of(server, folders)
    _, wt = folders
    bad = [
        {
            'verb': 'clone',
            'clone': str(wt.parent / 'x'),
            'folder': str(wt.parent / 'x'),
            'args': {'url': '--upload-pack=sh'},
        },
        {'verb': 'checkout --detach', 'clone': str(clone), 'folder': str(clone), 'args': {'commit': 'HEAD'}},
        {
            'verb': 'worktree add',
            'clone': str(clone),
            'folder': str(wt),
            'args': {'branch': '-b', 'base': 'a' * 40},
        },
        {
            'verb': 'diff --name-only -z',
            'clone': str(clone),
            'folder': str(clone),
            'args': {'base': '--output=x'},
        },
    ]
    for request in bad:
        code, said, _ = ask(request, [clone, wt, wt.parent / 'x'])
        assert (code, said) == (2, '')


def test_a_commit_that_is_not_an_object_id_is_refused_in_a_real_worktree(
    server: Path, folders: tuple[Path, Path]
) -> None:
    """The commit check alone: in a worktree the slot does own, git would run each of these, so the check must
    refuse them there (in the clone, the worktree check would refuse first and hide a missing check)."""
    clone, wt = worktree_of(server, folders)
    bad = [
        {'verb': 'checkout --detach', 'clone': str(clone), 'folder': str(wt), 'args': {'commit': 'HEAD'}},
        {
            'verb': 'diff --name-only -z',
            'clone': str(clone),
            'folder': str(wt),
            'args': {'base': '--output=x'},
        },
    ]
    for request in bad:
        code, said, _ = ask(request, [clone, wt])
        assert (code, said) == (2, ''), request
    assert not (wt / 'x').exists()  # no git ran: the option that writes a file did not


def test_an_address_that_is_an_option_is_refused_where_its_parent_is_there(
    server: Path, folders: tuple[Path, Path]
) -> None:
    """The address check alone: the parent folder is there, so only the address can refuse the clone."""
    _, wt = folders
    wt.parent.mkdir(parents=True)
    target = wt.parent / 'x'
    code, said, _ = ask(
        {'verb': 'clone', 'clone': str(target), 'folder': str(target), 'args': {'url': '--upload-pack=sh'}},
        [target],
    )
    assert (code, said) == (2, '')
    assert not target.exists()


def test_a_folder_that_is_not_a_worktree_of_the_clone_is_refused_by_worktree_remove(
    server: Path, folders: tuple[Path, Path]
) -> None:
    """The remove's own check: a folder with a git folder of its own is refused by the slot, and kept. Without
    the check, git refuses it with its own status (1), and the answer is not a refusal."""
    clone = clone_of(server, folders)
    plain = clone.parent / 'plain'
    (plain / '.git').mkdir(parents=True)
    (plain / 'keep').write_text('mine\n')
    code, said, _ = ask(
        {'verb': 'worktree remove', 'clone': str(clone), 'folder': str(plain), 'args': {}}, [clone, plain]
    )
    assert (code, said) == (2, '')
    assert (plain / 'keep').is_file()


def test_the_time_limit_ends_the_whole_process_group(tmp_path: Path) -> None:
    """A command that starts a child and waits: when its time is over, the child is ended too. The child
    outlives the command's own wait, so a command left to end by itself would leave it running."""
    pidfile = tmp_path / 'pid'
    script = f'sleep 300 & echo $! > {pidfile}; sleep 30'
    plan = slot_git.Plan(tmp_path, ['-c', script])
    with pytest.raises(Refused, match='did not end'):
        slot_git.run_group(plan, dict(os.environ), wait=1, program='/bin/sh')
    child = int(pidfile.read_text())
    assert not _alive(child)


def _alive(pid: int) -> bool:
    try:
        state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except (FileNotFoundError, IndexError):
        return False
    return state not in ('Z', 'X')


def test_an_answer_over_its_limit_is_refused_and_given_to_nobody(
    server: Path, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = clone_of(server, folders)
    _, wt = folders
    Side(slots.Stand(), on_server(server)).add_worktree(clone, wt, 'story/x', tip(server, 'story/x'))
    (wt / 'one.txt').write_text('1\n')
    (wt / 'two.txt').write_text('2\n')
    monkeypatch.setattr(slot_git, 'LIMIT', 8)  # the answer, two lines of status, is longer
    code, said, err = ask({'verb': 'status', 'clone': str(clone), 'folder': str(wt), 'args': {}}, [clone, wt])
    assert (code, said) == (1, '')
    assert 'longer than the slot allows' in err


def test_a_command_that_git_fails_gives_no_answer(server: Path, folders: tuple[Path, Path]) -> None:
    clone = clone_of(server, folders)
    _, wt = folders
    Side(slots.Stand(), on_server(server)).add_worktree(clone, wt, 'story/x', tip(server, 'story/x'))
    code, said, _ = ask(
        {
            'verb': 'merge-base',
            'clone': str(clone),
            'folder': str(wt),
            'args': {'one': 'a' * 40, 'two': 'b' * 40},
        },
        [clone, wt],
    )
    assert (code, said) == (1, '')  # git ends with a failure: no answer, and nothing is said as one


def test_the_runner_runs_no_git_on_a_session_folder(
    server: Path, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every process the runner starts is written down with its folder. None of the runner's git runs on a
    folder of the session side; the place's git runs in its own process, as the session user, and is not one
    of these calls. The runner's git that is left is its check on its own clone of the server."""
    session = str(tmp_path / 'session')
    main, story = tip(server, 'main'), tip(server, 'story/x')
    calls: list[tuple[list[str], str]] = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def write_down(argv: Any, kwargs: dict[str, Any]) -> None:
        words = [str(word) for word in argv] if isinstance(argv, list) else [str(argv)]
        calls.append((words, str(kwargs.get('cwd') or '')))

    def run(argv: Any, *args: Any, **kwargs: Any) -> Any:
        write_down(argv, kwargs)
        return real_run(argv, *args, **kwargs)

    class Popen(real_popen):  # type: ignore[valid-type,misc]
        def __init__(self, argv: Any, *args: Any, **kwargs: Any) -> None:
            write_down(argv, kwargs)
            super().__init__(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, 'run', run)
    monkeypatch.setattr(subprocess, 'Popen', Popen)
    side = Side(slots.Stand(), on_server(server))
    clone, wt = folders
    side.clone(clone, str(server))
    side.fetch(clone)
    side.add_worktree(clone, wt, 'story/x', story)
    side.status(clone, wt)
    side.counts(clone, wt, story)
    side.changed(clone, wt, main)
    side.checkout(clone, wt, main)
    side.remove_worktree(clone, wt)
    side.prune(clone)
    assert calls, 'the calls of the runner are written down'
    for words, cwd in calls:
        assert session not in ' '.join(words) and session not in cwd, words
    git_calls = [words for words, _ in calls if Path(words[0]).name == 'git']
    assert git_calls, 'the runner checks each commit it sends on its server'
    assert all(str(server) in words for words in git_calls), git_calls


def test_a_unit_place_makes_the_clone_and_gives_the_answers_over_its_socket(
    server: Path, folders: tuple[Path, Path], sockets: Path, tmp_path: Path
) -> None:
    """A place of systemd's kind: its unit starts, and the slot takes the one connection that the runner makes
    to its socket for each call. The answers come back over the same connection."""
    clone, wt = folders
    lists = tmp_path / 'lists'
    ctl = FakeCtl()
    side = Side(slots.Units(lists=lists, sockets=sockets, places=1, ctl=ctl), on_server(server))
    listed = lists / '1' / 'listed'
    story = tip(server, 'story/x')

    def next_call() -> None:  # systemd's socket, for the next call: the unit's slot takes one connection
        place_listens(sockets / 'session-1.sock', listed, ctl, 'kairos-session-1.service')

    next_call()
    side.clone(clone, str(server))
    next_call()
    side.fetch(clone)
    next_call()
    side.add_worktree(clone, wt, 'story/x', story)
    next_call()
    assert side.head(clone, wt) == story
    next_call()
    assert side.status(clone, wt) == []
    next_call()
    side.remove_worktree(clone, wt)
    assert not wt.exists()
    assert ctl.started.count('kairos-session-1.service') == 6  # clone, fetch, add, head, status, remove


def test_a_unit_place_that_refuses_a_call_gives_nothing_known(
    server: Path, folders: tuple[Path, Path], sockets: Path, tmp_path: Path
) -> None:
    clone, wt = folders
    lists = tmp_path / 'lists'
    ctl = FakeCtl()
    side = Side(slots.Units(lists=lists, sockets=sockets, places=1, ctl=ctl), on_server(server))
    place_listens(sockets / 'session-1.sock', lists / '1' / 'listed', ctl, 'kairos-session-1.service')
    assert side.head(clone, wt) is None  # the folder is not a worktree of a clone the slot made: refused


def test_a_machine_with_a_session_user_says_it_is_not_ready_and_starts_nothing(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    runner = Runner(
        Config(**told, root=tmp_path / 'kairos', session_user='kairos-session'),
        known={'claude-code': ClaudeCode()},
        seats=slots.Units(places=3, ctl=FakeCtl()),
        group=os.getgid(),
    )
    with pytest.raises(Refused) as refused:
        runner._open({'session': 'one', 'agent': 'claude-code'})
    assert refused.value.said == run_mod.NOT_READY
    with pytest.raises(Refused) as looked:
        runner._look({'session': 'one'})
    assert looked.value.said == run_mod.NOT_READY
    assert runner.running == {}


def test_a_machine_without_a_session_user_is_not_held_back(tmp_path: Path) -> None:
    told = dict(address='http://hub.test', key='kairos_machine_box', repos=('github.com/me/thing',))
    runner = Runner(Config(**told, root=tmp_path), known={'claude-code': ClaudeCode()})
    runner._not_ready()  # no session user: nothing is said, and nothing is refused
