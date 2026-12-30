"""Puts the Kairos hub, as a Docker image, on the dev hub and then on the live one: `make deploy-dev` and
`make deploy-prod`. The image is built from the Dockerfile at one commit, in a clean clone of that commit.

`dev`: the newest commit of origin/main is built into an image, and the dev hub is replaced by it. The dev
hub has a port, a data folder and keys of its own, and never opens the live data. It succeeds only when the
new hub starts, answers, and says that commit (`/api/health`); otherwise the dev hub from before is put back
and the command fails. A dev hub that already runs and answers for that commit changes nothing and succeeds.
The check is not run again: the commit was checked before it was reviewed and landed.

`prod`: for the owner, by hand. The image that dev runs goes live, with no build and no test of its own. It
refuses unless dev answers for origin/main and this folder is at origin/main. Then `scripts/install.py
install` puts the runner of this machine on that commit (the same hold, the same --wait and --go-on, the
data copied first). The live hub then runs the image on the same data folder, address and settings; the
first time, it takes the place of the systemd service `kairos-hub`. When it does not answer with that
commit, the version before is put back: its image or its service, and the runner with `install.py back`. The
data is not changed back.

A cause outside the change (Docker does not answer, the network fails, another deploy runs here) writes
`retry` to KAIROS_RESULT, when that names a file, so the ticket is not sent back for it.

Standard library only. Nothing here reads a key or a sign-in.
"""

import contextlib
import fcntl
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGE = 'kairos-hub'  # an image is `kairos-hub:<seven digits of its commit>`, with the commit as a label
HUB_PORT = 7450  # the port the hub listens on inside the image; each place publishes its own port for it
SERVICE = 'kairos-hub'  # the systemd user service the live hub was before its container
KEEP_IMAGES = 10  # the newest images of the hub that stay; one a container uses always stays
HEALTH_WAIT = 60.0  # seconds a hub has to start and answer
LOCK_WAIT = float(
    os.environ.get('KAIROS_DEPLOY_LOCK_WAIT') or 900
)  # a second deploy waits this long, then retry
STATE = Path(os.environ.get('KAIROS_DEPLOY_STATE') or Path.home() / '.local' / 'state' / 'kairos' / 'deploy')
INSTALL = ROOT / 'scripts' / 'install.py'
USAGE = 'Use: deploy.py dev, or deploy.py prod [--wait MINUTES] [--go-on].'
# What Docker, git and the network say when the cause lies outside the change: tried again, not sent back.
OUTSIDE = (
    'Cannot connect to the Docker daemon',
    'Is the docker daemon running',
    'dial tcp',
    'i/o timeout',
    'TLS handshake timeout',
    'context deadline exceeded',
    'no such host',
    'Could not resolve host',
    'connection reset by peer',
    'unable to access',
)


class Stop(Exception):
    """Said to the owner as it is, and the command ends with it. `retry`: the cause lies outside the
    change."""

    def __init__(self, message: str, *, retry: bool = False) -> None:
        """Keeps the sentence, and whether a retry is due."""
        super().__init__(message)
        self.retry = retry


@dataclass(frozen=True)
class Place:
    """One hub on this machine: its container's name, the port it is published on, its data folder, and the
    file
    of settings it reads (none for dev)."""

    name: str
    port: int
    data: Path
    env_file: Path | None


@dataclass(frozen=True)
class Seen:
    """What a place runs: whether its container runs, the commit it was built from, and the version its hub
    answers
    with (None when it answers nothing)."""

    running: bool
    commit: str | None
    answers: str | None


def dev_place() -> Place:
    """The dev hub. Its port, data folder and container name are its own: never the live ones."""
    get = os.environ.get
    return Place(
        get('KAIROS_DEV_NAME') or 'kairos-dev',
        int(get('KAIROS_DEV_PORT') or 7460),
        Path(get('KAIROS_DEV_DATA') or Path.home() / '.kairos-dev').expanduser(),
        None,
    )


