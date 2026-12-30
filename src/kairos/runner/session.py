"""One coding agent at work: its process, what it says, and what is said to it."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from kairos import SILENT
from kairos.runner.agents import CodingAgent, Heard, Order
from kairos.runner.approve import LONGEST
from kairos.runner.machine import ask
from kairos.runner.programs import MARK
from kairos.store import Row

CRASH = 'crash'  # the reason of a program that ended by itself with no reason known (see floor/shared.py)

NOTHING_FOLLOWS = 30.0
BESIDE = 0.4  # seconds between looks at what the agent's helpers noted
PATIENCE = 10.0  # for a program to end by itself, before it is killed
PROGRAM = 'program'  # in its notes while its program runs: the number of that
COUNTED = 'counted'  # in its notes: the total the agent counted for the session at its last turn's end
PENDING = 'given.json'  # in its notes: the messages given that are not over yet, and what was read of them

UNREADABLE = 'What the program said could not be read any more, so the runner ended it.'
SILENCED = 'silenced'  # the kind of the line that says the runner ended a program that stayed silent
SILENT_WORDS = (
    'Its program said nothing for {minutes} minutes after its input was closed, so the runner ended it.'
)

type Tell = Callable[[str, Row], str]
type Fault = Callable[[BaseException], None]


def _to_log(problem: BaseException) -> None:
    """The kind of a fault and where it was, not its words: these may hold a key."""
    at = traceback.extract_tb(problem.__traceback__)[-1:]
    print(f'kairos: {type(problem).__name__} at {at}', file=sys.stderr, flush=True)


def turn_amount(counted: float, total: float) -> float:
    """What a turn cost, from the total the agent counts for its session (from the first start, also after a
    resume) and what that total was before the turn. An agent that counts from zero again has a smaller total:
    then the whole of it is this turn."""
    return total - counted if total >= counted else total


def _counted_before(file: Path) -> float:
    """What the agent had counted for the session, as the runner kept it; 0 when nothing is kept."""
    try:
        return float(file.read_text())
    except (OSError, ValueError):
        return 0.0


@dataclass
class Given:
    """A message on its way to the agent. `job`: the hub's name for it. `id`: the one the agent gets."""

    job: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    read: bool = False  # the agent said so
    took: bool = False  # and then did or said something: only now the hub may count it as heard
    over: bool = False  # no turn for it is to come any more


