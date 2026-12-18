# Another coding agent than Claude Code

The hub does not know which agent does the work. It only says `claude-code`, or another name, in a project's settings (`agent`), and picks a machine that has it.

An agent is one class with the methods of `CodingAgent` in [`src/kairos/runner/agents/__init__.py`](../src/kairos/runner/agents/__init__.py):

| Method | Answers |
|---|---|
| `there` | Is it installed here? |
| `shows` | Can a session here be seen in the agent's own app? |
| `command`, `environment` | How to start it, from an `Order`: role, folder, key, model, go on or begin |
| `message` | How a person's words go to its input |
| `read` | What a line of its output means: words, a tool, the end of a turn, the cost, and the address and name its own app shows the session under |
| `state` | The machine's sign-in and how full the plan is |
| `connect` | Gives the sessions a person opens here the factory's tools, with a key they made. The key goes where the agent keeps its secrets, never on a command line |
| `others` | Sessions somebody opened by hand; `None` when it cannot tell now |

Add the class in a module beside `claude_code.py` and name it in `agents()`. It gets the factory's tools over MCP, at the address and with the key in the `Order`. `tests/fake_claude.py` shows how to test it without a model.
