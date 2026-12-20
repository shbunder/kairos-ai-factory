"""Connects the coding agent on this machine to the factory, for the sessions its owner opens by hand.

The person at the machine asks for this, with a key they made for it. The machine's own key cannot: it
only takes work. Before anything changes here, the key is tried the way such a session will use it.
"""

import httpx

from kairos.errors import Refused
from kairos.runner.agents import CodingAgent
from kairos.runner.config import a_key, an_address, without
from kairos.runner.run import plain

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
            _good(hub.get('/api/agent/key')).json()  # a factory answers with its words, as JSON
            tools = _good(hub.post('/mcp/', json=LOOK))
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as problem:
        raise Refused(without(plain(problem, retrying=False), key)) from None
    if '"isError":true' in tools.text.replace(' ', ''):
        raise Refused(f'The factory at {address} does not show its projects to this key.')


def _good(answer: httpx.Response) -> httpx.Response:
    """What is not a success is raised as the library raises it, so what a person is shown is `plain`'s."""
    if answer.is_success:
        return answer
    raise httpx.HTTPStatusError(f'{answer.status_code}', request=answer.request, response=answer)
