"""Run by a coding agent when it wants to do something it may not decide itself. Asks the owner, through
the hub, and waits. Anything that goes wrong is a no, except a hub that is away for a moment: the question
waits for it.

In the file that is its argument it notes that it waits for an answer, so that the runner leaves the agent
alone meanwhile, and when that is over. It also notes when the agent wants no answer any more: the agent ends
this program then, and only this program knows the hub's name for the question."""

import contextlib
import json
import os
import signal
import sys
import time
from typing import Any

import httpx

from kairos.runner.agents import claude_window

LONGEST = 11 * 3600
PAUSE = 5.0  # between two asks while the hub is away


class Gone(Exception):
    """The agent does not want an answer any more."""


class Question:
    def __init__(self, told: dict[str, Any], notes: str) -> None:
        self.told, self.notes = told, notes
        self._waits = self._gone = False
        self._agent = (
            os.getppid()
        )  # the agent that asked: when it is gone, nobody waits for the answer any more
        signal.signal(signal.SIGTERM, self._stop)

    def _stop(self, *_: Any) -> None:
        self._gone = True
        if self._waits:  # else its name is still to come, and somebody has to note that it is over
            self._waits = False
            raise Gone

    def _withdrawn(self, id: str) -> None:
        self._note(claude_window.WITHDRAWN, id)

    def _note(self, what: str, id: str) -> None:
        claude_window.keep(self.notes, {**self.told, 'hook_event_name': what, 'ask': id})

    def answer(self, hub: httpx.Client) -> str | None:
        """None when the hub says the question needs no answer any more: then this has no say in it."""
        id = str(hub.post('/api/hook/permission', json=self.told).raise_for_status().json()['id'])
        with contextlib.suppress(OSError):  # a full disk does not keep the owner from being asked
            self._note(claude_window.ASKED, id)
        try:
            self._waits = True
            if self._gone:
                raise Gone
            heard = _heard(hub, id, self._agent)
            self._waits = False
        except (Gone, httpx.HTTPError):
            self._withdrawn(id)
            raise
        if heard is None:
            self._withdrawn(id)
            return 'No answer in time.'
        with contextlib.suppress(OSError):
            self._note(claude_window.ANSWERED, id)
        if heard.get('settled'):
            return None
        return str(heard['answer'])


def _heard(hub: httpx.Client, id: str, agent: int) -> dict[str, Any] | None:
    """The owner's answer, or None when there is none in time. Raises `Gone` when the agent that asked has
    ended: a program left without its parent is re-parented, and the question is then nobody's. Only the
    hub's own refusal ends the wait with an error; a hub that restarts, or a proxy in front of it that fails
    or shows a page, is waited for."""
    until = time.monotonic() + LONGEST
    while time.monotonic() < until:
        if os.getppid() != agent:
            raise Gone
        try:
            answer = hub.get(f'/api/hook/permission/{id}')
            answer.raise_for_status()
            heard = answer.json()
        except httpx.TransportError:
            time.sleep(PAUSE)  # the hub restarts; the question is still there
            continue
        except httpx.HTTPStatusError as problem:
            if problem.response.status_code < 500 and _hub_words(problem.response):
                raise
            time.sleep(PAUSE)  # a 5xx, or a page of a proxy or a sign-in: the question is still there
            continue
        if heard.get('settled') or heard['answer'] is not None:
            return dict(heard)
    return None


def _hub_words(answer: httpx.Response) -> bool:
    """Whether the answer is the hub's own JSON. A page of a proxy or of a sign-in is not."""
    try:
        return isinstance(answer.json(), dict)
    except ValueError:
        return False


def main() -> None:
    headers = {
        **json.loads(os.environ.get('KAIROS_HEADERS') or '{}'),
        'Authorization': f'Bearer {os.environ["KAIROS_KEY"]}',
    }
    try:
        with httpx.Client(base_url=os.environ['KAIROS_ADDRESS'], headers=headers, timeout=40) as hub:
            answer = Question(json.load(sys.stdin), sys.argv[1]).answer(hub)
    except Gone:
        return
    except httpx.HTTPError as problem:
        answer = f'The owner could not be asked: {problem}'
    if answer is None:
        return
    decision = {'behavior': 'allow'} if answer == 'Allow' else {'behavior': 'deny', 'message': answer}
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PermissionRequest', 'decision': decision}}))


if __name__ == '__main__':
    main()
