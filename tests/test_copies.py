"""Files git does not know are copied into each new folder of a ticket, as the machine's runner.toml lists
them (KAI-5). Each rule is held by a test that fails without it."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Floor, git

from kairos import tickets_write
from kairos.errors import Refused
from kairos.floor import sessions
from kairos.runner import config
from kairos.runner.copies import Copy
from kairos.runner.workspace import Workspaces
from kairos.who import OWNER

SECRET = 'made-up-secret-4711'


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / 'named'
    (folder / 'config').mkdir(parents=True)
    (folder / '.env').write_text(SECRET)
    (folder / '.env').chmod(0o600)
    (folder / 'config' / 'my [local].toml').write_text(SECRET)
    return folder


def _listed(repo: Path, source: Path, *files: str) -> dict[str, Copy]:
    return {str(repo).lower().removesuffix('.git'): Copy(source, files)}


def _made(spaces: Workspaces, repo: Path, branch: str = 'story/T-1') -> tuple[Path, list[str]]:
    folder = spaces.for_branch('thing', str(repo), 'main', branch)
    return folder, spaces.bring(folder, str(repo))


def _on_main(tmp_path: Path, repo: Path, change: Callable[[Path], object]) -> None:
    """Changes main on the server: `change` gets a checkout of it."""
    work = tmp_path / 'first'
    change(work)
    git(work, 'add', '-Af')
    git(work, 'commit', '-qm', 'Change')
    git(work, 'push', '-q', str(repo), 'main')


def test_each_new_folder_gets_the_listed_files_and_git_does_not_show_them(
    tmp_path: Path, repo: Path, source: Path
) -> None:
    files = ('.env', 'config/my [local].toml')
    spaces = Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, *files))
    for branch in ('story/T-1', 'story/T-2'):
        folder, left = _made(spaces, repo, branch)
        assert left == []
        assert [(folder / file).read_text() for file in files] == [SECRET, SECRET]
        assert (folder / '.env').stat().st_mode & 0o777 == 0o600
        assert git(folder, 'status', '--porcelain', '--untracked-files=all') == ''
        git(folder, 'add', '-A')
        assert git(folder, 'diff', '--cached', '--name-only') == ''


def test_only_that_folder_ignores_the_file_and_the_users_own_ignore_file_still_counts(
    tmp_path: Path, repo: Path, source: Path
) -> None:
    ignore = Path.home() / 'my-ignore'
    ignore.write_text('*.swp')  # no line end: the next line must not be joined to it
    (Path.home() / '.gitconfig').write_text('[core]\n\texcludesFile = ~/my-ignore\n')
    spaces = Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, '.env'))
    folder, _ = _made(spaces, repo)
    (folder / 'a.swp').touch()
    (folder / 'sub').mkdir()
    (folder / 'sub' / '.env').touch()  # another file of that name is not the copied one
    assert git(folder, 'status', '--porcelain', '--untracked-files=all') == '?? sub/.env'

    spaces.copy = {}
    other, _ = _made(spaces, repo, 'story/T-2')
    (other / '.env').touch()
    assert git(other, 'status', '--porcelain') == '?? .env'


def test_a_file_already_there_is_kept(tmp_path: Path, repo: Path, source: Path) -> None:
    _on_main(tmp_path, repo, lambda work: (work / '.env').write_text('of the project'))
    folder, left = _made(Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, '.env')), repo)
    assert (left, (folder / '.env').read_text()) == ([], 'of the project')


def test_they_are_copied_only_when_the_folder_is_made(tmp_path: Path, repo: Path, source: Path) -> None:
    spaces = Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, '.env'))
    folder, _ = _made(spaces, repo)
    (folder / '.env').unlink()
    assert _made(spaces, repo) == (folder, [])
    assert not (folder / '.env').exists()


def test_a_link_out_of_the_named_folder_is_refused(tmp_path: Path, repo: Path, source: Path) -> None:
    (tmp_path / 'elsewhere').write_text(SECRET)
    (source / 'out').symlink_to(tmp_path / 'elsewhere')
    spaces = Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, '.env', 'out'))
    folder = spaces.for_branch('thing', str(repo), 'main', 'story/T-1')
    for _ in range(2):  # the next start is refused too, until it is mended
        with pytest.raises(Refused, match='leads outside the folder it is copied from'):
            spaces.bring(folder, str(repo))
        assert not (folder / '.env').exists()
    (source / 'out').unlink()
    (source / 'out').write_text('mended')
    assert spaces.bring(folder, str(repo)) == []
    assert (folder / 'out').read_text() == 'mended'


def test_a_link_out_of_the_repository_is_refused(tmp_path: Path, repo: Path, source: Path) -> None:
    outside = tmp_path / 'outside'
    outside.mkdir()
    (source / 'conf').mkdir()
    (source / 'conf' / 'x').write_text(SECRET)
    _on_main(tmp_path, repo, lambda work: (work / 'conf').symlink_to(outside))
    spaces = Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, 'conf/x'))
    with pytest.raises(Refused, match="leads outside the repository's folder"):
        _made(spaces, repo)
    assert list(outside.iterdir()) == []


def test_a_file_the_project_wants_git_to_see_is_not_copied(tmp_path: Path, repo: Path, source: Path) -> None:
    _on_main(tmp_path, repo, lambda work: (work / '.gitignore').write_text('!.env\n'))
    folder, (why,) = _made(Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, '.env')), repo)
    assert '`.env`' in why and '.gitignore' in why
    assert not (folder / '.env').exists()


@pytest.mark.skipif(os.geteuid() == 0, reason='root reads every file')
def test_a_file_that_cannot_be_read_is_named(tmp_path: Path, repo: Path, source: Path) -> None:
    (source / '.env').chmod(0)
    folder, (why,) = _made(Workspaces(tmp_path / 'kairos', copy=_listed(repo, source, '.env')), repo)
    assert '`.env`' in why and not (folder / '.env').exists()


def test_a_missing_file_is_named_in_the_log_and_the_session_starts(
    go: Callable[..., Floor], repo: Path, source: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    it = go(copy=_listed(repo, source, '.env', 'not/there'))
    tickets_write.add(it.store, OWNER, 'thing', 'Paint', key='T-1')
    id = sessions.start(it.store, OWNER, 'thing', 'T-1')['id']
    one = it.reaches(id, 'ended')
    assert (Path(one['folder']) / '.env').read_text() == SECRET
    (line,) = [line for line in it.lines(id) if 'was not copied' in line]
    assert '`not/there`' in line
    kept = '\n'.join(it.store._db.iterdump())
    assert SECRET not in kept + ''.join(capfd.readouterr())
    assert 'copy' not in it.runner.about()


def test_a_repository_without_a_list_works_as_before(tmp_path: Path, repo: Path, source: Path) -> None:
    listed = {'github.com/someone/else': Copy(source, ('.env',))}
    folder, left = _made(Workspaces(tmp_path / 'kairos', copy=listed), repo)
    assert left == []
    assert sorted(one.name for one in folder.iterdir()) == ['.git', 'README.md']
    assert 'excludesfile' not in git(folder, 'config', '--list').lower()


def _file(tmp_path: Path, lines: str) -> Path:
    path = tmp_path / 'made-runner.toml'
    path.write_text(f'address = "http://127.0.0.1:9"\nkey = "kairos_machine_madeup"\n{lines}\n')
    return path


def test_runner_toml_says_what_is_copied(tmp_path: Path) -> None:
    lines = '[copy."github.com/Me/Thing"]\nfrom = "~/files"\nfiles = [".env", "a/b"]'
    assert config.read(_file(tmp_path, lines)).copy == {
        'github.com/me/thing': Copy(Path.home() / 'files', ('.env', 'a/b'))
    }
    assert config.read(_file(tmp_path, '')).copy == {}


@pytest.mark.parametrize('path', ['../x', 'a/../../x', '/etc/passwd', '', '.', 'a\\nb'])
def test_a_path_that_leads_outside_stops_the_runner(tmp_path: Path, path: str) -> None:
    lines = f'[copy."github.com/me/thing"]\nfrom = "/files"\nfiles = ["{path}"]'
    with pytest.raises(Refused, match='leads outside the repository'):
        config.read(_file(tmp_path, lines))


@pytest.mark.parametrize('path', ['.git/hooks/pre-push', 'sub/.GIT/config', '.claude/settings.json'])
def test_a_path_in_git_or_claude_stops_the_runner(tmp_path: Path, path: str) -> None:
    lines = f'[copy."github.com/me/thing"]\nfrom = "/files"\nfiles = ["{path}"]'
    with pytest.raises(Refused, match=r'is in \.git or \.claude'):
        config.read(_file(tmp_path, lines))


@pytest.mark.parametrize(
    ('lines', 'said'),
    [
        ('[copy."github.com/me/*"]\nfrom = "/f"\nfiles = []', 'names one repository'),
        ('[copy."https://github.com/me/thing"]\nfrom = "/f"\nfiles = []', 'names one repository'),
        ('[copy."github.com/me/thing"]\nfiles = []', 'two lines'),
        ('[copy."github.com/me/thing"]\nfrom = "f"\nfiles = []', 'whole path'),
        ('[copy."github.com/me/thing"]\nfrom = "/f"\nfiles = ".env"', 'list of paths'),
    ],
)
def test_a_list_written_wrong_is_said(tmp_path: Path, lines: str, said: str) -> None:
    with pytest.raises(Refused, match=said):
        config.read(_file(tmp_path, lines))
