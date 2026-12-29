"""`make deploy-dev` and `make deploy-prod` (scripts/deploy.py): the rules, without Docker.

The rules are plain functions, so they are tested by calling them. Two tests run the script itself with a
`docker` that is a stand-in on the PATH: it says what a Docker that does not answer says, and nothing else is
reached. Nothing here starts a container, reads the live data, or touches a service.
"""

import contextlib
import fcntl
import importlib.util
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('deploy', TOP / 'scripts' / 'deploy.py')
assert SPEC and SPEC.loader
deploy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deploy)

COMMIT = 'a' * 40
EXPECTED = deploy.version_of(12, 'aaaaaaa')


def test_the_dev_hub_never_has_the_live_names_port_or_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dev hub is its own place by default: not the live port, folder or container name (the live data is
    never opened by dev)."""
    for name in (
        'KAIROS_DEV_NAME',
        'KAIROS_DEV_PORT',
        'KAIROS_DEV_DATA',
        'KAIROS_LIVE_NAME',
        'KAIROS_LIVE_PORT',
    ):
        monkeypatch.delenv(name, raising=False)
    dev, live = deploy.dev_place(), deploy.live_place()
    assert dev.port != 7450
    assert dev.data != live.data
    assert dev.name != live.name
    assert dev.env_file is None  # dev reads no settings of the live hub


def test_a_dev_hub_that_runs_and_answers_for_the_commit_is_left_alone() -> None:
    """Started twice, for the commit it already runs: nothing is built, nothing is replaced (is_current)."""
    assert deploy.is_current(deploy.Seen(True, COMMIT, EXPECTED), COMMIT, EXPECTED)


@pytest.mark.parametrize(
    'seen',
    [
        None,  # no dev hub at all
        deploy.Seen(False, COMMIT, EXPECTED),  # stopped
        deploy.Seen(True, 'b' * 40, EXPECTED),  # another commit
        deploy.Seen(True, COMMIT, None),  # runs, but does not answer
        deploy.Seen(True, COMMIT, '0.2.11+gbbbbbbb'),  # answers with another version
    ],
)
def test_a_dev_hub_that_is_not_healthy_for_the_commit_is_deployed_again(seen: deploy.Seen | None) -> None:
    """The commit is not enough: the hub must also run and answer with it, or it is built and started
    again."""
    assert not deploy.is_current(seen, COMMIT, EXPECTED)


def test_prod_goes_live_only_from_a_dev_hub_that_answers_for_origin_main() -> None:
    """The refusal of prod names the state of dev, and passes only when dev runs and answers for
    origin/main."""
    assert deploy.dev_refusal(deploy.Seen(True, COMMIT, EXPECTED), COMMIT, EXPECTED) is None
    assert deploy.dev_refusal(None, COMMIT, EXPECTED)
    assert deploy.dev_refusal(deploy.Seen(False, COMMIT, EXPECTED), COMMIT, EXPECTED)
    assert deploy.dev_refusal(deploy.Seen(True, 'b' * 40, EXPECTED), COMMIT, EXPECTED)
    assert deploy.dev_refusal(deploy.Seen(True, COMMIT, None), COMMIT, EXPECTED)


def test_prod_needs_this_folder_at_origin_main_and_clean() -> None:
    """The runner is installed from this folder, so it must be at origin/main and have nothing changed in
    it."""
    assert deploy.prod_refusal(COMMIT, COMMIT, '') is None
    assert deploy.prod_refusal('c' * 40, COMMIT, '')
    assert deploy.prod_refusal(COMMIT, COMMIT, ' M scripts/deploy.py')


def test_the_newest_ten_images_stay_and_one_a_container_uses_stays_too() -> None:
    """Old images go by name, all but the newest ten; the one a container uses is never removed."""
    newest = [f'kairos-hub:{n:07d}' for n in range(14)]
    assert deploy.images_to_remove(newest, set()) == newest[10:]
    assert deploy.images_to_remove(newest, {newest[12]}) == [newest[10], newest[11], newest[13]]
    assert deploy.images_to_remove(newest[:10], set()) == []


def test_a_cause_outside_the_change_is_a_retry_and_a_build_error_is_not() -> None:
    """Docker that does not answer, or the network, is tried again (retry); a failing build is sent back."""
    assert deploy.is_outside('Cannot connect to the Docker daemon at unix:///var/run/docker.sock.')
    assert deploy.is_outside("fatal: unable to access 'https://example.invalid/': Could not resolve host")
    assert not deploy.is_outside(
        'process "/bin/sh -c uv sync --locked" did not complete successfully: exit code: 1'
    )


def test_the_version_is_the_one_build_version_writes() -> None:
    """The health check compares the hub's version with the commit's: the same form build_version.py
    writes."""
    assert deploy.version_of(12, 'aaaaaaa') == '0.2.12+gaaaaaaa'


def test_the_live_hub_before_a_deploy_is_a_container_a_service_or_nothing() -> None:
    """What is put back when a deploy fails: a container with its image, the systemd service, or nothing at
    all."""
    assert deploy.live_before('kairos-hub:abc1234', True) == ('container', 'kairos-hub:abc1234')
    assert deploy.live_before(None, True) == ('service', None)
    assert deploy.live_before(None, False) == ('none', None)


def test_the_image_is_built_with_the_versions_uv_lock_names() -> None:
    """The image installs what uv.lock names: `uv sync --locked`, and no other resolution."""
    dockerfile = (TOP / 'Dockerfile').read_text()
    assert 'uv sync --locked' in dockerfile
    assert 'CMD ["hub", "--host", "0.0.0.0", "--port", "7450"]' in dockerfile


def test_the_image_is_built_with_a_uv_that_trusts_no_broken_root() -> None:
    """uv before 0.13.4 trusts emSign ECC Root CA - G3, whose intermediates' keys were stolen."""
    dockerfile = (TOP / 'Dockerfile').read_text()
    pinned = re.search(r'pip install --no-cache-dir uv==(\d+)\.(\d+)\.(\d+)\b', dockerfile)
    assert pinned, 'the Dockerfile names one uv version'
    assert tuple(int(part) for part in pinned.groups()) >= (0, 13, 4)


