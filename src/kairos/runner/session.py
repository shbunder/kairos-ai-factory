"""One coding agent at work: its process, what it says, and what is said to it."""

import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from kairos.runner.agents import CodingAgent, Heard, Order
from kairos.runner.machine import ask
from kairos.store import Row

NOTHING_FOLLOWS = 30.0
PATIENCE = 10.0  # for a program to end by itself, before it is killed
PROGRAM = 'program'  # in its notes while its program runs: the number of that

type Tell = Callable[[str, Row], str]


class Running:
    """`tell` reports to the hub and answers the state the session is in now."""

    def __init__(self, agent: CodingAgent, order: Order, tell: Tell) -> None:
        self.id = order.session
        self.agent = agent
        self.order = order
        self.tell = tell
        self.trouble: str | None = None  # '' after a good turn; None before any
        self.quiet_since: float | None = None
        self.away = False  # its work goes on outside this machine
        self._cost = 0.0
        self._closing = False
        self._over = False  # the hub has nothing more for it: when the program ends, so does the session
        self._stopped = False
        self._unanswered = 0  # messages it got and has not finished a turn for
        self._given: list[str] = []
        self._written = 0  # of those, how many reached its program
        self._took = 0  # and how many the agent surely took: the first ones, as it reads them in order
        self._well = False  # its last turn was no failure
        self._heard = 0
        self._count = threading.Lock()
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

    @property
    def alive(self) -> bool:
        return self._process.poll() is None and not self._closing

    def say(self, text: str, job: str = '') -> bool:
        """False when it is no longer there to hear it. `job`: the hub's name for this message."""
        if not self.alive or self._process.stdin is None:
            return False
        self.quiet_since = None
        with self._count:
            self._unanswered += 1
            self._given.append(job)
        # Before it hears: what it says of itself comes later.
        if self.tell(self.id, {'state': 'working'}) in ('ended', 'failed'):
            self._not_given()  # over for the hub: these words are for the next one
            self.close()
            return False
        with self._count:
            self._written += 1
        try:
            self._process.stdin.write(self.agent.message(text) + '\n')
            self._process.stdin.flush()
        except (OSError, ValueError):  # its program is gone, or its input was closed just now
            self._not_given()
            return False
        return True

    def _not_given(self) -> None:
        """The last message did not reach its program after all."""
        with self._count:
            self._given.pop()
            self._unanswered = max(0, self._unanswered - 1)
            self._written = len(self._given)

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

    def _signs(self, heard: Heard) -> list[str]:
        """The messages the agent surely took, as it shows now. Each turn takes at least one: so what it does
        is about the first one it did not finish a turn for, and the end of a turn is of that one."""
        with self._count:
            if heard.turn_over:
                self._well = heard.took
            if heard.took:
                done = len(self._given) - self._unanswered
                self._took = max(self._took, min(done + (not heard.turn_over), self._written))
            return self._given[: self._took]

    def _turn_over(self) -> Row:
        """`idle`, unless another message came in during the turn: then the next turn is about to start.
        An agent may also have taken that message along in this turn. So when nothing follows, it is idle."""
        with self._count:
            self._unanswered = max(0, self._unanswered - 1)
            if not self._unanswered:
                return {'state': 'turn', 'given': [*self._given]}
            timer = threading.Timer(NOTHING_FOLLOWS, self._settle, (self._heard, self._unanswered))
        timer.daemon = True
        timer.start()
        return {'state': 'working'}

    def _settle(self, heard: int, unanswered: int) -> None:
        with self._count:
            if self._heard != heard or self.away:
                return
            self._unanswered -= unanswered
            over, given = self._unanswered == 0, [*self._given]
            took = given[: self._took]
        if over and self.alive:
            self._heed(self.tell(self.id, {'state': 'turn', 'given': given, 'took': took}))

    def _heed(self, state: str) -> None:
        """What the hub answered. `closing`: nothing more will come, so the program may finish and go."""
        self._over = self._over or state == 'closing'
        if state in ('closing', 'ended', 'failed'):
            self.close()

    def _elsewhere(self, heard: Heard) -> Row:
        self.away = bool(heard.away)
        if heard.ended:
            return {'away': False, 'state': 'ended'}
        if heard.doubt:
            return {'away': True, 'state': 'waiting', 'waiting': heard.doubt}
        return {'away': True, 'state': 'working'} if self.away else {'away': False}

    def _listen(self) -> None:
        for line in self._process.stdout or ():
            heard = self.agent.read(line)
            if not heard.address:  # where its app shows it is no sign of a next turn
                self._heard += 1
            if news := self._news(heard):
                self._heed(self.tell(self.id, {**news, 'took': self._signs(heard)}))
        self._ended(self._process.wait())

    def _news(self, heard: Heard) -> Row:
        news: Row = {}
        if heard.lines:
            news['lines'] = heard.lines
        if heard.address:
            news |= {'address': heard.address, 'seen_as': heard.seen_as}
        if heard.away is not None:
            news |= self._elsewhere(heard)
        if heard.turn_over:
            # The agent counts from the start of its process; the hub adds up.
            news |= {**self._turn_over(), 'cost': max(0.0, heard.cost - self._cost)}
            self._cost = max(self._cost, heard.cost)
            self.trouble = heard.trouble
            self.quiet_since = time.monotonic()
        return news

    def _ended(self, code: int) -> None:
        self._program.unlink(missing_ok=True)
        with self._count:
            # It read its input to the end, and finished its last turn well.
            if not code and self._closing and not self._stopped and self._well:
                self._took = self._written
            took = self._given[: self._took]
        if self._over and not self._stopped:
            self.tell(self.id, {'state': 'idle', 'given': [*self._given], 'took': took})
        elif not self._closing:
            self.agent.clear(self.id)
            why = self.why() or f'The program stopped by itself ({code}).'
            away = self.agent.away(self.order)
            self.tell(self.id, {'state': 'failed', 'waiting': why, 'away': away, 'took': took})
        elif took and not self._stopped:
            self.tell(self.id, {'took': took})


def end_left_behind(notes: Path) -> bool:
    """Ends the program that a runner which is gone left at work for this session. Whether there was one."""
    file = notes / PROGRAM
    if not file.exists():
        return False
    pid = int(file.read_text() or 0)

    def there() -> bool:  # the number may be of another program by now
        return pid > 0 and notes.name in ask('ps', '-ww', '-o', 'args=', '-p', str(pid))

    for how in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(OSError):  # it ended just now
            if there():
                os.killpg(pid, how)
        until = time.monotonic() + PATIENCE
        while there() and time.monotonic() < until:
            time.sleep(0.1)
    file.unlink()
    return True
