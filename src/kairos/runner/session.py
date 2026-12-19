"""One coding agent at work: its process, what it says, and what is said to it."""

import contextlib
import os
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from kairos.runner.agents import CodingAgent, Heard, Order
from kairos.runner.machine import ask
from kairos.store import Row

NOTHING_FOLLOWS = 30.0
BESIDE = 0.4  # seconds between looks at what the agent's helpers noted
STOPPED = 'Somebody stopped it where the app shows it. It waits for what you say next.'
PATIENCE = 10.0  # for a program to end by itself, before it is killed
PROGRAM = 'program'  # in its notes while its program runs: the number of that

type Tell = Callable[[str, Row], str]


@dataclass
class Given:
    """A message on its way to the agent. `job`: the hub's name for it. `id`: the one the agent gets."""

    job: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    read: bool = False  # the agent said so
    took: bool = False  # and then did or said something: only now the hub may count it as heard
    over: bool = False  # no turn for it is to come any more


class Running:
    """`tell` reports to the hub and answers the state the session is in now. `quiet`: it is opened without
    words, to be there when somebody says something."""

    def __init__(self, agent: CodingAgent, order: Order, tell: Tell, quiet: bool = False) -> None:
        self.id = order.session
        self.agent = agent
        self.order = order
        self.tell = tell
        self.trouble: str | None = None  # '' after a good turn; None before any
        self._quiet: float | None = time.monotonic() if quiet else None
        self.up = threading.Event()  # its app shows it, or its program is gone
        self.away = False  # its work goes on outside this machine
        self._cost = 0.0
        self._closing = False
        self._over = False  # the hub has nothing more for it: when the program ends, so does the session
        self._stopped = False
        self._given: list[Given] = []
        self._unsent: list[Row] = []  # lines the hub did not get yet
        self._well = False  # its last turn was no failure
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
                env=agent.environment(order),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        self._program = order.notes / PROGRAM
        self._program.write_text(str(self._process.pid))
        self._reader = threading.Thread(target=self._listen, daemon=True)
        self._reader.start()
        threading.Thread(target=self._watch_beside, daemon=True).start()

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

    def why(self) -> str:
        """The last words of its program, for when it ended by itself."""
        return self._errors.read_text()[-1500:].strip()

    def bid_farewell(self, owner: bool) -> None:
        """Asks work that goes on elsewhere to stop. The program stays until it saw that it did."""
        if self._process.stdin:
            self._process.stdin.write(self.agent.farewell(owner) + '\n')
            self._process.stdin.flush()

    def close(self) -> None:
        """No more messages: it finishes by itself and can be woken up later."""
        self._closing = True
        if self._process.stdin:
            with contextlib.suppress(OSError):  # it was already gone
                self._process.stdin.close()

    def closing(self) -> None:
        """The runner stops: when the program ends now, that is no failure, and the session is not over."""
        self._closing = self._stopped = True

    def stop(self, wait: float = 10) -> None:
        """Ends the agent and every program it started."""
        self._closing = self._stopped = True
        for how in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self._process.pid, how)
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
                self._well = heard.took
                self._answered(heard)

    def _answered(self, heard: Heard) -> None:
        """A turn is over: that of the messages it read. When it read none, that of the first one, if it went
        wrong before that or if this agent does not tell what it read."""
        open = [one for one in self._given if not one.over]
        answered = [one for one in open if one.read] or (open[:1] if not heard.own else [])
        for one in answered:
            one.over = True

    def _jobs(self, which: str = '') -> list[str]:
        return [one.job for one in self._given if not which or getattr(one, which)]

    def _turn_over(self) -> Row:
        """`idle`, unless another message came in during the turn: then the next turn is about to start.
        An agent that does not tell what it read may have taken that message along in this turn. So when
        nothing follows, it is idle."""
        with self._count:
            waits = [one for one in self._given if not one.over]
            if not waits:
                return {'state': 'turn', 'given': self._jobs()}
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
            self._quiet = time.monotonic()
            over = all(one.over for one in self._given)
            news: Row = {'state': 'turn', 'given': self._jobs(), 'took': self._jobs('took')}
        if over and self.alive:
            self._heed(self.tell(self.id, news))

    def _heed(self, state: str) -> None:
        """What the hub answered. `closing`: nothing more will come, so the program may finish and go."""
        self._over = self._over or state == 'closing'
        if state in ('closing', 'ended', 'failed'):
            self.close()

    def _elsewhere(self, heard: Heard) -> Row:
        if heard.at_work is not None:
            return self._here(heard.at_work, heard.settled)
        if heard.away is None:
            return {}
        self.away = bool(heard.away)
        if heard.ended:
            return {'away': False, 'state': 'ended'}
        if heard.doubt:
            return {'away': True, 'state': 'waiting', 'waiting': heard.doubt}
        return {'away': True, 'state': 'working'} if self.away else {'away': False}

    def _here(self, at_work: bool, settled: list[str]) -> Row:
        """Somebody was at this session where the app shows it: spoke to it, answered it, or stopped it.
        `settled`: the questions that were closed there."""
        closed: Row = {'settled': settled} if settled else {}
        if at_work:
            self._quiet = None
            return {'state': 'working', **closed}
        with self._count:
            for one in self._given:
                one.over = True  # that turn never ends
        self._quiet = time.monotonic()
        return {'state': 'waiting', 'waiting': STOPPED, **closed}

    def _listen(self) -> None:
        for line in self._process.stdout or ():
            heard = self.agent.read(line)
            if heard.address:
                self.up.set()
            else:  # where its app shows it is no sign of a next turn
                self._heard += 1
            self._signs(heard)
            with self._telling:
                if news := self._news(heard):
                    self._heed(self._send({**news, 'took': self._jobs('took')}))
        code = self._process.wait()
        self.up.set()
        self._hear_beside()
        self._ended(code)

    def _send(self, news: Row) -> str:
        """With the lines that did not arrive before. The hub keeps how far it was told of the
        conversation, so nothing may be told past what it did not get."""
        if lines := [*self._unsent, *news.get('lines', [])]:
            news = {**news, 'lines': lines}
        state = self.tell(self.id, news)
        self._unsent = [] if state else [line for line in lines if line.get('mark')]
        return state

    def _watch_beside(self) -> None:
        while self._process.poll() is None:
            self._hear_beside()
            time.sleep(BESIDE)

    def _hear_beside(self) -> None:
        """Questions the agent took back, such as those of a part of it that it stopped. Its output does not
        tell that. When its turn was over already, this may be all it still waited for."""
        with self._telling:
            settled = [id for line in self._beside() for id in self.agent.read(line).settled]
            # A program that ended by itself failed, and is told as that.
            if not settled or self._stopped or (self._process.poll() is not None and not self._closing):
                return
            with self._count:
                at_work = self._in_turn or any(not one.over for one in self._given)
                news: Row = {'state': 'working' if at_work else 'turn', 'given': self._jobs()}
            self._heed(self.tell(self.id, {**news, 'settled': settled}))

    def _news(self, heard: Heard) -> Row:
        news: Row = {}
        if heard.lines:
            mark = {'mark': heard.mark} if heard.mark else {}
            news['lines'] = [{**line, **mark} for line in heard.lines]
        if heard.cut:
            news['cut'] = True
        if heard.address:
            news |= {'address': heard.address, 'seen_as': heard.seen_as}
        news |= self._elsewhere(heard)
        if heard.turn_over:
            # The agent counts from the start of its process; the hub adds up.
            news |= {**self._turn_over(), 'cost': max(0.0, heard.cost - self._cost)}
            self._cost = max(self._cost, heard.cost)
            self.trouble = heard.trouble
            self._quiet = time.monotonic()
        return news

    def _ended(self, code: int) -> None:
        self._program.unlink(missing_ok=True)
        with self._count:
            given, took = self._jobs(), self._jobs('took')
        # A lead goes on in a next program. What this one surely did not hear is told again then, marked.
        lost: Row = {'lost': [job for job in given if job and job not in took]} if self.order.lead else {}
        if self._over and not self._stopped:
            self.tell(self.id, {'state': 'idle', 'given': given, 'took': took})
        elif not self._closing:
            self.agent.clear(self.id)
            why = self.why() or f'The program stopped by itself ({code}).'
            if self.order.lead and self.quiet_since is not None and not self._in_turn:
                # Nothing is lost: it opens again with its conversation.
                lines = [{'kind': 'trouble', 'text': f'It was quiet, and its program ended. {why}'}]
                self.tell(self.id, {'lines': lines, 'took': took, **lost})
                return
            away = self.agent.away(self.order)
            self.tell(self.id, {'state': 'failed', 'waiting': why, 'away': away, 'took': took})
        elif lost.get('lost') or (took and not self._stopped):
            self.tell(self.id, {'took': took, **lost})


def end_left_behind(notes: Path) -> bool:
    """Ends the program that a runner which is gone left at work for this session. Whether there was one."""
    file = notes / PROGRAM
    try:
        pid = int(file.read_text() or 0)
    except FileNotFoundError:
        return False

    def there() -> bool:  # the number may be of another program by now
        return pid > 0 and notes.name in ask('ps', '-ww', '-o', 'args=', '-p', str(pid))

    for how in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(OSError):  # it ended just now
            if there():
                os.killpg(pid, how)
        until = time.monotonic() + PATIENCE
        while there() and time.monotonic() < until:
            time.sleep(0.1)
    file.unlink(missing_ok=True)  # that program may just have removed it itself
    return True