def test_the_build_backend_is_fetched_at_one_version_and_checked_by_its_hash() -> None:
    """uv.lock does not hold the build backend: without these, the build runs whatever file it is served."""
    project = tomllib.loads((TOP / 'pyproject.toml').read_text())
    wheel = r'([a-z-]+) @ https://files\.pythonhosted\.org/\S+/[a-z_]+-([\d.]+)-py3-none-any\.whl#sha256=[0-9a-f]{64}'
    required = [re.fullmatch(wheel, each) for each in project['build-system']['requires']]
    assert all(required), 'each is one wheel with its hash'
    fetched = {f'{each[1]}=={each[2]}' for each in required if each}
    constraints = set(project['tool']['uv']['build-constraint-dependencies'])
    assert any(each.startswith('hatchling==') for each in fetched)
    # editables is asked for only by an editable install, which the image is not.
    assert {each for each in constraints if not each.startswith('editables==')} == fetched
    assert all(re.fullmatch(r'[a-z-]+==[\d.]+', each) for each in constraints)


def _stub_docker(folder: Path, said: str) -> Path:
    """A `docker` that says `said` on its error output and fails: the PATH holds nothing else."""
    folder.mkdir(parents=True, exist_ok=True)
    stub = folder / 'docker'
    stub.write_text(f"#!/bin/sh\necho '{said}' >&2\nexit 1\n")
    stub.chmod(0o755)
    return folder