def live_place() -> Place:
    """The live hub, as the container that takes the place of the systemd service."""
    get = os.environ.get
    env_file = Path(get('KAIROS_LIVE_ENV') or Path.home() / '.config' / 'kairos' / 'hub.env').expanduser()
    return Place(
        get('KAIROS_LIVE_NAME') or 'kairos-live',
        int(get('KAIROS_LIVE_PORT') or 7450),
        Path(get('KAIROS_LIVE_DATA') or Path.home() / '.kairos').expanduser(),
        env_file if env_file.is_file() else None,
    )


def version_of(count: int, commit7: str) -> str:
    """The version a hub says for a clean checkout of a commit: as build_version.py writes it."""
    return f'0.2.{count}+g{commit7}'


def is_outside(text: str) -> bool:
    """True when what Docker, git or the network said names a cause that lies outside the change."""
    return any(marker in text for marker in OUTSIDE)


def is_current(seen: Seen | None, commit: str, expected: str) -> bool:
    """True when the place runs the commit and its hub answers with that commit's version: nothing to
    deploy."""
    return seen is not None and seen.running and seen.commit == commit and seen.answers == expected


def dev_refusal(dev: Seen | None, commit: str, expected: str) -> str | None:
    """Why prod may not go live from dev: None when dev runs and answers for origin/main."""
    if dev is None or not dev.running:
        return 'The dev hub does not run, so nothing goes live. Run make deploy-dev first.'
    if dev.commit != commit:
        return (
            f'The dev hub runs {str(dev.commit)[:7]}, not origin/main at {commit[:7]}. Run make deploy-dev.'
        )
    if dev.answers != expected:
        return f'The dev hub does not answer for {commit[:7]} (it says {dev.answers!r}). Run make deploy-dev.'
    return None


def prod_refusal(head: str, commit: str, changed: str) -> str | None:
    """Why this folder may not install for prod: it must be at origin/main, and clean."""
    if head != commit:
        return f'This folder is at {head[:7]}, and origin/main is at {commit[:7]}. Put it there first.'
    if changed:
        return 'This folder is not clean, so nothing goes live. Commit or take these away:\n' + changed
    return None


def images_to_remove(newest_first: list[str], used: set[str], keep: int = KEEP_IMAGES) -> list[str]:
    """The images of the hub that go: all but the newest `keep`, and never one that a container uses."""
    return [image for image in newest_first[keep:] if image not in used]


def live_before(container_image: str | None, service_active: bool) -> tuple[str, str | None]:
    """What the live hub runs before a deploy, so that it can be put back: a container with its image, the
    systemd
    service, or nothing."""
    if container_image:
        return 'container', container_image
    if service_active:
        return 'service', None
    return 'none', None


def main(argv: list[str]) -> None:
    """Runs what the command line says. A failure is said as it is, and writes `retry` when the cause is
    outside."""
    try:
        if argv == ['dev']:
            dev()
        elif argv[:1] == ['prod']:
            prod(argv[1:])
        else:
            raise Stop(USAGE)
    except Stop as stop:
        print(stop, file=sys.stderr)
        if stop.retry and os.environ.get('KAIROS_RESULT'):
            Path(os.environ['KAIROS_RESULT']).write_text('retry')
        sys.exit(1)


def dev() -> None:
    """Puts the newest commit of origin/main on the dev hub: built, started, answered; or the one before,
    back."""
    with _locked():
        _docker_answers()
        commit, expected, tag = _target()
        place = dev_place()
        if is_current(_seen(place), commit, expected):
            print(f'The dev hub already runs {commit[:7]} and answers for it. Nothing was changed.')
            return
        _build(commit, tag, expected)
        parked = _park(place)
        try:
            _start(place, tag)
            if not _wait_answer(place.port, expected, HEALTH_WAIT):
                raise Stop(f'The new dev hub does not answer with {expected} within a minute.')
        except Stop as failed:
            back = _said_back(parked, _put_back(place, parked), 'dev hub')
            raise Stop(f'{failed} {back} The command failed.', retry=failed.retry) from None
        if parked:
            _remove(_backup(place))
        _prune()
        print(f'The dev hub runs {commit[:7]} ({expected}), and answers for it.')


