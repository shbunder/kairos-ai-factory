"""One coding agent at work: its process, what it says, and what is said to it."""

import contextlib
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable

from kairos.runner.agents import CodingAgent, Order
from kairos.store import Row

type Tell = Callable[[str, Row], str]


class Running:
    """`tell` reports to the hub and answers the state the session is in now."""

    def __init__(self, agent: CodingAgent, order: Order, tell: Tell) -> None:
        self.id = order.session
        self.agent = agent
        self.tell = tell
        self.trouble: str | None = None  # '' after a good turn; None before any
        self.quiet_since: float | None = None
        self._cost = 0.0
        self._closing = False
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

    def say(self, text: str) -> bool:
        """False when it is no longer there to hear it."""
        if not self.alive or self._process.stdin is None:
            return False
        self.quiet_since = None
        try:
            self._process.stdin.write(self.agent.message(text) + '\n')
            self._process.stdin.flush()
        except OSError:
            return False
        self.tell(self.id, {'state': 'working'})
        return True

    def close(self) -> None:
        """No more messages: it finishes by itself and can be woken up later."""
        self._closing = True
        if self._process.stdin:
            with contextlib.suppress(OSError):  # it was already gone
                self._process.stdin.close()

    def stop(self, wait: float = 10) -> None:
        """Ends the agent and every program it started."""
        self._closing = True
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

    def _listen(self) -> None:
        for line in self._process.stdout or ():
            heard = self.agent.read(line)
            news: Row = {}
            if heard.lines:
                news['lines'] = heard.lines
            if heard.turn_over:
                # The agent counts from the start of its process; the hub adds up.
                news |= {'state': 'idle', 'cost': max(0.0, heard.cost - self._cost)}
                self._cost = max(self._cost, heard.cost)
                self.trouble = heard.trouble
                self.quiet_since = time.monotonic()
            if news and self.tell(self.id, news) in ('ended', 'failed'):
                self.close()
        code = self._process.wait()
        if not self._closing:
            why = self._errors.read_text()[-1500:].strip() or f'The program stopped by itself ({code}).'
            self.tell(self.id, {'state': 'failed', 'waiting': why})
