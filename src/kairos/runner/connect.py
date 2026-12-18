"""Connects the coding agent on this machine to the factory, for the sessions its owner opens by hand.

The person at the machine asks for this, with a key they made for it. The machine's own key cannot: it
only takes work. Before anything changes here, the key is tried the way such a session will use it.
"""

import json

import httpx

from kairos.errors import Refused
from kairos.runner.agents import CodingAgent
from kairos.runner.config import a_key, an_address, without

ACCEPT = {'Accept': 'application/json, text/event-stream'}
LOOK = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'project', 'arguments': {}}}


def connect(address: str, key: str, agents: dict[str, CodingAgent]) -> None:
    here = [agent for agent in agents.values() if agent.there()]
    if not here:
        raise Refused(f'None of these is on this machine: {", ".join(agents)}. Install it first.')
    address, key = an_address(address), a_key(key)
    try_key(address, key)
    for agent in here:
        agent.connect(address, key)


def try_key(address: str, key: str) -> None:
    """Without the runner's own headers: a session opened by hand does not send them either."""
    headers = {'Authorization': f'Bearer {key}', **ACCEPT}
    try:
        with httpx.Client(base_url=address, headers=headers, timeout=20) as hub:
            _good(address, key, hub.get('/api/agent/key'))
            tools = _good(address, key, hub.post('/mcp/', json=LOOK))
    except (httpx.HTTPError, httpx.InvalidURL) as problem:
        raise Refused(f'The factory at {address} cannot be asked: {without(str(problem), key)}') from None
    if '"isError":true' in tools.text.replace(' ', ''):
        raise Refused(f'The factory at {address} does not show its projects to this key.')


def _good(address: str, key: str, answer: httpx.Response) -> httpx.Response:
    if answer.is_success:
        return answer
    try:
        said = answer.json()['said']
    except (json.JSONDecodeError, KeyError, TypeError):
        raise Refused(
            f'{address}{answer.request.url.path} answers {answer.status_code}, and not as a factory does. '
            'Either the factory runs an older Kairos, or a sign-in stands in front of it: /mcp and '
            '/api/agent must be open to programs. See "From outside" in docs/install.md.'
        ) from None
    raise Refused(f'The factory did not take this key: {without(str(said), key)}')