def prod(args: list[str]) -> None:
    """Puts the image that dev runs on the live hub, once the runner here is on the same commit."""
    with _locked():
        _docker_answers()
        commit, expected, _ = _target()
        refusal = prod_refusal(
            _git('rev-parse', 'HEAD'), commit, _git('status', '--porcelain', '--untracked-files=all')
        )
        if refusal:
            raise Stop(refusal)
        dev = dev_place()
        refusal = dev_refusal(_seen(dev), commit, expected)
        if refusal:
            raise Stop(refusal)
        image = str(_inspect(dev.name)['image'])  # the image dev runs: not built again
        live = live_place()
        if _answer(live.port) == expected:
            print(f'The live hub already answers for {commit[:7]}. Nothing was changed.')
            return
        before = _live_before(live)
        if before[0] == 'container':
            _check_backup_free(live)  # refused here, before the runner or the hub is changed
        if not _install(['install', *args]):
            raise Stop(
                'The runner here was not updated, so the live hub did not move. Nothing of the hub changed.'
            )
        # Outside the try: a failure here has parked nothing, so there is nothing for _back to put back.
        parked = _park(live) if before[0] == 'container' else False
        try:
            _move(live, image, before)
            if not _wait_answer(live.port, expected, HEALTH_WAIT):
                raise Stop(f'The live hub does not answer with {expected} within a minute.')
        except Stop as failed:
            answers = _back(live, before, parked)
            raise Stop(f'{failed} {answers} The data is not changed back.', retry=failed.retry) from None
        if before[0] == 'container':
            _remove(_backup(live))  # the one it took the place of: it is not needed once the new one answers
        _prune()
        print(f'The live hub runs {commit[:7]} ({expected}) on {live.data}, and answers for it.')


def _back(live: Place, before: tuple[str, str | None], parked: bool) -> str:
    """Puts the version before back: the runner first, then the hub it ran. Says how it went. A container that
    was not parked is still the one running, so it is not touched."""
    kind, _ = before
    notes = [] if _install(['back']) else ['The runner here did not go back: run make back by hand.']
    if kind == 'container' and not parked:
        return ' '.join([*notes, 'The live hub from before was not stopped, so it runs as it did.'])
    _remove(live.name)
    if kind == 'container':
        answers = _put_back(live, parked=True)
    elif kind == 'service':
        answers = _systemctl('enable', '--now', SERVICE) == 0 and _wait_answer(live.port, None, HEALTH_WAIT)
    else:
        answers = False
    notes.append(_said_back(kind != 'none', answers, 'live hub'))
    return ' '.join(notes)


def _said_back(had_one: bool, answers: bool, what: str) -> str:
    """What the owner is told about the one before a failed deploy: whether it answers again."""
    if not had_one:
        return f'There was no {what} before, so none is put back.'
    if answers:
        return f'The {what} from before answers again.'
    return f'The {what} from before does not answer.'


def _move(live: Place, image: str, before: tuple[str, str | None]) -> None:
    """The live hub moves to the container, on the same data. The old container was parked before (`_park`);
    the systemd service, when it ran, is stopped here."""
    kind, _ = before
    if kind == 'service':
        _systemctl('disable', '--now', SERVICE)  # it must not start again at a boot, beside the container
    _start(live, image)


def _live_before(live: Place) -> tuple[str, str | None]:
    """What the live hub runs now: a container, the systemd service, or nothing."""
    seen = _inspect(live.name)
    return live_before(str(seen['image']) if seen else None, _service_active())


