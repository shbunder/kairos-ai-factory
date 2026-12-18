"""One coding agent at work: its process, what it says, and what is said to it."""

import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable

from kairos.runner.agents import CodingAgent, Heard, Order
from kairos.store import Row

NOTHING_FOLLOWS = 30.0
STOPPED = 'Somebody stopped it where the app shows it. It waits for what you say next.'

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
        self.tell(self.id, {'state': 'working'})  # before it hears: what it says of itself comes later
        try:
            self._process.stdin.write(self.agent.message(text) + '\n')
            self._process.stdin.flush()
        except OSError:
            return False
        return True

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
        if over and self.alive:
            self._heed(self.tell(self.id, {'state': 'turn', 'given': given}))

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

    def _here(self, at_work: bool, settled: float) -> Row:
        """Somebody was at this session where the app shows it: spoke to it, answered it, or stopped it.
        `settled`: how many seconds ago, as the hub has another clock."""
        since = {'settled': max(0.0, time.time() - settled)} if settled else {}
        if at_work:
            self.quiet_since = None
            return {'state': 'working', **since}
        with self._count:
            self._unanswered = 0  # that turn never ends
        self.quiet_since = time.monotonic()
        return {'state': 'waiting', 'waiting': STOPPED, **since}

    def _listen(self) -> None:
        for line in self._process.stdout or ():
            heard = self.agent.read(line)
            if not heard.address:  # where its app shows it is no sign of a next turn
                self._heard += 1
            news: Row = {}
            if heard.lines:
                news['lines'] = heard.lines
            if heard.address:
                news |= {'address': heard.address, 'seen_as': heard.seen_as}
            news |= self._elsewhere(heard)
            if heard.turn_over:
                # The agent counts from the start of its process; the hub adds up.
                news |= {**self._turn_over(), 'cost': max(0.0, heard.cost - self._cost)}
                self._cost = max(self._cost, heard.cost)
                self.trouble = heard.trouble
                self.quiet_since = time.monotonic()
            if news:
                self._heed(self.tell(self.id, news))
        code = self._process.wait()
        if self._over and not self._stopped:
            self.tell(self.id, {'state': 'idle', 'given': [*self._given]})
        elif not self._closing:
            why = self._errors.read_text()[-1500:].strip() or f'The program stopped by itself ({code}).'
            away = self.agent.away(self.order)
            self.tell(self.id, {'state': 'failed', 'waiting': why, 'away': away})
