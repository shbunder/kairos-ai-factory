# Another coding agent than Claude Code

The hub does not know which agent does the work. It only says `claude-code`, or another name, in a project's settings (`agent`, or `runs` for one of its agents), and picks a machine that has it.

An agent is one class with the methods of `CodingAgent` in [`src/kairos/runner/agents/__init__.py`](../src/kairos/runner/agents/__init__.py):

| Method | Answers |
|---|---|
| `there` | Is it installed here? |
| `command`, `environment` | How to start it, from an `Order`: role, folder, key, model, effort, go on or begin, and whether it is the orchestrator (`lead`), which only reads: no shell and no editor. `most_cost`: the amount at which the agent stops by itself, for a session on a schedule. `order.environment` is the session's list (see *What a session gets* in `how-it-works.md`), not the runner's environment |
| `message` | How a person's words go to its input, with an id for them |
| `read` | What a line of its output means: words, a tool, the end of a turn, which messages the agent read (by their ids), whether the agent itself did this, whether the turn was one it began by itself, the cost, and the address and name its own app shows the session under |
| `beside` | What its helpers note beside its output, such as that it took a question back: lines for `read` |
| `far`, `place`, `away` | Does it work outside this machine, and what is that place called (`place`, shown to the owner as *<place>, through <machine>*)? And for one session: may that work still go on, also when its program here has ended? Kairos keeps such a session and its ticket until its program says that the work is over. A program that works outside the machine never runs the orchestrator or a challenge, which need the factory's tools. Of the Horae it runs only jobs of the catalogue that do without them: `order.scheduled` is then set, and its `result` holds `findings` or `missing` (see *Where work runs* in `how-it-works.md`) |
| `offers` | What the owner can choose for it in the menus of the settings page: its models, and which of Kairos's words for effort it takes (`EFFORTS` in `projects.py`) |
| `farewell` | A line for its input while its work goes on elsewhere: that is to stop, and the program ends once it sees that it did |
| `state` | The machine's sign-in and how full the plan is |
| `connect` | Gives the sessions a person opens here the factory's tools, with a key they made. The key goes where the agent keeps its secrets, never on a command line |
| `others` | Sessions somebody opened by hand; `None` when it cannot tell now |

`claude_cloud.py` is a second one: Claude Code in Claude's cloud.

Add the class in a module beside `claude_code.py` and name it in `agents()`. A machine offers it once its `runner.toml` names it under `agents`. It gets the factory's tools over MCP, at the address and with the key in the `Order`. `tests/fake_claude.py` shows how to test it without a model.

## What Claude's cloud has

Seen in one session, on 2026-12-22, a cloud session on the branch `story/KAI-325`. Not a promise for other sessions.
The runner says so to the hub as the needs that place has: `has` in `src/kairos/runner/agents/claude_cloud.py`,
`linux`, `node`, `uv` and `browser`. A ticket with only those needs may go there (docs/how-it-works.md, *Where work
runs*).

- System: Ubuntu 24.04, 4 processors, about 16 GB of memory, Python 3.13.
- Tools: `uv` 0.11, Node 22, Google Chrome for Testing 159. `tmux` is not there.
- `uv sync`: passed, exit 0, 2 seconds (the packages were already cached).
- `make check`: failed, exit 2, 278 seconds. 2878 passed, 16 skipped, 7 failed.
- The 7 failures are all in tests about git addresses, rewrites and credential helpers. The cause is not checked. The container's own git settings may be the reason. Nothing was repaired.
- The network proxy refused a Google host 4 times during the run.
- Not measured here: how long the start took and what the trial cost of the plan. The session that started the trial writes those on the ticket.