def _target() -> tuple[str, str, str]:
    """Fetches origin, and returns the newest commit of origin/main, its version, and its image tag."""
    _git('fetch', '--quiet', 'origin')
    commit = _git('rev-parse', '--verify', '--quiet', 'refs/remotes/origin/main^{commit}')
    count, sha7 = _git('rev-list', '--count', commit), _git('rev-parse', '--short=7', commit)
    return commit, version_of(int(count), sha7), f'{IMAGE}:{sha7}'


def _build(commit: str, tag: str, expected: str) -> None:
    """Builds the image of the commit, in a clean clone of it that is removed after."""
    work = Path(tempfile.mkdtemp(prefix='build-', dir=_state()))
    try:
        src = work / 'src'
        _git('clone', '--quiet', '--no-checkout', str(ROOT), str(src))
        _git('checkout', '--quiet', '--detach', commit, cwd=src)
        _docker(
            'build',
            '-t',
            tag,
            '--label',
            f'kairos.commit={commit}',
            '--label',
            f'kairos.version={expected}',
            str(src),
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f'Built {tag} from {commit[:7]}.')


def _start(place: Place, image: str) -> None:
    """Starts the image as the place's hub: on its data folder, its published port, as this user, with the
    settings."""
    place.data.mkdir(parents=True, exist_ok=True)
    args = [
        'run', '-d', '--name', place.name, '--restart', 'unless-stopped', '--user',
        f'{os.getuid()}:{os.getgid()}',
        '-p', f'127.0.0.1:{place.port}:{HUB_PORT}', '-v', f'{place.data}:/data', '-e', 'KAIROS_DATA=/data',
    ]  # fmt: skip
    if place.env_file:
        args += ['--env-file', str(place.env_file)]
    _docker(*args, image)


def _check_backup_free(place: Place) -> None:
    """Refuses while a container of an earlier deploy sits under the backup name, before anything changes."""
    if _inspect(_backup(place)) is not None:
        raise Stop(
            f'{_backup(place)} is left from an earlier deploy: remove it with docker rm, then run again. '
            'Nothing was changed.'
        )


def _park(place: Place) -> bool:
    """Stops the place's container and keeps it under the backup name. True when there was one to keep."""
    if _inspect(place.name) is None:
        return False
    _check_backup_free(place)
    _docker('stop', place.name)
    try:
        _docker('rename', place.name, _backup(place))
    except Stop as failed:
        # Stopped but not kept: it is started again here, so nothing is left down with no word of it.
        started = _docker('start', place.name, check=False).returncode == 0
        note = (
            f'{place.name} runs again.'
            if started
            else f'{place.name} is stopped and did not start again: start it by hand.'
        )
        raise Stop(f'{failed} {note}', retry=failed.retry) from None
    return True


def _put_back(place: Place, parked: bool) -> bool:
    """Removes the new container and, when there was one, starts the kept one again. True when it answers."""
    _remove(place.name)
    if not parked:
        return False
    _docker('rename', _backup(place), place.name)
    _docker('start', place.name)
    return _wait_answer(place.port, None, HEALTH_WAIT)


def _backup(place: Place) -> str:
    """The name a container is kept under while another takes its place."""
    return f'{place.name}-before'


def _remove(name: str) -> None:
    """Removes a container, if there is one. Nothing is said when there is none."""
    _docker('rm', '-f', name, check=False)


def _prune() -> None:
    """Removes the old images of the hub by name: all but the newest few, and never one a container uses."""
    tags = _docker('image', 'ls', '--filter', f'reference={IMAGE}', '--format', '{{.Repository}}:{{.Tag}}')
    listed = tags.stdout.split()
    if not listed:
        return
    dated = _docker(
        'image', 'inspect', '-f', '{{.Created}} {{index .RepoTags 0}}', *listed
    ).stdout.splitlines()
    newest = [line.split()[1] for line in sorted(dated, reverse=True)]
    used = set(_docker('ps', '-a', '--format', '{{.Image}}').stdout.split())
    for tag in images_to_remove(newest, used):
        _docker('image', 'rm', tag, check=False)


