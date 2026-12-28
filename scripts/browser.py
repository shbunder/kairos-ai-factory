#!/usr/bin/env python3
"""`make browser`: puts the Chromium of the page tests in a folder of Kairos's own.

An install of Playwright removes the browsers in its own cache (~/.cache/ms-playwright) that no Playwright it
knows of still uses, so a project beside Kairos could take the browser of the checks away (KAI-398). This
folder is Kairos's alone, with one folder in it per version: a checkout that asks for another version leaves
the browser of this one in place. tests/chrome.py looks here first. Standard library only, and no sudo.
"""

import os
import subprocess
import sys
from pathlib import Path

PLAYWRIGHT = '1.58.0'  # it fixes the version of Chromium too: this one brings build 1208
FOLDER = Path.home() / '.cache' / 'kairos' / 'browser' / f'playwright-{PLAYWRIGHT}'
# where Playwright puts the program on Linux and on a Mac
PLACES = ('chromium-*/chrome-linux*/chrome', 'chromium-*/chrome-mac*/*.app/Contents/MacOS/*')


def programs() -> list[str]:
    """The browser in this folder, or nothing."""
    return [str(path) for place in PLACES for path in sorted(FOLDER.glob(place))]


def fault(program: str) -> str:
    """Why this browser does not start, in its own words; empty when it does."""
    try:
        run = subprocess.run([program, '--version'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)
    return '' if run.returncode == 0 else run.stderr.strip() or f'it ended with {run.returncode}'


def main() -> int:
    """Puts the browser there when none there starts, and returns the exit status."""
    if any(not fault(one) for one in programs()):
        print(f'The browser of the page tests is already in {FOLDER}: nothing to do.')
        return 0
    # Playwright downloads nothing when its browser is there whole, and finishes one that is there in part.
    command = ['uvx', f'playwright@{PLAYWRIGHT}', 'install', '--no-shell', 'chromium']
    try:
        done = subprocess.run(command, env={**os.environ, 'PLAYWRIGHT_BROWSERS_PATH': str(FOLDER)})
    except FileNotFoundError:
        print('uvx is not found on this machine: install uv, then run `make browser` again.', file=sys.stderr)
        return 1
    found = programs()
    if done.returncode != 0 or not found:
        print(f'Playwright did not put the browser in {FOLDER}: see what it said above.', file=sys.stderr)
        return 1
    if why := fault(found[0]):
        print(
            f'The browser is in {FOLDER}, but it does not start here: {why}\n'
            'When it lacks a library, install that, or name its folder in LD_LIBRARY_PATH. '
            'Otherwise remove the folder and run `make browser` again.',
            file=sys.stderr,
        )
        return 1
    print(f'The browser of the page tests is in {FOLDER}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
