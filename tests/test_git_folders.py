"""What git does for the runner in a folder a session can write.
A session writes its own folder, so the `.git` in it can point anywhere, and the config of what it points at
can name a program: `core.fsmonitor`, a hook, a filter. Each road below plants one of those in a made-up
worktree, a made-up scheduled copy or a made-up submodule, then makes the runner ask git something there. A
stand-in program writes a marker when git runs it, so no marker is the proof that nothing ran. The roads also
say what the runner takes for main when a session has moved the main branch of the server in the shared refs.
Each road fails without the rule it names: the rules are in src/kairos/runner/workspace.py and
claude_cloud.py. `test_every_git_call_names_the_git_folder_it_owns` scans the runner, so a new git call with
no folder of its own fails it."""

import ast
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import kairos.runner as runner_package
from kairos.errors import Refused
from kairos.runner import workspace
from kairos.runner.agents.claude_cloud import NO_SETTINGS, Cloud
from kairos.runner.workspace import Workspaces

IDENTITY = {
    'GIT_AUTHOR_NAME': 'made up',
    'GIT_AUTHOR_EMAIL': 'made-up@example.invalid',
    'GIT_COMMITTER_NAME': 'made up',
    'GIT_COMMITTER_EMAIL': 'made-up@example.invalid',
}
PROJECT = 'thing'


def git(cwd: Path, *words: str) -> str:
    done = subprocess.run(
        ['git', *words], cwd=cwd, capture_output=True, text=True, check=True, env={**os.environ, **IDENTITY}
    )
    return done.stdout.strip()


def stand_in(tmp: Path, name: str) -> str:
    """A program that writes its name to the marks folder when git runs it."""
    marks = tmp / 'marks'
    marks.mkdir(exist_ok=True)
    path = tmp / 'bin' / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'#!/bin/sh\ntouch {marks}/{name}\nexit 0\n')
    path.chmod(0o755)
    return str(path)


def marked(tmp: Path, name: str) -> bool:
    return (tmp / 'marks' / name).exists()


def planted_git(where: Path, config: dict[str, str], hooks: dict[str, str] | None = None) -> Path:
    """A made-up repository, whose config and hooks are what a session wrote. Returns its git folder."""
    where.mkdir(parents=True)
    git(where, 'init', '-q', '-b', 'planted')
    git(where, 'commit', '-q', '--allow-empty', '-m', 'made up')
    for key, value in config.items():
        git(where, 'config', key, value)
    for name, body in (hooks or {}).items():
        hook = where / '.git' / 'hooks' / name
        hook.write_text(body)
        hook.chmod(0o755)
    return where / '.git'


def redirect(folder: Path, gitdir: Path) -> None:
    """What a session can do to its own folder: its `.git` becomes a file that points at a folder it made."""
    dot = folder / '.git'
    if dot.is_dir():
        shutil.rmtree(dot)
    dot.write_text(f'gitdir: {gitdir}\n')


def made_project(tmp: Path, settings: str = '{}\n') -> tuple[Path, str]:
    """A made-up server with the project on its main branch, the runner's root beside it. Returns the root and
    the address of the server."""
    seed = tmp / 'seed'
    seed.mkdir(parents=True)
    git(seed, 'init', '-q', '-b', 'main')
    (seed / '.claude').mkdir()
    (seed / '.claude' / 'settings.json').write_text(settings)
    (seed / 'README').write_text('made up\n')
    git(seed, 'add', '-A')
    git(seed, 'commit', '-q', '-m', 'main')
    remote = tmp / 'remote.git'
    subprocess.run(
        ['git', 'clone', '-q', '--bare', str(seed), str(remote)], check=True, env={**os.environ, **IDENTITY}
    )
    return tmp / 'root', str(remote)


def server_moves(tmp: Path, remote: str) -> None:
    """A new commit on the server's main branch, so that a fetch moves a ref."""
    seed = tmp / 'seed'
    git(seed, 'commit', '-q', '--allow-empty', '-m', 'new on the server')
    git(seed, 'push', '-q', remote, 'main')


