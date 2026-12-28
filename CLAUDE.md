# Kairos

An AI factory for software projects: a hub with tickets and documents, runners that start coding agents, a web page, and a plugin for Claude Code. Read `docs/how-it-works.md` first; the boundaries in it are the design.

## Rules

- **The hub knows no project and no agent.** Nothing about one project, or about Claude Code, outside `runner/agents/claude_code.py`, `plugin/` and the text on the settings page.
- **The hub keeps the rules, in plain code.** A model may only ask. New rule: in `tickets*.py` or a part of `floor/`, with a test that fails without it.
- **The hub never runs code and never calls a machine.** Runners call in.
- **Never** start an agent with its permission checks off, and never read or copy its sign-in.
- **This repository is public.** No addresses, names, keys or project material in it.
- Text people read is in plain words and says what holds today.
- A change to the page follows `docs/page-design.md`.
- **Raise `PROTOCOL` in `src/kairos/__init__.py` only when hub and runner would misunderstand each other**, such as a report or a job that changes shape in a way the other side does not read.

## Where things are

`src/kairos/`: `store` (the database), `who` and `door` (keys, sign-in), `given` (what a request may say), `projects` `crew` (agents, people, who has what) `tickets` (in parts: `tickets_move`, `tickets_write`, `tickets_claim`; `tickets` is the base, and `lint-imports` holds the order) `docs` `asks` `screens` `bring` (the material), `floor/` (the factory floor, in parts, from the lowest: `shared`, `machines` and `words`, `looks`, `scene`, `place`, `rules`, `ceilings`, `runs`, `sessions`, `jobs`, `orchestrator` and `board`, `handout`; a part imports only the parts below it, and `lint-imports` (pyproject.toml) holds that order), `schedule` (sessions at a set time), `hearing` (the one table of what becomes of a job and the words in it), `pace` (how fast the work goes, from the board's activity), `hub` (HTTP: the server and the clock; its routes are in `hub_api` (the page), `hub_runner` (the runners) and `hub_common`), `tools` (MCP), `runner/` (what runs on each machine), `web/` (the page: no build step, Preact from `web/vendor`), `roles/` (what each kind of session is told).

`make check` must pass. Tests use `tests/fake_claude.py` in place of Claude: no model, no cost.
`make install` puts this version on this machine.

`make land BRANCHES="story/a"` puts a reviewed branch on main: merged onto the newest main, checked, pushed. It never installs.

Work on Kairos is itself on the board of Kairos, project `kairos`.