class Running:
    """`tell` reports to the hub and answers the state the session is in now. `fault` puts an error in this
    code in the runner's log: what reads the agent's output goes on after one."""

    def __init__(self, agent: CodingAgent, order: Order, tell: Tell, fault: Fault = _to_log) -> None:
        self.id = order.session
        self.agent = agent
        self.order = order
        self._tell = tell
        self._fault = fault
        self._full = False  # its last note could not be written
        self._unreadable = False  # its output ended while it lived on: it was ended for that
        self.trouble: str | None = None  # '' after a good turn; None before any
        self._quiet: float | None = None
        self.away = False  # its work goes on outside this machine
        self._counted_file = order.notes / COUNTED
        # A resumed session goes on from what the agent had counted: it does not count from zero again.
        self._cost = _counted_before(self._counted_file) if order.resume else 0.0
        self._closing = False
        self._closed_at: float | None = None  # when its input was closed, by `close`
        self._said_at = time.monotonic()  # when it last said a line
        self._asking: dict[str, float] = {}  # its open permission questions, and since when each is open
        self._silenced = False  # it was ended for its silence after its input was closed
        self._over = False  # the hub has nothing more for it: when the program ends, so does the session
        self._stopped = False
        self._pending = order.notes / PENDING
        # What an earlier program was given and had not finished: this one goes on from it (KAI-122).
        self._given: list[Given] = _pending_of(self._pending)
        self._written = ''  # what the file holds, so it is written only when that changes
        self._well = False  # its last turn was no failure, and was not cut off
        self._heard = 0
        self._in_turn = False  # the agent did something since its last turn ended
        self._count = threading.Lock()
        self._telling = threading.Lock()  # so what is told last is also the newest
        self._beside = agent.beside(order)
        self._errors = order.notes / 'errors.txt'
        with self._errors.open('w') as errors:
            self._process = subprocess.Popen(
                agent.command(order),
                cwd=order.folder,
                env=_marked(agent, order),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                errors='replace',  # bytes that are no text do not end the reading
                bufsize=1,
                start_new_session=True,
            )
        self._program = order.notes / PROGRAM
        self._mark = str(self._process.pid)
        self._program.write_text(self._mark)
        self._reader = threading.Thread(target=self._listen, daemon=True)
        self._reader.start()
        threading.Thread(target=self._watch_beside, daemon=True).start()

    def tell(self, id: str, news: Row) -> str:
        """Reports to the hub. A turn that ends says the commit its folder stands on then: the hub counts the
        session's result for it, not for the commit the machine last reported of its branch, which can be
        older than what the session pushed (KAI-357). Not of a session that works outside this machine: its
        result names its own commit. `past`: that commit and those it builds on, by which the hub knows an
        older commit of the branch from one that somebody else pushed."""
        if news.get('state') in ('turn', 'idle', 'ended'):  # `ended`: work elsewhere that was stopped
            from kairos.runner.workspace import past_of  # here: workspace imports this module

            if past := past_of(self.order.folder):
                news = {**news, 'past': past}
                if not getattr(self.agent, 'far', False):
                    news['commit'] = past[0]
        return self._tell(id, news)

    @property
    def pid(self) -> int:
        return self._process.pid

    @property
    def alive(self) -> bool:
        return self._process.poll() is None and not self._closing

    @property
    def gone(self) -> bool:
        """Its program has ended, so nothing uses its folder any more."""
        return self._process.poll() is not None

    @property
    def quiet_since(self) -> float | None:
        """None while it is in a turn, or a message it was given is still open."""
        with self._count:
            return None if any(not one.over for one in self._given) else self._quiet

    def say(self, text: str, job: str = '') -> bool:
        """False when it is no longer there to hear it. `job`: the hub's name for this message."""
        if not self.alive or self._process.stdin is None:
            return False
        given = Given(job)
        with self._count:
            self._given.append(given)
            self._keep_pending()
        # Before it hears: what it says of itself comes later.
        if self.tell(self.id, {'state': 'working'}) in ('ended', 'failed'):
            self._not_given(given)  # over for the hub: these words are for the next one
            self.close()
            return False
        try:
            self._process.stdin.write(self.agent.message(text, given.id) + '\n')
            self._process.stdin.flush()
        except (OSError, ValueError):  # its program is gone, or its input was closed just now
            self._not_given(given)
            return False
        return True

    def _not_given(self, given: Given) -> None:
        """This message did not reach its program after all."""
        with self._count:
            self._given.remove(given)
            self._keep_pending()

    def why(self) -> str:
        """The last words of its program, for when it ended by itself."""
        return self._errors.read_text(errors='replace')[-1500:].strip()

    def reason(self, words: str) -> str:
        """Why its program ended by itself with these words: the agent's reason, else a crash. The one rule
        for a program that ends, whether it ends after it heard its words or before."""
        return self.agent.reason_of(words) or CRASH

    def bid_farewell(self, owner: bool) -> None:
        """Asks work that goes on elsewhere to stop. The program stays until it saw that it did."""
        if self._process.stdin:
            self._process.stdin.write(self.agent.farewell(owner) + '\n')
            self._process.stdin.flush()

    def close(self) -> None:
        """No more messages: it finishes by itself and can be woken up later."""
        self._closing = True
        self._closed_at = self._closed_at or time.monotonic()
        if self._process.stdin:
            with contextlib.suppress(OSError):  # it was already gone
                self._process.stdin.close()

    def end_if_silent(self) -> bool:
        """A program that said nothing for SILENT seconds after its input was closed hangs: nothing will come
        of it, and its session would stay at work for good. Not one whose work goes on outside this machine:
        that one waits for it. Nor one that waits for the answer to a permission question: its silence counts
        from the answer. It is ended, and the hub is told so, which puts it on its ticket. Whether it was
        ended now; once."""
        with self._count:
            closed, said = self._closed_at, self._said_at
            if self._silenced or self._stopped or self.away or closed is None or self.gone:
                return False
            # A question is given up after LONGEST; one still here was asked by a program that was killed.
            if any(time.monotonic() - since < LONGEST for since in self._asking.values()):
                return False
            if time.monotonic() - max(closed, said) < SILENT:
                return False
            self._silenced = True
        threading.Thread(target=self._end_silent, daemon=True).start()
        return True

    def _end_silent(self) -> None:
        """The hub always hears a state, so no session works or waits there with no program. In a turn,
        the work is not done, so the session failed; else it goes as when a program ends by itself: the hub
        says whether the session is over, or sleeps until the owner answers or writes. Questions of the ended
        program are taken back."""
        with self._count:
            failed, settled = self._in_turn and not self._over, list(self._asking)
        self.stop()
        with self._count:
            given, took = self._jobs(), self._jobs('took')
        words = SILENT_WORDS.format(minutes=round(SILENT / 60))
        news: Row = {'lines': [{'kind': SILENCED, 'text': words}], 'took': took}
        if settled:
            news['settled'] = settled
        if failed:
            news |= {'state': 'failed', 'waiting': words, 'reason': CRASH}
        else:
            news |= {'state': 'idle', 'given': given}
        self.tell(self.id, news)

    def closing(self) -> None:
        """The runner stops: when the program ends now, that is no failure, and the session is not over."""
        self._closing = self._stopped = True

    def stop(self, wait: float = 10) -> None:
        """Ends the agent and every program it started."""
        self._closing = self._stopped = True
        for how in (signal.SIGTERM, signal.SIGKILL):
            try:
                _signal_all(self._process, how)
            except ProcessLookupError:
                break
            try:
                self._process.wait(wait)
                break
            except subprocess.TimeoutExpired:
                continue
        self._reader.join(wait)

    def _signs(self, heard: Heard) -> None:
        """What this line shows of the messages. Only the agent knows when it read one: it may be in a turn
        that it began by itself while a message comes in."""
        with self._count:
            for one in self._given:
                one.read = one.read or one.id in heard.read
                one.took = one.took or (one.read and heard.took)
            self._in_turn = (self._in_turn or heard.took) and not heard.turn_over
            if heard.turn_over:
                self._well = heard.took and not heard.cut
                self._answered(heard)
            self._keep_pending()

    def _answered(self, heard: Heard) -> None:
        """A turn is over: that of the messages it read. When it read none, that of the first one, if it went
        wrong before that or if this agent does not tell what it read."""
        open = [one for one in self._given if not one.over]
        answered = [one for one in open if one.read] or (open[:1] if not heard.own else [])
        for one in answered:
            one.over = True

    def _keep_pending(self) -> None:
        """Keeps the messages the agent read and that are not over yet, in the notes. Called with the lock
        held. A program that begins again after this runner is gone goes on from them: what it read is not
        read again, and the hub hears of it then. What it was not seen to read is not kept: nothing waits."""
        kept = [
            {'job': one.job, 'id': one.id, 'read': one.read, 'took': one.took}
            for one in self._given
            if one.read and not one.over
        ]
        text = json.dumps(kept)
        if text != self._written and self._keep(self._pending, text):
            self._written = text

    def _keep(self, file: Path, text: str) -> bool:
        """Writes a note by one rename. False when it cannot be written, such as on a full disk: the log says
        so, and what the note was for goes on without it."""
        fresh = file.with_suffix('.new')
        try:
            fresh.write_text(text)
            fresh.replace(file)
        except OSError as problem:
            if not self._full:  # once, not at every line it says
                self._fault(problem)
            self._full = True
            return False
        self._full = False
        return True

    def _jobs(self, which: str = '') -> list[str]:
        return [one.job for one in self._given if not which or getattr(one, which)]

    def _turn(self) -> Row:
        """The news that its turn is over. `well`: that turn did not go wrong, as it does at a limit of the
        plan, and nobody cut it off: the hub asks nothing more of a session whose turn did."""
        return {'state': 'turn', 'given': self._jobs(), 'well': self._well}

    def _turn_over(self) -> Row:
        """`idle`, unless another message came in during the turn: then the next turn is about to start.
        An agent that does not tell what it read may have taken that message along in this turn. So when
        nothing follows, it is idle."""
        with self._count:
            waits = [one for one in self._given if not one.over]
            if not waits:
                return self._turn()
            timer = threading.Timer(NOTHING_FOLLOWS, self._settle, (self._heard, waits))
        timer.daemon = True
        timer.start()
        return {'state': 'working'}

    def _settle(self, heard: int, waits: list[Given]) -> None:
        with self._count:
            if self._heard != heard or self.away:
                return
            for one in waits:
                one.over = True
            self._keep_pending()
            self._quiet = time.monotonic()
            over = all(one.over for one in self._given)
            news: Row = {**self._turn(), 'took': self._jobs('took')}
        if over and self.alive:
            self._heed(self.tell(self.id, news))

    def _heed(self, state: str) -> None:
        """What the hub answered. `closing`: nothing more will come, so the program may finish and go."""
        self._over = self._over or state == 'closing'
        if state in ('closing', 'ended', 'failed'):
            self.close()

    def _elsewhere(self, heard: Heard) -> Row:
        if heard.away is None:
            return {}
        self.away = bool(heard.away)
        if heard.ended:
            return {'away': False, 'state': 'ended'}
        if heard.doubt:
            return {'away': True, 'state': 'waiting', 'waiting': heard.doubt}
        return {'away': True, 'state': 'working'} if self.away else {'away': False}

    def _listen(self) -> None:
        """Reads what the agent says until its program is gone. This is the only one who tells the hub that a
        session is over, so one line that goes wrong does not end it."""
        try:
            for line in self._process.stdout or ():
                try:
                    self._hear(line)
                except Exception as problem:
                    self._fault(problem)
        except Exception as problem:  # the reading itself
            self._fault(problem)
        code = self._gone_too()
        try:
            self._hear_beside()
        except Exception as problem:
            self._fault(problem)
        self._ended(code)

    def _hear(self, line: str) -> None:
        self._said_at = time.monotonic()
        heard = self.agent.read(line)
        if not heard.address:  # where its app shows it is no sign of a next turn
            self._heard += 1
        self._signs(heard)
        with self._telling:
            if news := self._news(heard):
                self._heed(self._send({**news, 'took': self._jobs('took')}))

    def _gone_too(self) -> int:
        """The exit code of its program, once there is nothing more to read. One that lives on is ended:
        nobody would hear it, and its session would keep its ticket."""
        with contextlib.suppress(subprocess.TimeoutExpired):
            return self._process.wait(PATIENCE)
        self._unreadable = True
        for how in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(OSError):  # it ended just now
                _signal_all(self._process, how)
            with contextlib.suppress(subprocess.TimeoutExpired):
                return self._process.wait(PATIENCE)
        return self._process.wait()

    def _send(self, news: Row) -> str:
        """The runner keeps what the hub did not get, lines included, and tells it again: so nothing is sent
        twice from here."""
        return self.tell(self.id, news)

    def _watch_beside(self) -> None:
        failing = False  # logged when it begins, not at every look
        while self._process.poll() is None:
            try:
                self._hear_beside()
                failing = False
            except Exception as problem:
                if not failing:
                    self._fault(problem)
                failing = True
            time.sleep(BESIDE)

    def _hear_beside(self) -> None:
        """Questions the agent took back, such as those of a part of it that it stopped. Its output does not
        tell that. When its turn was over already, this may be all it still waited for."""
        with self._telling:
            noted = [self.agent.read(line) for line in self._beside()]
            self._note_questions(noted)
            settled = [id for one in noted for id in one.settled]
            # A program that ended by itself failed, and is told as that.
            if not settled or self._stopped or (self._process.poll() is not None and not self._closing):
                return
            with self._count:
                at_work = self._in_turn or any(not one.over for one in self._given)
                news: Row = {**self._turn(), **({'state': 'working'} if at_work else {})}
            self._heed(self.tell(self.id, {**news, 'settled': settled}))

    def _note_questions(self, noted: list[Heard]) -> None:
        """Which permission questions are open. A question that came or went is a sign of life."""
        with self._count:
            for one in noted:
                for id in one.asked:
                    self._asking[id] = time.monotonic()
                for id in (*one.answered, *one.settled):
                    self._asking.pop(id, None)
                if one.asked or one.answered or one.settled:
                    self._said_at = time.monotonic()

    def _news(self, heard: Heard) -> Row:
        news: Row = {}
        if heard.lines:
            mark = {'mark': heard.mark} if heard.mark else {}
            news['lines'] = [{**line, **mark} for line in heard.lines]
        if heard.address:
            news |= {'address': heard.address, 'seen_as': heard.seen_as}
        if (
            heard.result
        ):  # the result its last message holds, or why none: kept by the hub for the session's end
            news['result'] = heard.result
        news |= self._elsewhere(heard)
        if heard.turn_over:
            # The agent counts a session from its first start, resumed or not: this turn is what its total
            # rose by. The turn has a mark of its own, so the hub counts it once however often it is told. The
            # total is kept in the notes, so a runner that begins again goes on from it.
            part = {'mark': uuid.uuid4().hex, 'amount': turn_amount(self._cost, heard.cost)}
            news |= {**self._turn_over(), 'costs': [part]}
            self._cost = heard.cost
            self._keep(self._counted_file, str(heard.cost))
            self.trouble = heard.trouble
            self._quiet = time.monotonic()
        return news

    def _ended(self, code: int) -> None:
        unmark(self._program, self._mark)
        with self._count:
            given, took = self._jobs(), self._jobs('took')
        # The orchestrator goes on in a next program. What this one surely did not hear is told again
        # then, marked.
        lost: Row = {'lost': [job for job in given if job and job not in took]} if self.order.lead else {}
        if self._over and not self._stopped:
            self.tell(self.id, {'state': 'idle', 'given': given, 'took': took})
        elif not self._closing:
            why = UNREADABLE if self._unreadable else self.why() or f'The program stopped by itself ({code}).'
            if self.order.lead and self.quiet_since is not None and not self._in_turn:
                # Nothing is lost: it opens again with its conversation.
                lines = [{'kind': 'trouble', 'text': f'It was quiet, and its program ended. {why}'}]
                self.tell(self.id, {'lines': lines, 'took': took, **lost})
                return
            away = self.agent.away(self.order)
            reason = self.reason(f'{why} {self.trouble or ""}')
            self.tell(
                self.id, {'state': 'failed', 'waiting': why, 'away': away, 'took': took, 'reason': reason}
            )
        elif lost.get('lost') or (took and not self._stopped):
            self.tell(self.id, {'took': took, **lost})