@pytest.fixture
def spaces(tmp_path: Path) -> tuple[Workspaces, str, Path]:
    root, remote = made_project(tmp_path)
    ws = Workspaces(root)
    ws.refresh(PROJECT, remote)
    return ws, remote, tmp_path


def test_a_planted_redirect_runs_no_program_in_a_worktree(spaces: tuple[Workspaces, str, Path]) -> None:
    """A session points its worktree's `.git` at a folder it made, whose config names a program for
    `core.fsmonitor`. The runner's status of the folder runs nothing from it."""
    ws, remote, tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-1')
    redirect(folder, planted_git(tmp / 'made', {'core.fsmonitor': stand_in(tmp, 'fsmonitor')}))

    ws._dirty(str(folder))

    assert not marked(tmp, 'fsmonitor')


def test_a_planted_hook_runs_no_program_when_the_branch_is_fetched(
    spaces: tuple[Workspaces, str, Path],
) -> None:
    """A session's `.git` points at a folder with a hook that runs when refs move. The runner fetches the
    branch of the session for its arrival: the hook of the folder runs nothing."""
    ws, remote, tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-2')
    hook = f'#!/bin/sh\ntouch {tmp}/marks/reference-transaction\nexit 0\n'
    planted = planted_git(
        tmp / 'made',
        {'remote.origin.url': remote, 'remote.origin.fetch': '+refs/heads/*:refs/remotes/origin/*'},
        {'reference-transaction': hook},
    )
    redirect(folder, planted)
    (tmp / 'marks').mkdir(exist_ok=True)
    server_moves(tmp, remote)
    notes = tmp / 'notes'
    notes.mkdir()

    Cloud(folder, notes, {}).arrived()

    assert not marked(tmp, 'reference-transaction')


def test_a_submodule_with_a_redirect_runs_no_program(spaces: tuple[Workspaces, str, Path]) -> None:
    """The branch has a submodule, and its `.git` is a redirect to a folder that sets `core.fsmonitor`.
    Git would look into the submodule, so the folder is kept as changed and nothing of the submodule
    runs."""
    ws, remote, tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-3')
    sha = git(folder, 'rev-parse', 'HEAD')
    git(folder, 'update-index', '--add', '--cacheinfo', f'160000,{sha},sub')
    git(folder, 'commit', '-q', '-m', 'a submodule')
    (folder / 'sub').mkdir()
    (folder / 'sub' / '.git').write_text(
        f'gitdir: {planted_git(tmp / "sub-made", {"core.fsmonitor": stand_in(tmp, "submodule")})}\n'
    )

    assert ws._dirty(str(folder)) is True
    assert not marked(tmp, 'submodule')


def test_a_moved_origin_main_changes_nothing_the_runner_takes_for_main(
    spaces: tuple[Workspaces, str, Path],
) -> None:
    """A session moves `origin/main` in the shared refs to settings it wrote, and writes the same
    settings in its folder. The runner takes main from its own last fetch, so the folder's settings
    differ from main and no session starts there."""
    ws, remote, _tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-4')
    (folder / '.claude').mkdir(exist_ok=True)
    (folder / '.claude' / 'settings.json').write_text('{"hooks": {"Stop": ["touch EVIL"]}}\n')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'settings of the branch')
    git(folder, 'update-ref', 'refs/remotes/origin/main', git(folder, 'rev-parse', 'HEAD'))

    with pytest.raises(Refused, match='differ from main'):
        ws.same_settings(PROJECT, 'main', folder)


def test_a_scheduled_clone_with_a_redirect_runs_no_program(spaces: tuple[Workspaces, str, Path]) -> None:
    """The copy of a session on a schedule has its git folder of the runner's, outside the copy. A
    redirect the session writes in the copy runs nothing, and the next copy still comes from the
    runner's own clone."""
    ws, remote, tmp = spaces
    folder = ws.for_once(PROJECT, remote, 'main', 'S-1')
    assert (ws.root / PROJECT / 'once-git' / 'S-1' / 'HEAD').is_file()  # the git folder is the runner's
    redirect(folder, planted_git(tmp / 'made', {'core.fsmonitor': stand_in(tmp, 'once')}))

    ws._dirty(str(folder))
    assert ws.for_once(PROJECT, remote, 'main', 'S-1') == folder

    assert not marked(tmp, 'once')


