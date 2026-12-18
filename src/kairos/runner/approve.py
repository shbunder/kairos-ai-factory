"""Run by a coding agent when it wants to do something it may not decide itself. Asks the owner, through
the hub, and waits. Anything that goes wrong is a no."""

import json
import os
import sys
import time

import httpx

LONGEST = 11 * 3600


def owner_says(hub: httpx.Client, told: dict[str, object]) -> str:
    id = hub.post('/api/hook/permission', json=told).raise_for_status().json()['id']
    until = time.monotonic() + LONGEST
    while time.monotonic() < until:
        try:
            answer = hub.get(f'/api/hook/permission/{id}').raise_for_status().json()['answer']
        except httpx.TransportError:
            time.sleep(5)  # the hub restarts; the question is still there
            continue
        if answer is not None:
            return str(answer)
    return 'No answer in time.'


def main() -> None:
    headers = {
        **json.loads(os.environ.get('KAIROS_HEADERS') or '{}'),
        'Authorization': f'Bearer {os.environ["KAIROS_KEY"]}',
    }
    try:
        with httpx.Client(base_url=os.environ['KAIROS_ADDRESS'], headers=headers, timeout=40) as hub:
            answer = owner_says(hub, json.load(sys.stdin))
    except httpx.HTTPError as problem:
        answer = f'The owner could not be asked: {problem}'
    decision = {'behavior': 'allow'} if answer == 'Allow' else {'behavior': 'deny', 'message': answer}
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PermissionRequest', 'decision': decision}}))


if __name__ == '__main__':
    main()
