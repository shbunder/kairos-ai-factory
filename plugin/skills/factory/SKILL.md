---
name: factory
description: Answer how things stand in the Kairos factory and hand out work from this session - what is being built, what waits for the owner, which sessions and machines are busy, start or steer a session. Use when somebody asks how the factory or a project is doing, what waits for them, or asks to start or hand out work through Kairos.
---

# The factory, from here

- **How do things stand?** `project` without arguments lists all projects. For one: `board`, `sessions` and `questions`. Say first what waits for the owner, with your advice; then what is being built and by whom; then what could start. Never guess. A machine that is off is off.
- **Hand out work** with `start_session`, only when the person asks for it. Kairos keeps the limits and refuses when a state is full, a machine is off or a ticket is blocked. Pass that on; do not look for a way around it.
- **Steer** a running session with `message_session`. Stop one with `stop_session` only when asked.
- **Answers**: only the owner answers questions, on the web page. You can show them, and advise.
- **New wishes** become tickets with `add_ticket`, after a `search`. One result each, with `done_when`.