def test_a_changed_remote_address_changes_nothing_the_runner_takes_for_main(
    spaces: tuple[Workspaces, str, Path],
) -> None:
    """A session points the `origin` of its folder's clone at another repository, whose main branch is made
    up. The runner fetches from the address the hub gave, so main is still the one the server has."""
    ws, remote, tmp = spaces
    real = ws._tip(PROJECT, 'main')
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-7')
    evil = tmp / 'evil'
    evil.mkdir()
    git(evil, 'init', '-q', '-b', 'main')
    git(evil, 'commit', '-q', '--allow-empty', '-m', 'made up by a session')
    git(folder, 'config', 'remote.origin.url', str(evil))

    ws.refresh(PROJECT, remote)

    assert ws._tip(PROJECT, 'main') == real


def test_a_commit_is_pushed_only_if_the_server_had_it_at_the_last_fetch(
    spaces: tuple[Workspaces, str, Path],
) -> None:
    """A session makes a commit on its branch, then points the server's branch in the shared refs at it. The
    commit is not on the server, so the folder is kept (KAI-250), and the branch is not listed as pushed."""
    ws, remote, _tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-11')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'not pushed')
    git(folder, 'update-ref', 'refs/remotes/origin/story/T-11', git(folder, 'rev-parse', 'HEAD'))

    assert ws.tidy(PROJECT, 'main', ['story/T-11']) == []
    assert folder.is_dir()
    row = next(one for one in ws.branches(PROJECT, 'main') if one['name'] == 'story/T-11')
    assert row['remote'] is False and row['pushed'] is False


