"""The programs a session started, found and ended once the session is over (KAI-354).

The runner ends the group of an agent's program when it stops it. A program that the session started in a
group or session of its own, or that lost its parent, is not in that group, and would go on unseen. So the
runner follows, while the session is open, every program that comes from its agent: a child of one of them, or
one in a group or a session one of them leads. A program keeps its group and its session when its parent ends,
and no other program gets that number while the group lives, so these say whose it is also once it has no
parent. The programs found are kept in the session's notes (RECORD), each by its number and the time it began:
a number alone may be of another program by now.

On Linux the session's id is also in the environment of every program it started (MARK), and that is read
there; a Mac shows no program's environment to another, so there only what was followed counts.

When the hub says that the session is over, what is still alive of it is asked to end (TERM), and what does
not is ended (KILL) after PATIENCE seconds. The session's log says which programs those were. A session that
only waits, for an answer or for its next words, keeps its programs. A program in the session's folder that
began while it was open, but that nothing shows to be its own, goes on, and the log names it.

What goes on by design is never followed: the runner's own commands (a landing) do not come from an agent, a
session in Claude's cloud is not followed at all, and nothing is ended while an install holds the machine. The
runner itself, the programs it runs for other sessions, and what those sessions started are never ended. The
hub's word that a session is over is kept in its notes (OVER), so that the next runner ends what this one did
not get to.
"""

import contextlib
import ctypes
import json
import os
import platform
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from kairos.runner import installing
from kairos.runner.machine import ask

MARK = 'KAIROS_SESSION'  # in the environment of a session's programs: its id
RECORD = 'programs.json'  # in its notes: the programs it started, by number and start, and their groups
OVER = 'over'  # in its notes: the hub said the session is over, so what it left running is to end
LOOK = 1.0  # seconds between two looks at the programs of this machine
PATIENCE = 10.0  # for programs that were asked to end, before they are ended
AGENT_GONE = 30.0  # the longest the end of an agent's own program is waited for, before the rest is ended
GRACE = 1  # seconds: a program that began a little before `since` may still be of the session
MAC = platform.system() == 'Darwin'

type Log = Callable[[str, str], None]  # a sentence for the log of this session


@dataclass(frozen=True)
class Program:
    """One living program, as `ps` shows it, and the session (setsid) it is in."""

    pid: int
    ppid: int
    group: int
    session: int
    start: float  # when it began: with its number, it is known again


def table() -> dict[int, Program]:
    """Every living program of this machine that this user may see, read in this process: no program is
    started for it, so it is quick also on a machine under load. A zombie is gone. Empty where it cannot be
    read, which is no sign that any program is gone."""
    try:
        found = _mac_table() if MAC else _linux_table()
    except OSError:
        return {}
    out: dict[int, Program] = {}
    for pid, (ppid, group, start) in found.items():
        with contextlib.suppress(OSError):  # it ended just now
            out[pid] = Program(pid, ppid, group, os.getsid(pid), start)
    return out


_BSDINFO = 136  # struct proc_bsdinfo: pbi_status at 4, pbi_ppid at 16, pbi_pgid at 100, its start at 120


def _mac_table() -> dict[int, tuple[int, int, float]]:
    lib = _libproc()
    if lib is None:
        return {}
    count = lib.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (count + 256))()
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    info = ctypes.create_string_buffer(_BSDINFO)
    found = {}
    for pid in pids[: max(count, 0)]:
        if pid <= 0 or lib.proc_pidinfo(pid, 3, ctypes.c_uint64(0), info, _BSDINFO) != _BSDINFO:
            continue  # PROC_PIDTBSDINFO: gone, or not this user's to see
        raw = info.raw

        def number(at: int, size: int = 4, raw: bytes = raw) -> int:
            return int.from_bytes(raw[at : at + size], 'little')

        if number(4) == 5:  # SZOMB
            continue
        found[pid] = (number(16), number(100), number(120, 8) + number(128, 8) / 1e6)
    return found


def _linux_table() -> dict[int, tuple[int, int, float]]:
    ticks = os.sysconf('SC_CLK_TCK')
    booted = next(
        float(line.split()[1])
        for line in Path('/proc/stat').read_text().splitlines()
        if line.startswith('btime')
    )
    found = {}
    for entry in os.scandir('/proc'):
        if not entry.name.isdigit():
            continue
        try:
            fields = Path(entry.path, 'stat').read_text().rsplit(')', 1)[1].split()
        except (OSError, IndexError):
            continue
        if fields[0] in ('Z', 'X'):
            continue
        found[int(entry.name)] = (int(fields[1]), int(fields[2]), booted + int(fields[19]) / ticks)
    return found


