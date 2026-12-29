"""Needs: the words a ticket needs of a machine, and the words a machine answers to.

A need is one plain word: a system (`macos`, `linux`) or the name of a program (`xcodebuild`, `docker`).
A session starts only on a machine that has every need of its ticket. A command step that names its own needs
goes by those instead (`of_command`). The hub knows no list of needs: the words in use are those that the
projects and tickets name. Only the error type is shared, so the runner may import it.
The one word that names nothing is `any`: a ticket with it runs on any machine, whatever its area needs.
One word names no program and no system either: `machine`. It says that the ticket runs on a machine of the
factory and never in a place outside them, because its workers must ask the owner,
and a session there has none of the factory's tools. It says nothing of which machine, so no machine is
asked for it, and it may stand beside other needs (KAI-397).
"""

import platform
import re
import shutil
from collections.abc import Iterable, Mapping
from typing import Any

from kairos.errors import Refused

WORD = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}')  # a plain name: no path, no space, no shell sign
ANY = 'any'  # said in place of needs: any machine will do. No machine is asked for it
MACHINE = 'machine'  # a machine of the factory, never a place outside them. No machine is asked for it
NO_PROGRAM = (ANY, MACHINE)  # the words that are no program and no system
MOST = 20  # needs of one ticket, or of one area
TOTAL = 500  # words in use in all: a machine is asked about no more, and its answer lists no more


def plain(word: Any) -> bool:
    """Whether a word is a need: text, one plain name, and nothing before or after it."""
    return type(word) is str and WORD.fullmatch(word) is not None


def check(words: Any) -> None:
    """A refusal in the words a person or an agent gave: a list of plain names, at most MOST."""
    if type(words) is not list or len(words) > MOST or not all(plain(word) for word in words):
        raise Refused(
            'A need is a plain name: a system such as linux or macos, or a program such as docker. It has no'
            f' spaces, slashes or dots at the ends, and there are at most {MOST}.'
        )
    if ANY in words and len(words) > 1:
        raise Refused(f'The need {ANY} stands alone: it says that any machine will do.')


def check_areas(areas: Any) -> None:
    """Each area is a name of text that holds a list of needs; an empty list holds none."""
    if type(areas) is not dict or not all(type(name) is str and name.strip() for name in areas):
        raise Refused('The setting areas holds, for each area, the needs its tickets take over.')
    for words in areas.values():
        check(words)


def said_of(settings: Mapping[str, Any], ticket: Mapping[str, Any]) -> list[str]:
    """The words a ticket goes by: its own needs, when it has any, else the needs of its area. A ticket's own
    needs take the place of its area's, they do not add to them."""
    return list(ticket.get('needs') or (settings.get('areas') or {}).get(ticket.get('area') or '', []))


def of(settings: Mapping[str, Any], ticket: Mapping[str, Any]) -> list[str]:
    """What a machine must have for a ticket (`said_of`). `any` and `machine` are none: nothing is left of
    them here, so no machine is asked for them and no question about them goes to the owner."""
    return [word for word in said_of(settings, ticket) if word not in NO_PROGRAM]


def on_machine(settings: Mapping[str, Any], ticket: Mapping[str, Any]) -> bool:
    """Whether every worker on this ticket runs on a machine, never in a place outside them (`MACHINE`)."""
    return MACHINE in said_of(settings, ticket)


def of_command(settings: Mapping[str, Any], ticket: Mapping[str, Any], step: Mapping[str, Any]) -> list[str]:
    """What a command step needs: its own needs, when it names any, whatever its ticket needs; else those of
    the ticket. A ticket that only a Mac can build may have its check run on Linux."""
    return [word for word in step.get('needs') or of(settings, ticket) if word not in NO_PROGRAM]


def said(settings: Mapping[str, Any], ticket: Mapping[str, Any]) -> bool:
    """Whether somebody said where a ticket can run: it has needs of its own (`any` too), or its area is
    listed in the project's areas. One listed with no needs says any machine; one not listed says nothing."""
    return bool(ticket.get('needs')) or (ticket.get('area') or '') in (settings.get('areas') or {})


def in_use(store: Any) -> list[str]:
    """Every word that a project's areas or a ticket names, each once, in order: what a machine is asked."""
    words: set[str] = set()
    for row in store.all('SELECT settings FROM projects'):
        words |= {word for ws in (row['settings'].get('areas') or {}).values() for word in ws}
        for spec in (row['settings'].get('phases') or {}).values():  # a command step names its own needs
            steps = spec.get('steps', [spec])
            words |= {word for step in steps for word in step.get('needs') or []}
    for row in store.all('SELECT needs FROM tickets WHERE needs != ?', '[]'):
        words |= set(row['needs'])
    return sorted(word for word in words if plain(word) and word not in NO_PROGRAM)[:TOTAL]


def system_word() -> str:
    """The system of this machine as a need: `macos` or `linux`, and the lower-case name of any other."""
    return {'darwin': 'macos'}.get(platform.system().lower(), platform.system().lower())


def has(words: Iterable[Any], environment: Mapping[str, str]) -> list[str]:
    """Which of these words this machine has: its system, or a program of that name on the path its sessions
    get. It only looks: no program is run, and a word that is not a plain name is left out."""
    path = environment.get('PATH', '')
    system = system_word()
    found = []
    for word in dict.fromkeys(words):
        if not plain(word):
            continue
        if word == system or (path and shutil.which(word, path=path)):
            found.append(word)
    return found