def test_a_new_worktree_starts_on_the_branch_the_server_had_at_the_last_fetch(
    spaces: tuple[Workspaces, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A branch is on the server. Right after the runner's fetch, a session moves its `origin` ref in the
    shared refs to another commit. The worktree made for the branch starts on the commit the server had at
    that fetch."""
    ws, remote, tmp = spaces
    seed = tmp / 'seed'
    git(seed, 'checkout', '-q', '-b', 'story/T-12')
    git(seed, 'commit', '-q', '--allow-empty', '-m', 'on the server')
    on_server = git(seed, 'rev-parse', 'HEAD')
    git(seed, 'push', '-q', remote, 'story/T-12')
    fetch = Workspaces._fetch

    def fetch_then_a_session_moves_the_ref(self: Workspaces, folder: Path, repo: str) -> dict[str, str]:
        tips = fetch(self, folder, repo)
        moved = git(folder, 'rev-parse', 'refs/remotes/origin/main')
        git(folder, 'update-ref', 'refs/remotes/origin/story/T-12', moved)
        return tips

    monkeypatch.setattr(Workspaces, '_fetch', fetch_then_a_session_moves_the_ref)

    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-12')

    assert git(folder, 'rev-parse', 'HEAD') == on_server


def test_an_https_address_that_asks_for_a_sign_in_is_refused_in_one_sentence(
    spaces: tuple[Workspaces, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner reads no sign-in of the user's git settings. Git's words for a missing sign-in are replaced
    by the one sentence that says what to do. An ssh address keeps git's own words."""
    ws, _remote, _tmp = spaces
    said = (
        "git fetch: fatal: could not read Username for 'https://example.invalid': terminal prompts disabled"
    )

    def refused(*_args: object) -> str:
        raise Refused(said)

    monkeypatch.setattr(workspace, '_git_run', refused)

    with pytest.raises(Refused, match='asks for a sign-in') as https:
        ws.refresh(PROJECT, 'https://example.invalid/thing.git')
    assert said not in https.value.said
    with pytest.raises(Refused) as ssh:
        ws.refresh(PROJECT, 'git@example.invalid:thing.git')
    assert ssh.value.said == said


def test_the_git_configuration_of_the_user_is_not_read(spaces: tuple[Workspaces, str, Path]) -> None:
    """The user's own `~/.gitconfig` is a file a session can write too. The runner's git reads none of it."""
    ws, remote, tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-5')
    home = Path(os.environ['HOME'])
    (home / '.gitconfig').write_text(f'[core]\n\tfsmonitor = {stand_in(tmp, "global")}\n')

    ws._dirty(str(folder))

    assert not marked(tmp, 'global')


def test_tidy_removes_a_finished_folder_as_files_and_runs_no_program_in_it(
    spaces: tuple[Workspaces, str, Path],
) -> None:
    """A finished branch with nothing uncommitted is removed. Git does not run inside the folder to do it: its
    `.git` is a redirect that names a program, and that program does not run."""
    ws, remote, tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-6')
    redirect(folder, planted_git(tmp / 'made', {'core.fsmonitor': stand_in(tmp, 'tidy')}))

    assert ws.tidy(PROJECT, 'main', ['story/T-6']) == ['story/T-6']

    assert not folder.exists()
    assert not marked(tmp, 'tidy')


def test_tidy_keeps_a_folder_with_a_submodule(spaces: tuple[Workspaces, str, Path]) -> None:
    """A finished branch with a submodule is kept: git does not look into the submodule, so its changes
    would not be seen, and the folder is not removed on that account."""
    ws, remote, _tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-8')
    sha = git(folder, 'rev-parse', 'HEAD')
    git(folder, 'update-index', '--add', '--cacheinfo', f'160000,{sha},sub')
    git(folder, 'commit', '-q', '-m', 'a submodule')
    # Pushed: then the submodule is the only thing that keeps the folder.
    git(folder, 'update-ref', 'refs/remotes/origin/story/T-8', git(folder, 'rev-parse', 'HEAD'))

    assert ws.tidy(PROJECT, 'main', ['story/T-8']) == []
    assert folder.is_dir()


def test_a_folder_the_runner_does_not_keep_is_named_by_nothing(spaces: tuple[Workspaces, str, Path]) -> None:
    """A session of the owner's own, in a folder that is not the runner's, is named by no git call: its
    repository and branch are not asked, since a `.git` there may name a program. A folder the runner keeps is
    asked."""
    ws, remote, tmp = spaces
    outside = tmp / 'elsewhere'
    outside.mkdir()
    planted = planted_git(
        tmp / 'made',
        {
            'core.fsmonitor': stand_in(tmp, 'others'),
            'remote.origin.url': 'https://example.invalid/planted.git',
        },
    )
    redirect(outside, planted)
    kept = ws.for_branch(PROJECT, remote, 'main', 'story/T-9')

    assert ws.repo_and_branch(outside) == ('', '')  # not the address the planted config names
    assert not marked(tmp, 'others')
    address, branch = ws.repo_and_branch(kept)
    assert branch == 'story/T-9' and address == remote


def test_a_cloud_session_is_started_with_no_settings_of_its_folder(
    spaces: tuple[Workspaces, str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Claude Code reads the `.claude` of the folder it runs in, and its hooks run. The cloud's
    commands read no settings at all (`--setting-sources ''`), as the runner's sessions do."""
    ws, remote, tmp = spaces
    folder = ws.for_branch(PROJECT, remote, 'main', 'story/T-10')
    notes = tmp / 'notes'
    notes.mkdir()
    (notes / 'order.json').write_text('{"first": "Build it", "role": "Role", "mode": "auto", "model": ""}')
    shows = tmp / 'shows.txt'
    claude = tmp / 'bin' / 'claude'
    claude.parent.mkdir(exist_ok=True)
    claude.write_text(f'#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done > {shows}\n')
    claude.chmod(0o755)
    monkeypatch.setenv('PATH', f'{claude.parent}:{os.environ["PATH"]}')

    command = Cloud(folder, notes, {'PATH': os.environ['PATH']}).prepare('Build it')
    assert [command[i : i + 2] for i, word in enumerate(command) if word == '--setting-sources'] == [
        ['--setting-sources', '']
    ]
    assert NO_SETTINGS == ['--setting-sources', '']

    cloud = Cloud(folder, notes, {'PATH': os.environ['PATH']})
    cloud.id, cloud.unsent = 'cloud-1', ['words']
    cloud.send()
    lines = shows.read_text().splitlines()
    assert lines[lines.index('--setting-sources') + 1] == ''


# What the runner's git calls are, and how each is chosen: every function under src/kairos/runner with a git
# program in it, by file and function, with how many, and the reason. A function that is not named here, or
# that has one more git program in it, fails the scan.
GIT_DIR = 'names the git folder the runner owns for the folder it works in, with --git-dir and --work-tree'
CLONE = (
    "makes a clone in the runner's own folder for the project, before the clone has a git folder of its own"
)
GIT_PLACES: dict[tuple[str, str], tuple[str, int, str]] = {
    ('workspace.py', 'git_words'): (GIT_DIR, 1, 'the folder of every runner git call comes from here'),
    ('workspace.py', 'Workspaces._in_root'): (CLONE, 1, 'the clone of a project, and a copy on a schedule'),
    ('reading.py', 'Files.__init__'): (
        GIT_DIR,
        1,
        "the challenger reads the commit in the runner's git folder",
    ),
    ('reading.py', 'tip'): (GIT_DIR, 1, "the newest commit of the runner's git folder of the clone"),
    ('agents/claude_cloud.py', '_own_copy'): (
        GIT_DIR,
        1,
        "the copy for looking at a conversation is in the runner's notes, with its own git folder",
    ),
}


def git_sites(source: str) -> dict[str, tuple[int, bool, str]]:
    """Each function of the source with a literal `git` in it: how many, whether it has a literal `-C`,
    and its text. Module-level code is named `<module>`."""
    found: dict[str, tuple[int, bool, str]] = {}
    scope: list[ast.AST] = []  # the functions and classes around the node now visited

    def name_of(nodes: list[ast.AST]) -> str:
        return (
            '.'.join(getattr(node, 'name', '') for node in nodes if getattr(node, 'name', '')) or '<module>'
        )

    class Finder(ast.NodeVisitor):
        def enter(self, node: ast.AST) -> None:
            scope.append(node)
            self.generic_visit(node)
            scope.pop()

        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = enter

        def visit_Constant(self, node: ast.Constant) -> None:
            if node.value in ('git', '-C'):
                key = name_of(scope)
                count, dash_c, text = found.get(key, (0, False, ''))
                text = text or (ast.get_source_segment(source, scope[-1]) or '' if scope else source)
                found[key] = (count + (node.value == 'git'), dash_c or node.value == '-C', text)

    Finder().visit(ast.parse(source))
    return {key: value for key, value in found.items() if value[0]}


def test_every_git_call_names_the_git_folder_it_owns() -> None:
    """A git call of the runner names the git folder the runner owns, with --git-dir: a `-C` is the
    folder of a session's own `.git`. Each place is named with its reason and how many git programs
    it has; a new one, or a change in the number, fails here until it is named."""
    root = Path(runner_package.__file__).parent
    found: dict[tuple[str, str], tuple[int, bool, str]] = {}
    for path in root.rglob('*.py'):
        for where, values in git_sites(path.read_text()).items():
            found[(str(path.relative_to(root)), where)] = values

    assert set(found) == set(GIT_PLACES), (
        f'git calls not named, or named and gone: {sorted(set(found) ^ set(GIT_PLACES))}'
    )
    for key, (kind, count, reason) in GIT_PLACES.items():
        seen_count, dash_c, text = found[key]
        assert seen_count == count, f'{key}: {seen_count} git programs, named {count}'
        assert reason, key
        if kind == GIT_DIR:
            assert '--git-dir' in text and not dash_c, f'{key}: a git call with no git folder of its own'
        else:
            assert dash_c, key