def marked(pid: int) -> str:
    """The session named in the environment of this program, on Linux; '' where it cannot be read."""
    try:
        text = Path(f'/proc/{pid}/environ').read_bytes()
    except OSError:
        return ''
    prefix = f'{MARK}='.encode()
    for pair in text.split(b'\0'):
        if pair.startswith(prefix):
            return pair[len(prefix) :].decode(errors='replace')
    return ''


_VNODE_PATH = 152 + 1024  # struct vnode_info_path on a Mac: a vnode_info, then the path


@cache
def _libproc() -> ctypes.CDLL | None:
    try:
        return ctypes.CDLL('/usr/lib/libproc.dylib')
    except OSError:
        return None


def folder_of(pid: int) -> str:
    """The folder a program works in; '' when it cannot be read."""
    if not MAC:
        with contextlib.suppress(OSError):
            return os.readlink(f'/proc/{pid}/cwd')
        return ''
    lib = _libproc()
    if lib is None:
        return ''
    buffer = ctypes.create_string_buffer(2 * _VNODE_PATH)  # PROC_PIDVNODEPATHINFO: its folder, then its root
    if lib.proc_pidinfo(pid, 9, ctypes.c_uint64(0), buffer, len(buffer)) != len(buffer):
        return ''
    return buffer.raw[152:_VNODE_PATH].split(b'\0', 1)[0].decode(errors='replace')


def command_of(pid: int) -> str:
    """Its command line, for the log; '' when it is gone."""
    return ask('ps', '-ww', '-o', 'args=', '-p', str(pid))


def _within(folder: str, top: Path) -> bool:
    if not folder:
        return False
    with contextlib.suppress(OSError):
        here, there = Path(folder).resolve(), top.resolve()
        return here == there or there in here.parents
    return False


def _ancestors(me: int, now: dict[int, Program]) -> set[int]:
    """This runner and the programs it runs in: never ended."""
    found: set[int] = set()
    at = me
    while at > 1 and at not in found:
        found.add(at)
        at = now[at].ppid if at in now else 0
    return found


@dataclass
class Kin:
    """What one session started, as far as this runner knows."""

    notes: Path
    folder: Path
    since: float
    known: dict[int, float] = field(default_factory=dict)  # number: start
    # Groups and sessions that one of `known`, or its agent, leads or led: the leader's number, and its start.
    groups: dict[int, float] = field(default_factory=dict)
    checked: bool = True  # False when read from the notes: its groups are then checked once, more strictly

    @classmethod
    def read(cls, notes: Path) -> 'Kin | None':
        """What a runner kept of it; None when nothing is kept, or not of the kind this runner writes."""
        try:
            told = json.loads((notes / RECORD).read_text())
            return cls(
                notes, Path(told['folder']), float(told['since']),
                {int(pid): float(start) for pid, start in told['known'].items()},
                {int(pid): float(start) for pid, start in told['groups'].items()}, checked=False,
            )  # fmt: skip
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def write(self) -> None:
        """Into its notes, by one rename."""
        told = {
            'folder': str(self.folder), 'since': self.since,
            'known': {str(pid): start for pid, start in self.known.items()},
            'groups': {str(pid): start for pid, start in self.groups.items()},
        }  # fmt: skip
        fresh = self.notes / f'{RECORD}.new'
        with contextlib.suppress(OSError):  # a full disk: the next look tries again
            fresh.write_text(json.dumps(told))
            fresh.replace(self.notes / RECORD)

    def living(self, now: dict[int, Program]) -> dict[int, float]:
        """What of it is alive now: the same number, begun at the same time."""
        return {pid: start for pid, start in self.known.items() if pid in now and now[pid].start == start}


@dataclass
class _Agent:
    pid: int
    gone: Callable[[], bool]


