"""When a session starts in a project of the factory, tells it so. Otherwise, or when anything is wrong,
it says nothing: a factory that is away never stands in the way."""

import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request


def main() -> None:
    told = json.load(sys.stdin)
    address, key = (os.environ.get(f'CLAUDE_PLUGIN_OPTION_{name}', '') for name in ('ADDRESS', 'KEY'))
    git = ['git', '-C', told.get('cwd') or '.', 'remote', 'get-url', 'origin']
    repo = subprocess.run(git, capture_output=True, text=True, timeout=3, check=False).stdout.strip()
    if not (address and key and repo):
        return
    url = f'{address.rstrip("/")}/api/agent/project?{urllib.parse.urlencode({"repo": repo})}'
    headers = {'Authorization': f'Bearer {key}', 'User-Agent': 'kairos-start'}
    ask = urllib.request.Request(url, headers=headers)  # noqa: S310 - the owner's own address
    with urllib.request.urlopen(ask, timeout=3) as answer:  # noqa: S310
        project = json.load(answer)
    print(
        f'This repository is the project "{project["name"]}" (id {project["id"]}) in the factory Kairos. '
        'Its tickets, documents and decisions are there, behind the kairos tools, and not in the repository. '
        f'Your session id, for claim_ticket and ask_owner, is {told.get("session_id", "")}.'
    )


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        sys.exit(0)