def _seen(place: Place) -> Seen | None:
    """What the place runs, and what its hub answers with. None when there is no container for it."""
    info = _inspect(place.name)
    if info is None:
        return None
    return Seen(bool(info['running']), info['commit'], _answer(place.port))


def _inspect(name: str) -> dict[str, object] | None:
    """The container's state, image and commit label. None when there is no such container."""
    done = _docker('container', 'inspect', name, check=False)
    if done.returncode:
        said = (done.stderr or done.stdout).strip()
        if 'No such container' in said:
            return None
        raise Stop(f'docker could not look at {name}: {said[-400:]}', retry=is_outside(said))
    info = json.loads(done.stdout)[0]
    labels = info['Config'].get('Labels') or {}
    return {
        'running': info['State']['Running'],
        'image': info['Config']['Image'],
        'commit': labels.get('kairos.commit'),
    }


def _answer(port: int) -> str | None:
    """The version the hub on this port answers with, or None when it answers nothing."""
    try:
        link = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        link.request('GET', '/api/health')
        told = json.loads(link.getresponse().read())
    except (OSError, ValueError, http.client.HTTPException):
        return None
    if type(told) is not dict or told.get('ok') is not True:
        return None
    return str(told.get('version') or '') or None


def _wait_answer(port: int, want: str | None, wait: float) -> bool:
    """True when the hub on this port answers, within `wait` seconds: with `want` when it is given."""
    deadline = time.time() + wait
    while True:
        got = _answer(port)
        if got and (want is None or got == want):
            return True
        if time.time() >= deadline:
            return False
        time.sleep(1)


def _docker_answers() -> None:
    """Refuses with `retry` when Docker does not answer: the cause is not the change."""
    _docker('version', '--format', '{{.Server.Version}}')


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Runs docker. A failure says what Docker said; a cause outside the change is marked for a retry."""
    try:
        done = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=900)
    except FileNotFoundError:
        raise Stop('docker is not on this machine, so nothing was deployed.') from None
    except subprocess.TimeoutExpired:
        raise Stop('docker did not answer within 15 minutes.', retry=True) from None
    if check and done.returncode:
        said = (done.stderr or done.stdout).strip()
        raise Stop(f'docker {args[0]} failed: {said[-800:]}', retry=is_outside(said))
    return done


def _git(*args: str, cwd: Path = ROOT) -> str:
    """Runs git in the folder; what it prints, without the end of the line."""
    try:
        done = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as failed:
        said = failed.stderr.strip()
        raise Stop(f'git {args[0]} failed: {said}', retry=is_outside(said)) from None
    return done.stdout.strip()


def _install(args: list[str]) -> bool:
    """Runs scripts/install.py with the arguments, for the runner of this machine. True when it went
    through."""
    return subprocess.run([sys.executable, str(INSTALL), *args], cwd=ROOT).returncode == 0


def _systemctl(*args: str) -> int:
    """Runs systemctl for the user's services. The return code; 1 when systemctl is not there."""
    try:
        return subprocess.run(['systemctl', '--user', *args], capture_output=True).returncode
    except OSError:
        return 1


def _service_active() -> bool:
    """True when the systemd service of the hub runs."""
    return _systemctl('is-active', '--quiet', SERVICE) == 0


def _state() -> Path:
    """The folder of the deploy state: the lock, and a clone while an image is built."""
    STATE.mkdir(parents=True, exist_ok=True)
    return STATE


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """One deploy at a time, dev or prod. A second one waits, and then says `retry` when it still cannot
    start."""
    with (_state() / 'deploy.lock').open('a') as handle:
        deadline = time.time() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() >= deadline:
                    raise Stop(
                        'Another deploy is running here, so nothing was deployed. Run it again.', retry=True
                    ) from None
                time.sleep(1)
        yield


if __name__ == '__main__':
    main(sys.argv[1:])