def _run_dev(tmp_path: Path, path: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Runs `deploy.py dev` as make does, with a PATH that holds only the stand-in, and the state in the
    test's folder."""
    state = tmp_path / 'state'
    result = tmp_path / 'KAIROS_RESULT'
    told = {
        'PATH': path,
        'HOME': str(tmp_path),
        'KAIROS_DEPLOY_STATE': str(state),
        'KAIROS_RESULT': str(result),
    }
    told.update(env)
    return subprocess.run(
        [sys.executable, str(TOP / 'scripts' / 'deploy.py'), 'dev'],
        capture_output=True,
        text=True,
        env=told,
        cwd=TOP,
    )


def test_a_docker_that_does_not_answer_writes_retry_and_changes_nothing(tmp_path: Path) -> None:
    """The cause is outside the change, so the ticket is tried again and not sent back (KAIROS_RESULT says
    retry)."""
    stub = _stub_docker(
        tmp_path / 'bin', 'Cannot connect to the Docker daemon. Is the docker daemon running?'
    )
    done = _run_dev(tmp_path, str(stub))
    assert done.returncode == 1
    assert (tmp_path / 'KAIROS_RESULT').read_text() == 'retry'


def test_a_docker_that_fails_for_another_reason_is_not_a_retry(tmp_path: Path) -> None:
    """A failure that is not outside the change is said, and no retry is asked for."""
    stub = _stub_docker(tmp_path / 'bin', 'Error response: something in the image is wrong')
    done = _run_dev(tmp_path, str(stub))
    assert done.returncode == 1
    assert not (tmp_path / 'KAIROS_RESULT').exists()
    assert 'docker version failed' in done.stderr


def test_a_second_deploy_while_one_runs_writes_retry(tmp_path: Path) -> None:
    """Two at once: the second does not start beside the first, and says retry when it cannot wait for it."""
    state = tmp_path / 'state'
    state.mkdir()
    holder = (state / 'deploy.lock').open('a')
    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        stub = _stub_docker(tmp_path / 'bin', 'Cannot connect to the Docker daemon')
        done = _run_dev(tmp_path, str(stub), KAIROS_DEPLOY_LOCK_WAIT='0')
    finally:
        holder.close()
    assert done.returncode == 1
    assert 'Another deploy is running here' in done.stderr
    assert (tmp_path / 'KAIROS_RESULT').read_text() == 'retry'


def test_a_machine_without_docker_says_so_and_asks_for_no_retry(tmp_path: Path) -> None:
    """No docker program here: said as it is; the machine needs the program, so nothing is retried."""
    empty = tmp_path / 'empty'
    empty.mkdir()
    done = _run_dev(tmp_path, str(empty))
    assert done.returncode == 1
    assert 'docker is not on this machine' in done.stderr
    assert not (tmp_path / 'KAIROS_RESULT').exists()


def test_the_make_targets_run_the_script() -> None:
    """Both commands are make targets, and prod passes ARGS on to the install."""
    makefile = (TOP / 'Makefile').read_text()
    assert 'deploy-dev:' in makefile
    assert 'python3 scripts/deploy.py dev' in makefile
    assert 'python3 scripts/deploy.py prod $(ARGS)' in makefile


OLD = deploy.version_of(11, 'bbbbbbb')  # the version the live hub answers with before the deploy


def _run_prod(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, containers: dict[str, str], *, start_fails: bool
):
    """Runs `deploy.prod` with docker, the runner, the answers and the dev hub stood in. `containers` maps a
    container's name to its image. Returns what was asked of docker and of the runner, in order, and the
    error prod raised (or None)."""
    asked: list[tuple[str, ...]] = []
    installs: list[list[str]] = []
    for name in ('KAIROS_DEV_NAME', 'KAIROS_LIVE_NAME', 'KAIROS_LIVE_PORT'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('KAIROS_LIVE_DATA', str(tmp_path / 'live-data'))
    monkeypatch.setenv('KAIROS_LIVE_ENV', str(tmp_path / 'no-settings.env'))

    def fake_inspect(name: str) -> dict[str, object] | None:
        image = containers.get(name)
        return None if image is None else {'running': True, 'image': image, 'commit': COMMIT}

    def fake_docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        asked.append(args)
        if args[0] == 'run' and start_fails:
            raise deploy.Stop('docker run failed: the new hub does not start.')
        return subprocess.CompletedProcess(args, 0, stdout='', stderr='')

    monkeypatch.setattr(deploy, '_locked', lambda: contextlib.nullcontext())
    monkeypatch.setattr(deploy, '_docker_answers', lambda: None)
    monkeypatch.setattr(deploy, '_git', lambda *args, **kwargs: COMMIT if args[0] == 'rev-parse' else '')
    monkeypatch.setattr(deploy, '_target', lambda: (COMMIT, EXPECTED, f'{deploy.IMAGE}:{COMMIT[:7]}'))
    monkeypatch.setattr(deploy, '_seen', lambda place: deploy.Seen(True, COMMIT, EXPECTED))
    monkeypatch.setattr(deploy, '_inspect', fake_inspect)
    monkeypatch.setattr(deploy, '_answer', lambda port: OLD)
    monkeypatch.setattr(deploy, '_wait_answer', lambda port, want, wait: True)
    monkeypatch.setattr(deploy, '_prune', lambda: None)
    monkeypatch.setattr(deploy, '_docker', fake_docker)
    monkeypatch.setattr(deploy, '_install', lambda args: installs.append(args) or True)
    monkeypatch.setattr(deploy, '_systemctl', lambda *args: 0)
    failed: Exception | None = None
    try:
        deploy.prod([])
    except deploy.Stop as stop:
        failed = stop
    return asked, installs, failed


def test_a_leftover_backup_refuses_before_the_live_hub_or_runner_is_touched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The live hub runs the old version and a container of an earlier deploy is left under the backup name:
    prod refuses at once. The live container is not stopped, removed or renamed, the runner is not installed,
    so the old version keeps running (the regression: it was removed and the leftover put in its place)."""
    asked, installs, failed = _run_prod(
        monkeypatch,
        tmp_path,
        {
            'kairos-live': 'kairos-hub:old',
            'kairos-live-before': 'kairos-hub:older',
            'kairos-dev': 'kairos-hub:x',
        },
        start_fails=False,
    )
    assert failed is not None and 'kairos-live-before' in str(failed) and 'Nothing was changed' in str(failed)
    assert installs == []
    assert asked == []


def test_a_new_hub_that_does_not_start_puts_the_parked_one_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The old container is parked by this run, the new one does not start: the new one is removed and the
    parked one takes the live name again (the only container removed is the new one)."""
    asked, installs, failed = _run_prod(
        monkeypatch,
        tmp_path,
        {'kairos-live': 'kairos-hub:old', 'kairos-dev': 'kairos-hub:x'},
        start_fails=True,
    )
    assert failed is not None and 'does not start' in str(failed)
    assert installs == [['install'], ['back']]
    assert [call[:2] for call in asked] == [
        ('stop', 'kairos-live'),
        ('rename', 'kairos-live'),
        ('run', '-d'),
        ('rm', '-f'),  # the new one, taken away by the put back
        ('rm', '-f'),  # and again by the put back itself: harmless, nothing else is removed
        ('rename', 'kairos-live-before'),
        ('start', 'kairos-live'),
    ]
    assert asked[3] == asked[4] == ('rm', '-f', 'kairos-live')
    assert asked[5] == ('rename', 'kairos-live-before', 'kairos-live')


def test_a_docker_that_stops_answering_during_the_dev_start_is_a_retry_after_the_rollback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Docker stops answering while the new dev hub starts: the hub from before is put back, and the command
    still says retry in KAIROS_RESULT, so the ticket is not sent back for a cause outside the change."""
    result = tmp_path / 'KAIROS_RESULT'
    monkeypatch.setenv('KAIROS_RESULT', str(result))
    for name in ('KAIROS_DEV_NAME', 'KAIROS_DEV_PORT', 'KAIROS_DEV_DATA'):
        monkeypatch.delenv(name, raising=False)

    def fake_docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        if args[0] == 'run':
            raise deploy.Stop('docker did not answer within 15 minutes.', retry=True)
        return subprocess.CompletedProcess(args, 0, stdout='', stderr='')

    monkeypatch.setattr(deploy, '_locked', lambda: contextlib.nullcontext())
    monkeypatch.setattr(deploy, '_docker_answers', lambda: None)
    monkeypatch.setattr(deploy, '_target', lambda: (COMMIT, EXPECTED, f'{deploy.IMAGE}:{COMMIT[:7]}'))
    monkeypatch.setattr(deploy, '_seen', lambda place: None)  # not current: it is deployed
    monkeypatch.setattr(deploy, '_build', lambda commit, tag, expected: None)
    monkeypatch.setattr(deploy, '_inspect', lambda name: None)  # nothing to park
    monkeypatch.setattr(deploy, '_docker', fake_docker)
    with pytest.raises(SystemExit) as exited:
        deploy.main(['dev'])
    assert exited.value.code == 1
    assert result.read_text() == 'retry'


@pytest.mark.parametrize('start_code', [0, 1])
def test_a_failed_rename_starts_the_container_again_before_the_failure_is_said(
    monkeypatch: pytest.MonkeyPatch, start_code: int
) -> None:
    """The stop worked and the rename did not: the container is started again, so the live hub is not left
    down. The failure keeps its retry flag. If the start fails too, the owner is told to start it by hand."""
    for name in ('KAIROS_LIVE_NAME', 'KAIROS_LIVE_PORT', 'KAIROS_LIVE_DATA', 'KAIROS_LIVE_ENV'):
        monkeypatch.delenv(name, raising=False)
    place = deploy.live_place()
    asked: list[tuple[str, ...]] = []

    def fake_docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        asked.append(args)
        if args[0] == 'rename':
            raise deploy.Stop('docker rename failed: no such container.', retry=True)
        return subprocess.CompletedProcess(args, start_code if args[0] == 'start' else 0, '', '')

    running = {'running': True, 'image': 'x', 'commit': COMMIT}
    monkeypatch.setattr(
        deploy, '_inspect', lambda name: None if name == deploy._backup(place) else running
    )  # the live one runs; nothing is left under the backup name
    monkeypatch.setattr(deploy, '_docker', fake_docker)
    with pytest.raises(deploy.Stop) as failed:
        deploy._park(place)
    assert [call[:2] for call in asked] == [
        ('stop', place.name),
        ('rename', place.name),
        ('start', place.name),
    ]
    assert failed.value.retry is True
    if start_code == 0:
        assert 'runs again' in str(failed.value)
    else:
        assert 'start it by hand' in str(failed.value)
