---
name: factory
description: Answer how things stand in the Kairos factory and hand out work from this session - what is being built, what waits for the owner, which sessions and machines are busy, start or steer a session. Use when somebody asks how the factory or a project is doing, what waits for them, or asks to start or hand out work through Kairos.
---

# The factory, from here

- **How do things stand?** `project` without arguments lists all projects. For one: `board`, `sessions` and `questions`. Say first what waits for the owner, with your advice; then what is being built and by whom; then what could start. Never guess. A machine that is off is off.
- **Hand out work** with `start_session`, only when the person asks for it. Kairos keeps the limits and refuses when a state is full, a machine is off or a ticket is blocked. Pass that on; do not look for a way around it.
- **Steer** a running session with `message_session`. Stop one with `stop_session` only when asked.
- **Answers**: the owner answers questions, on the web page; a member too, where the asker said so. You can show them, and advise.
- **Ask a lead** with `ask_lead` when a question belongs to a lead's subject and not to the owner's decision. It answers in its own conversation with the person you work for, and you get the answer back: `ask_lead` waits half a minute, and `lead_answer` with the `id` and `read` it gave gives it later. Which leads there are, and what each is for, comes from the project: `project` lists its agents, those with `lead` true. Ask the one whose subject it is, and say in the question what you need from it. The lead's answer is advice, not the owner's yes. Workers do not ask leads; they keep `ask_owner`.
- **New wishes** become tickets with `add_ticket`, after a `search`. One result each, with `done_when`.
