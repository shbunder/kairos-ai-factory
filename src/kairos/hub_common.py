"""What the hub's routes share: the body of a request, the text, and who is asking."""

from typing import Annotated, Any

from fastapi import Body, Depends, Request
from pydantic import BeforeValidator

from kairos.door import Door
from kairos.errors import Refused
from kairos.given import whole
from kairos.who import Who

LONGEST_ASK = 20_000


TEXT = {'text': str}


# The body of every request that has one, so what `whole` puts right is right in each route.
type Json = Annotated[dict[str, Any], Body(), BeforeValidator(whole)]
type JsonOrNone = Annotated[dict[str, Any] | None, Body(), BeforeValidator(whole)]


def _counted(request: Request, door: Door) -> None:
    """Keeps for the answer how far the news was before anything was read for it; `_Headers` in hub.py sends
    it. So the page knows which of its answers are older than its connection for news. Only for who may come
    in: to anybody else the count would tell how busy the factory is."""
    request.state.news = door.store.count


def _owner(door: Door) -> Any:
    def check(request: Request) -> Who:
        who = door.who(request)
        who.only_owner('do this')
        _counted(request, door)
        return who

    return Depends(check)


def _person(door: Door) -> Any:
    """The owner, or somebody invited. What they may do in which project is said where it is done: whatever
    is opened this way goes through `may_use` or `may_change`."""

    def check(request: Request) -> Who:
        who = door.who(request)
        if not who.invited:
            who.only_owner('do this')
        _counted(request, door)
        return who

    return Depends(check)


def _runner(door: Door) -> Any:
    def check(request: Request) -> str:
        who = door.who(request)
        if who.kind != 'machine':
            raise Refused("This needs a machine's key.", 403)
        if who.bound:  # a runner hears of every project, and which work goes there is not said yet
            raise Refused('Only machines of the owner work for the factory yet.', 403)
        return who.name

    return Depends(check)


def _may_hear(who: Who, project: str) -> bool:
    """'' is the whole factory and '*' is everything: neither names a project."""
    return project in ('', '*') or who.sees(project)
