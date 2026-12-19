"""The seam between the runner and a coding agent.

The runner knows folders, branches and the hub. A coding agent knows how to start one program, how to
talk to it and how to read what it says. Another agent (Codex, OpenCode...) is one more module with a
class that has these methods, and one line in `AGENTS`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kairos.store import Row


@dataclass(frozen=True)
class Order:
    """Everything one session needs, the same for every coding agent."""

    session: str
    name: str  # as people call it, also in the agent's own app
    role: str
    role_text: str
    folder: Path  # where it works
    notes: Path  # a private folder of its own, outside the code
    hub: str
    key: str = field(repr=False)
    headers: dict[str, str] = field(repr=False)
    environment: dict[str, str] = field(repr=False)
    model: str = ''
    permission_mode: str = 'auto'
    resume: bool = False
    first: str = ''  # what it was asked when it began
    lead: bool = False  # people talk to it, and it only reads: no shell, no editor
    reads_only: bool = (
        False  # it changes nothing, so it only reads too: as a lead, without the rest of a lead
    )
    # How far the hub was told of its conversation: a `mark`. '': nothing yet. None: that is not known.
    told: str | None = None
    scheduled: bool = False  # nobody reads along, and nothing of what it does in its folder is kept
    most_cost: float = 0  # in dollars, as the agent counts it; it stops by itself there. 0: no such limit
    colour: str = ''  # by which people know it, where its own app has colours
    show: bool = False  # as a session its owner also sees in the agent's own app, where that can be


@dataclass
class Heard:
    """What one line of the agent's output means."""

    lines: list[Row] = field(default_factory=list)  # {kind: said | tool | trouble | typed, text}
    # `typed`: a person said this to it in the agent's own app. With `unread`: and the agent never saw it.
    mark: str = ''  # what the agent's own record of the conversation knows this line by
    cut: bool = False  # its program before this one ended while it still had to answer such words
    turn_over: bool = False
    read: list[str] = field(default_factory=list)  # the agent read these messages just now, by their ids
    took: bool = False  # the agent itself did or said this, with all that it had read before
    own: bool = False  # with `turn_over`: the agent began that turn by itself, so it answers no message
    cost: float = 0  # what this process has cost so far, in dollars
    address: str = ''  # where the agent's own app shows this session, and the name it has there
    seen_as: str = ''
    trouble: str = ''  # something wrong with the machine's sign-in, for its owner
    away: bool | None = None  # its work goes on, or may go on, outside this machine; None: nothing new
    doubt: str = ''  # with `away`: why that cannot be known now, and what the owner can do
    at_work: bool | None = None  # somebody spoke to it, or answered or stopped it, where the app shows it
    settled: list[str] = field(default_factory=list)  # the hub's names of questions it needs no answer to
    ended: bool = False  # it was asked to stop, and it did


class CodingAgent(Protocol):
    id: str
    far: bool  # it works outside this machine, and goes on there when its program here ends
    weighs: int  # how much memory one that is open and quiet takes here, in MB

    def there(self) -> bool:
        """Is it installed on this machine?"""
        ...

    def command(self, order: Order) -> list[str]:
        """The program and its options. It reads messages from its input until that closes."""
        ...

    def shows(self) -> bool:
        """Can a session here be seen in the agent's own app?"""
        ...

    def environment(self, order: Order) -> dict[str, str]: ...

    def message(self, text: str, id: str) -> str:
        """One message from a person, as a line for its input. `id`: a uuid, by which `read` names it once the
        agent read it. An agent that cannot tell never names it: then its words are told again, marked."""
        ...

    def read(self, line: str) -> Heard: ...

    def beside(self, order: Order) -> Callable[[], list[str]]:
        """What its helpers note beside its output from now on, such as that it took a question back: each
        call gives the new lines, for `read`. Asked before the program starts."""
        ...

    def away(self, order: Order) -> bool:
        """May its work still go on outside this machine? Also when its program here has ended. Such a
        session is not over, and only its program can say when it is."""
        ...

    def farewell(self, owner: bool) -> str:
        """A line for its input while it is `away`: the work there is to stop, and the program ends once it
        sees that it did. `owner`: the owner asks, who may know what cannot be seen from here."""
        ...

    def clear(self, session: str) -> None:
        """Closes what a runner that is gone left open of this session on this machine, beside its program."""
        ...

    def state(self) -> Row:
        """The machine's sign-in and plan: signed_in_until, plan, version, trouble, and `shows`: whether
        its sessions can be seen in the agent's own app."""
        ...

    def connect(self, address: str, key: str) -> None:
        """Gives the sessions a person opens on this machine the factory's tools, from now on. The key
        goes where this agent keeps its secrets, and never on a command line."""
        ...

    def others(self) -> list[Row] | None:
        """Sessions a person opened on this machine: id, name, state, waiting, folder, started. None when
        it cannot be told now: then nothing is taken to be over."""
        ...


def agents() -> dict[str, CodingAgent]:
    from kairos.runner.agents.claude_cloud import ClaudeCloud
    from kairos.runner.agents.claude_code import ClaudeCode

    return {agent.id: agent for agent in (ClaudeCode(), ClaudeCloud())}