def _marked(agent: CodingAgent, order: Order) -> dict[str, str]:
    """What the agent is given, and the session's id that every program it starts inherits (programs.MARK).
    Not for an agent whose work goes on elsewhere: nothing of it is ended here."""
    given = agent.environment(order)
    return given if getattr(agent, 'far', False) else {**given, MARK: order.session}


def _pending_of(file: Path) -> list[Given]:
    """What an earlier program was given and had not finished; nothing when none was kept, or when the file is
    not of the kind this runner writes."""
    try:
        return [Given(**one) for one in json.loads(file.read_text())]
    except (OSError, ValueError, TypeError):
        return []


def unmark(program: Path, mine: str) -> None:
    """Takes the marker of a program away, but only when it still names that program. One that ended late must
    not take away the marker of the program that replaced it: after a hard kill, that one is found by it."""
    with contextlib.suppress(FileNotFoundError):
        if program.read_text() == mine:
            program.unlink(missing_ok=True)


def _signal_all(process: subprocess.Popen[str], how: signal.Signals) -> None:
    """To every program of the session: its process group. ProcessLookupError when none is left."""
    try:
        os.killpg(process.pid, how)
    except PermissionError:  # on a Mac, a group of which every program has ended already
        raise ProcessLookupError(process.pid) from None


def command_line(pid: int) -> str:
    """The command line of the program with this number, by which it is known: a number alone may be of
    another program by now. Empty when there is none, or when it cannot be read."""
    return ask('ps', '-ww', '-o', 'args=', '-p', str(pid))


def end_left_behind(notes: Path) -> bool:
    """Ends the program that a runner which is gone left at work for this session. Whether there was one."""
    file = notes / PROGRAM
    try:
        text = file.read_text().strip()
    except FileNotFoundError:
        return False
    pid = int(text or 0)

    def there() -> bool:  # the number may be of another program by now
        return pid > 0 and notes.name in command_line(pid)

    for how in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(OSError):  # it ended just now
            if there():
                os.killpg(pid, how)
        until = time.monotonic() + PATIENCE
        while there() and time.monotonic() < until:
            time.sleep(0.1)
    file.unlink(missing_ok=True)  # that program may just have removed it itself
    return True
