"""What the runner prints, written by a thread of its own. A terminal or a pipe that takes no more text (a
window that is held, a program that no longer reads) then holds up that thread only: never the work, and never
the end of the runner. Lines that find no room are lost, and how many is said once text goes out again."""

import atexit
import contextlib
import io
import os
import select
import sys
import threading
import time
from collections import deque

KEPT = 200  # the most pieces (a line, or one traceback) that wait to be written; what comes after is lost
LAST = 1.0  # seconds at the end of the program for what still waits


class Output(io.TextIOBase):
    """Stands in for `sys.stdout` or `sys.stderr`. It writes to the file itself, past Python's own buffer: a
    thread that stands still while it holds that buffer keeps the program from ending."""

    def __init__(self, file: int) -> None:
        """`file`: the number of the open file it writes to."""
        self._file = file
        self._begun = threading.local()  # what each thread wrote of a line that is not whole yet
        self._change = threading.Condition()
        self._waiting: deque[tuple[str, int]] = deque()  # each with the number of lines it stands for
        self._lost = 0
        self._writing = False
        self._over = False
        threading.Thread(target=self._write_out, daemon=True).start()

    def writable(self) -> bool:
        """Always: what cannot go out is counted, not refused."""
        return True

    def write(self, text: str) -> int:
        """Takes the text and returns at once. Only whole lines go on, so two threads never share one."""
        whole, end, rest = (getattr(self._begun, 'text', '') + text).rpartition('\n')
        self._begun.text = rest
        if end:
            self._add(whole + end)
        return len(text)

    def flush(self) -> None:
        """Does not wait: `finish` does, once, at the end of the program."""
        if not self._over and (rest := getattr(self._begun, 'text', '')):
            self._begun.text = ''
            self._add(rest)

    def _add(self, text: str) -> None:
        if self._over:  # Python is ending, and the lock may be held by a thread that is gone
            return
        lines = text.count('\n') or 1
        with self._change:
            if len(self._waiting) < KEPT:
                self._waiting.append((text, lines))
                self._change.notify_all()
            else:
                self._lost += lines

    def _write_out(self) -> None:
        while True:
            with self._change:
                self._writing = False
                self._change.notify_all()
                self._change.wait_for(lambda: self._waiting)
                text, lines = self._waiting.popleft()
                self._writing = True
            written = self._put(text)
            with self._change:
                if not written:
                    self._lost += lines
                elif self._lost:  # it takes text again: said where the lines are missing
                    said = f'kairos: lines lost here, as the output took no more text: {self._lost}\n'
                    self._waiting.append((said, self._lost))
                    self._lost = 0

    def _put(self, text: str) -> bool:
        left = text.encode('utf-8', 'backslashreplace')
        while left:
            try:
                left = left[os.write(self._file, left) :]
            except BlockingIOError:  # another program made this terminal one that does not wait
                select.select([], [self._file], [])
            except OSError:  # nobody is there any more
                return False
        return True

    def finish(self, until: float) -> None:
        """The last lines get until then to go out. After it nothing is written, and nothing waits."""
        with self._change:
            self._change.wait_for(
                lambda: not self._waiting and not self._writing, max(0.0, until - time.monotonic())
            )
        self._over = True


def never_waits() -> None:
    """From here to the end of this program, nothing it prints can hold it up."""
    files: list[int] = []
    for stream in (sys.stdout, sys.stderr):
        try:
            files.append(stream.fileno())
        except (AttributeError, OSError, ValueError):  # no output at all, or one that is no file
            return
    out = Output(files[0])
    # One terminal or one log for both: one writer, so that the lines keep their order.
    same = os.path.samestat(os.fstat(files[0]), os.fstat(files[1]))
    err = out if same else Output(files[1])
    with contextlib.suppress(OSError, ValueError):
        sys.stdout.flush()
    sys.stdout, sys.stderr = out, err

    def finish() -> None:
        until = time.monotonic() + LAST
        for one in {out, err}:
            one.finish(until)

    atexit.register(finish)
