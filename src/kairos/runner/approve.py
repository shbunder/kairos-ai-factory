"""Run by a coding agent when it wants to do something it may not decide itself. Asks the owner, through
the hub, and waits. Anything that goes wrong is a no.

With a file as argument it notes there what becomes of this one question. Only this program knows that: the
hub's name for it, the owner's answer, and that the agent ends this program when somebody says no, or stops
it, in the agent's own window."""

import json
import os
import signal
import sys
import time
from typing import Any

import httpx

from kairos.runner.agents import claude_seen

LONGEST = 11 * 3600


class Gone(Exception):
    """The agent does not want an answer any more."""


class Question:
    def __init__(self, told: dict[str, Any], notes: str) -> None:
        self.told, self.notes = told, notes
        self._waits = self._gone = False
        signal.signal(signal.SIGTERM, self._stop)

    def _stop(self, *_: Any) -> None:
        self._gone = True
        if self._waits:  # else its name is still to come, and somebody has to note that it is over
            self._waits = False
            raise Gone

    def _note(self, what: str, id: str, **more: Any) -> None:
        if self.notes:
            claude_seen.keep(self.notes, {**self.told, 'hook_event_name': what, 'ask': id, **more})

    def answer(self, hub: httpx.Client) -> str | None:
        """None when somebody answered in the agent's own window: then this has no say in it."""
        id = str(hub.post('/api/hook/permission', json=self.told).raise_for_status().json()['id'])
        self._note(claude_seen.ASKED, id)
        try:
            self._waits = True
            if self._gone:
                raise Gone
            heard = _heard(hub, id)
            self._waits = False
        except (Gone, httpx.HTTPError):
            self._note(claude_seen.WITHDRAWN, id)
            raise
        if heard is None:
            self._note(claude_seen.WITHDRAWN, id)
            return 'No answer in time.'
        if heard.get('settled'):
            return None
        self._note(claude_seen.ANSWERED, id, allowed=heard['answer'] == 'Allow')
        return str(heard['answer'])


def _heard(hub: httpx.Client, id: str) -> dict[str, Any] | None:
    until = time.monotonic() + LONGEST
    while time.monotonic() < until:
        try:
            heard = hub.get(f'/api/hook/permission/{id}').raise_for_status().json()
        except httpx.TransportError:
            time.sleep(5)  # the hub restarts; the question is still there
            continue
        if heard.get('settled') or heard['answer'] is not None:
            return dict(heard)
    return None


def main() -> None:
    headers = {
        **json.loads(os.environ.get('KAIROS_HEADERS') or '{}'),
        'Authorization': f'Bearer {os.environ["KAIROS_KEY"]}',
    }
    try:
        with httpx.Client(base_url=os.environ['KAIROS_ADDRESS'], headers=headers, timeout=40) as hub:
            answer = Question(json.load(sys.stdin), ''.join(sys.argv[1:2])).answer(hub)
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