class Follow:
    """Follows the programs of the sessions of one runner, and ends those of a session that is over.
    `log` puts a sentence in the log of a session."""

    def __init__(self, root: Path, log: Log) -> None:
        self.root = root
        self._log = log
        self._lock = threading.Lock()
        self._kin: dict[str, Kin] = {}
        self._agents: dict[str, _Agent] = {}
        self._due: dict[str, float] = {}  # sessions that are over, and since when
        self._busy = threading.Lock()  # one look or ending at a time
        self.me = os.getpid()  # the runner: it, and what it runs in, are never ended

    # What the runner tells it

    def woken(self, session: str) -> None:
        """A program is about to start for this session, so it is open. Said before the program is there: its
        environment holds the session's mark, and an ending that began now would take it for a leftover."""
        with self._lock:
            self._due.pop(session, None)
            (self.root / 'sessions' / session / OVER).unlink(missing_ok=True)

    def begin(self, session: str, pid: int, gone: Callable[[], bool], notes: Path, folder: Path) -> None:
        """The program of a session started here: what comes from it is followed from now on."""
        with self._lock:
            kin = self._kin.get(session) or Kin.read(notes) or Kin(notes, folder, time.time())
            kin.folder = folder
            self._kin[session] = kin
            self._agents[session] = _Agent(pid, gone)
            kin.write()

    def over(self, session: str, notes: Path) -> None:
        """The hub says the session is over: what it left running is ended, once its agent's program is gone.
        Kept in its notes first, so that a next runner does it when this one cannot."""
        with self._lock:
            if session in self._due:
                return
            kin = self._kin.get(session) or Kin.read(notes)
            if kin is None:  # nothing of it was followed, such as a session in Claude's cloud
                return
            self._kin[session] = kin
            self._due[session] = time.monotonic()
            with contextlib.suppress(OSError):
                (notes / OVER).write_text('')

    def open(self) -> list[str]:
        """The sessions followed that nobody said are over."""
        with self._lock:
            return [session for session in self._kin if session not in self._due]

    def left_over(self) -> None:
        """At the start of a runner: the sessions an earlier one was told were over, and the open ones it
        followed. What is left of the first is ended at the first look; the rest is followed on."""
        for notes in sorted((self.root / 'sessions').glob('*')):
            kin = Kin.read(notes) if notes.is_dir() else None
            if kin is None:
                continue
            with self._lock:
                self._kin[notes.name] = kin
                if (notes / OVER).exists():  # its agent's program went with that runner
                    self._due[notes.name] = time.monotonic() - AGENT_GONE

    # The work

    def loop(self, over: threading.Event) -> None:
        """Looks at once, and then every LOOK seconds until the runner is over."""
        while not over.is_set():
            with contextlib.suppress(Exception):  # a look that fails is tried again at the next
                self.look()
            over.wait(LOOK)

    def look(self) -> None:
        """Finds what came from each open session since the last look, and ends what is left of each over."""
        with self._busy:
            with self._lock:
                if not self._kin:
                    return
                kin, agents = dict(self._kin), dict(self._agents)
            now = table()
            if not now:  # `ps` did not answer: nothing is known to be gone
                return
            for session, one in kin.items():
                agent = agents.get(session)
                agent = agent if agent and not agent.gone() else None
                self._follow(one, agent, now, agents)
                with self._lock:  # nothing left to follow: its notes keep it, for when it is over
                    if not (agent or one.known or one.groups or session in self._due):
                        self._kin.pop(session, None)
            for session in self._ready(agents):
                self._end(session, kin[session], now, agents)

    def _ready(self, agents: dict[str, _Agent]) -> list[str]:
        """The sessions over whose agent's program is gone, or was waited for long enough. None while an
        install holds the machine: what it runs goes on."""
        if installing.request() is not None:
            return []
        with self._lock:
            return [
                session
                for session, since in self._due.items()
                if session not in agents or agents[session].gone() or time.monotonic() - since > AGENT_GONE
            ]

    def _follow(
        self, kin: Kin, agent: _Agent | None, now: dict[int, Program], agents: dict[str, _Agent]
    ) -> None:
        roots = {agent.pid} if agent and agent.pid in now else set()
        others = {a.pid for a in agents.values()} - roots
        living = kin.living(now)
        groups = self._groups(kin, roots, living, now)
        floor = kin.since - GRACE
        found = True
        while found:
            found = False
            for one in now.values():
                if one.pid in living or one.pid in roots or one.pid in others or one.start < floor:
                    continue
                if one.ppid in living or one.ppid in roots or one.group in groups or one.session in groups:
                    living[one.pid] = one.start
                    found = True
                    for led in (one.group, one.session):
                        if led == one.pid:
                            groups[led] = one.start
        kin.checked = True
        if living != kin.known or groups != kin.groups:
            kin.known, kin.groups = living, groups
            kin.write()

    @staticmethod
    def _groups(
        kin: Kin, roots: set[int], living: dict[int, float], now: dict[int, Program]
    ) -> dict[int, float]:
        """The groups and sessions that still say a program is of this session. One whose leader lives is so
        while that is the same program. One whose leader is gone, while a program is still in it: no other
        program gets its number meanwhile. Read from the notes of an earlier runner, that may have been long
        enough for the number to be another's: then only while one of it is known to be the session's."""
        held = {g for pid in living for g in (now[pid].group, now[pid].session)}
        carried = {g for one in now.values() for g in (one.group, one.session)}
        groups = {pid: now[pid].start for pid in roots}
        for leader, start in kin.groups.items():
            if leader in now:
                if now[leader].start == start:
                    groups[leader] = start
            elif leader in (held if not kin.checked else carried):
                groups[leader] = start
        return groups

    def _end(self, session: str, kin: Kin, now: dict[int, Program], agents: dict[str, _Agent]) -> None:
        """Ends what is left of a session that is over, and says so in its log."""
        spared = _ancestors(self.me, now) | {a.pid for s, a in agents.items() if s != session}
        with self._lock:
            due = self._due.get(session)
            if due is None:  # woken since, while another session's programs were ended
                return
            for other, theirs in self._kin.items():
                if other != session and other not in self._due:
                    spared |= set(theirs.living(now))
        targets = self._targets(session, kin, now, spared)
        names = {pid: command_of(pid) or '?' for pid in targets}
        stubborn = end(targets)
        if stubborn is None:  # the programs could not be looked at: the next look tries again
            return
        unsure = self._unsure(kin, now, spared | set(targets))
        with self._lock:
            if self._due.get(session) == due:  # else it was woken meanwhile: what is kept is of its new round
                self._due.pop(session, None)
                self._kin.pop(session, None)
                self._agents.pop(session, None)
                (kin.notes / RECORD).unlink(missing_ok=True)
        if targets:
            self._say_ended(session, names, stubborn)
        if unsure:
            parts = [f'{pid} `{command_of(pid) or "?"}`' for pid in sorted(unsure)]
            self._log(
                session,
                'These programs work in the folder of this session and began while it was open, but nothing '
                'shows they are its own, so they go on: ' + '; '.join(parts) + '.',
            )

    @staticmethod
    def _targets(session: str, kin: Kin, now: dict[int, Program], spared: set[int]) -> dict[int, float]:
        """What is surely of this session and alive, by number and start."""
        targets = {pid: start for pid, start in kin.living(now).items() if pid not in spared}
        if not MAC:  # its mark, also on what was not seen in time
            for one in now.values():
                if one.pid not in spared and one.start >= kin.since - GRACE and marked(one.pid) == session:
                    targets[one.pid] = one.start
        return targets

    def _say_ended(self, session: str, names: dict[int, str], stubborn: set[int]) -> None:
        parts = [
            f'{pid} `{names[pid]}`'
            + (' (it did not end when asked, so it was ended)' if pid in stubborn else '')
            for pid in sorted(names)
        ]
        self._log(
            session,
            'The session is over, so Kairos asked what it left running to end: ' + '; '.join(parts) + '.',
        )

    def _unsure(self, kin: Kin, now: dict[int, Program], spared: set[int]) -> list[int]:
        """Programs in the session's folder that began while it was open, and that are not known to be its
        own: not ended, only named."""
        mine = self.me
        return [
            one.pid
            for one in now.values()
            if one.pid not in spared
            and one.ppid != mine  # the runner's own work, such as a command of a project
            and one.start >= kin.since - GRACE
            and _within(folder_of(one.pid), kin.folder)
        ]


def end(targets: dict[int, float]) -> set[int] | None:
    """Asks these programs to end (TERM), each only while its number is still of the program that began then;
    after PATIENCE seconds ends what is left of them (KILL). Answers those that had to be ended, or None when
    the programs could not be looked at, as on a machine under load: that is no sign that they are gone, and
    nothing is sent to what cannot be looked at."""

    def alive() -> set[int] | None:
        for _ in range(4):
            if now := table():
                return {pid for pid, start in targets.items() if pid in now and now[pid].start == start}
            time.sleep(1)
        return None

    def send(pids: set[int], how: signal.Signals) -> None:
        for pid in pids:
            with contextlib.suppress(OSError):  # it ended just now
                os.kill(pid, how)

    asked = alive()
    if asked is None:
        return None
    send(asked, signal.SIGTERM)
    until = time.monotonic() + PATIENCE
    left: set[int] | None = asked
    while left != set() and time.monotonic() < until:
        time.sleep(0.2)
        left = alive()
    stubborn = alive()
    if not stubborn:
        return set()
    send(stubborn, signal.SIGKILL)
    until = time.monotonic() + PATIENCE
    while alive() != set() and time.monotonic() < until:
        time.sleep(0.1)
    return stubborn
