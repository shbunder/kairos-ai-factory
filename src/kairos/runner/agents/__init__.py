"""The seam between the runner and a coding agent.

The runner knows folders, branches and the hub. A coding agent knows how to start one program, how to
talk to it and how to read what it says. Another agent (Codex, OpenCode...) is one more module with a
class that has these methods, and one line in `AGENTS`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Protocol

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
    environment: dict[str, str] = field(repr=False)  # all the session is given: Config.session_environment
    model: str = ''
    effort: str = ''  # one of projects.EFFORTS; '' is the agent's own default
    permission_mode: str = 'auto'
    resume: bool = False
    first: str = ''  # what it was asked when it began
    lead: bool = False  # it is the orchestrator, which only reads: no shell, no editor
    reads_only: bool = False  # a challenger: it changes nothing, and reads the files of `commit` only
    commit: str = ''  # with `reads_only`: the commit of the repository whose files it reads (see reading.py)
    scheduled: bool = False  # nobody reads along, and nothing of what it does in its folder is kept
    most_cost: float = 0  # in dollars, as the agent counts it; it stops by itself there. 0: no such limit
    main: Path | None = None  # the runner's own clone of the project: the memory of main is read from it
    main_ref: str = ''  # what of that clone is main: `origin/<base>`, as the runner last fetched it


@dataclass
class Heard:
    """What one line of the agent's output means."""

    lines: list[Row] = field(default_factory=list)  # {kind: said | tool | trouble, text}
    mark: str = ''  # what the agent's own record of the conversation knows this line by
    turn_over: bool = False
    read: list[str] = field(default_factory=list)  # the agent read these messages just now, by their ids
    took: bool = False  # the agent itself did or said this, with all that it had read before
    own: bool = False  # with `turn_over`: the agent began that turn by itself, so it answers no message
    # With `turn_over`: a limit or a person cut that turn off. Apart from `took`: its words were read.
    cut: bool = False
    cost: float = 0  # in dollars: what the agent counts for the session, from its first start
    address: str = ''  # where the agent's own app shows this session, and the name it has there
    seen_as: str = ''
    trouble: str = ''  # something wrong with the machine's sign-in, for its owner
    away: bool | None = None  # its work goes on, or may go on, outside this machine; None: nothing new
    doubt: str = ''  # with `away`: why that cannot be known now, and what the owner can do
    settled: list[str] = field(default_factory=list)  # the hub's names of questions it needs no answer to
    asked: list[str] = field(default_factory=list)  # the same names: it waits for the answers to these now
    answered: list[str] = field(default_factory=list)  # and it has the answers to these
    ended: bool = False  # it was asked to stop, and it did
    result: dict[str, Any] = field(default_factory=dict)  # a cloud session's result or findings, or why none


class CodingAgent(Protocol):
    id: str
    far: bool  # it works outside this machine, and goes on there when its program here ends
    place: str  # with `far`: what that place is called, for the owner; '' when it works on this machine
    has: tuple[str, ...]  # with `far`: the needs that place has, as plain words (see kairos.needs)
    # What the owner can choose for it on the settings page: `models`, each with the `id` its program
    # takes and the `name` people know, and `efforts`, those of projects.EFFORTS it takes.
    offers: ClassVar[Row]

    def there(self) -> bool:
        """Is it installed on this machine?"""
        ...

    def command(self, order: Order) -> list[str]:
        """The program and its options. It reads messages from its input until that closes."""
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

    def reason_of(self, text: str) -> str:
        """Why a session that failed with these last words of its program failed: `sign_in`, `plan`, or ''
        when the agent does not know. The hub acts on the word only; see FAILED_FOR in the hub's
        floor/sessions.py."""
        ...

    def farewell(self, owner: bool) -> str:
        """A line for its input while it is `away`: the work there is to stop, and the program ends once it
        sees that it did. `owner`: the owner asks, who may know what cannot be seen from here."""
        ...

    def state(self, environment: dict[str, str]) -> Row:
        """The machine's sign-in and plan: signed_in_until, plan, version, trouble. Asked with `environment`,
        what a session is given."""
        ...

    def connect(self, address: str, key: str) -> None:
        """Gives the sessions a person opens on this machine the factory's tools, from now on. The key
        goes where this agent keeps its secrets, and never on a command line."""
        ...

    def others(self, environment: dict[str, str]) -> list[Row] | None:
        """Sessions a person opened on this machine: id, name, state, waiting, folder, started. None when
        it cannot be told now: then nothing is taken to be over. Asked with `environment`, as for `state`."""
        ...


def agents() -> dict[str, CodingAgent]:
    from kairos.runner.agents.claude_cloud import ClaudeCloud
    from kairos.runner.agents.claude_code import ClaudeCode

    return {agent.id: agent for agent in (ClaudeCode(), ClaudeCloud())}
