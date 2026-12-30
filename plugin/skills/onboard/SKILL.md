---
name: onboard
description: Brings a project into the Kairos factory - its tickets, documents, way of working and screens - without changing the repository. Use when somebody asks to onboard, add or connect a project (or this repository) to Kairos or to the factory, or to bring its board or documents over.
---

# Bring a project into the factory

Kairos keeps what surrounds the code: tickets, decisions, design, research, who works on what. The repository keeps the code and what a developer needs to build and run it. You bring the first kind over. **You change nothing in the repository**: no files added, moved or removed, no commits.

## 1. Look

- Is it there already? `project` with the address of `origin`, without what stands before an @ in it: that can be a password or a token, and never leaves the machine. If so, this is a top-up: bring only what is missing.
- Read what tells how the project works: README, CLAUDE.md or AGENTS.md, the Makefile or package scripts, CI, and the last twenty commits.
- Find its tickets (a board or todo file, a backlog folder, GitHub issues with `gh issue list`) and its documents (design, decisions, research, how people work).
- Bring the newest state. If the checkout is behind `origin`, read from `origin` (`git show`, `git archive`) in a temporary folder; do not pull or switch branches in somebody's checkout.

## 2. Decide

| Goes to Kairos | Stays in the repository |
|---|---|
| Tickets, boards, backlogs, milestones | Code, tests, build and CI files |
| Decisions, design, research, plans, lessons | README, install and API documentation |
| How people and sessions work together, how work lands | CLAUDE.md: what a session needs to work in the code |

Never bring secrets, tokens or private data of people, also not when a document holds them.

Map the project's own states to Kairos' states. Keep the default states unless the project clearly works another way. Each state has a column: `backlog`, `active` or `closed`. Keep the keys the tickets have; the prefix is for new ones.

## 3. Say what you will do

Tell the person in a few lines: name and id, what you bring (how many tickets and documents, from where), the states, the check, how work lands, which machine or area, and the needs of each area (below).

**Needs per area.** A need is a system (`linux`, `macos`) or a program a machine must have (`docker`, `xcodebuild`). For each area of the project, read what its work calls: the check and CI files, the Makefile or package scripts, a Dockerfile, the platform the code targets. Propose only what the repository shows, each with its reason in a few words, such as `ios: xcodebuild, because the check runs xcodebuild`. List every area: one that needs nothing gets `[]`, which says any machine. An area that is not listed says nothing, and its tickets may not get ready. Machines find out what they have by themselves; nobody fills in a list. A session that misses a program gives the need itself later, so a missing one costs one start, not a day. Ask only what you could not find out, in one go. If they already said to go ahead, go on without waiting.

## 4. Bring it

1. `create_project`: id, name, one sentence about it, the repository's address (of `https` again without what stands before an @; of ssh the name stays, as in `git@host:path`, but never a password), and settings: `prefix`, `states`, `at_most`, `branch`, `setup`, `check`, `land`, and `areas` (each area's name with its list of needs, as proposed). Get them right now: after this only the owner changes a project's settings, on the page.
2. Send the documents straight from the disk. Do not write them out in tool calls.
   - See the names first: `python3 "${CLAUDE_PLUGIN_ROOT}/bin/send.py" docs FOLDER --to design --dry`.
   - Make a folder only you can read: `mktemp -d`. Ask for an `upload_address`, and put the address in a file in that folder with the tool Write. The address holds a key, and every user of the machine can read a command line: so never put it in a command, also not with `echo` or a here-document.
   - Send: `python3 "${CLAUDE_PLUGIN_ROOT}/bin/send.py" docs FOLDER --to design < THAT-FILE`.
   - Remove that folder when everything is sent, after step 3 and the pictures of part 5.
3. Tickets: write a small script in a temporary folder that turns the project's own board into a JSON list. Each ticket: `key`, `title`, `body`, `done_when`, `type` (story, bug, finding, task), `state`, `milestone`, `area`, `priority` (1 first, 5 last), `blocked_by`. A ticket in no area gets `needs`, with `["any"]` for any machine. Titles are short and say the result; the rest goes in `body`. Look at ten of them before sending: `send.py tickets FILE.json < THAT-FILE`.
4. Write the document `how-we-work` with `write_document`: how a ticket becomes finished work here, in the project's own rules. Short. The orchestrator and every session read it first.

## 5. Its own screens

Kairos has boards, documents, sessions and branches for everybody. What is special about this project gets a screen of its own. Make it with the kairos-sdk: its `content` says which panels stand where and what is in them; `project_screens` gives the parts and an example. It looks like the rest of Kairos by itself. What keeps growing, such as a line for every test run, is an entry: the part `entries` shows them. Make the ones for which there is something to show now, with `save_screen` and `post_to_screen`; choose an icon with `settings.icon`. Say for each which agent of the project keeps it true from now on (`settings.kept_by`, such as `reviewer` for test results and `design` for wireframes) and when it changes (`settings.changes`, in one line): each session of that agent is told that it keeps the page. An agent also removes a page that another one replaced, with `remove_screen`; the owner has nothing to do for it. A picture goes up with `send.py picture FILE < THAT-FILE`, which gives the id for the part `pictures`. Pages kept elsewhere, such as Claude artifacts, go on the screen `links`, which every project has: `post_to_screen` with `title`, `link` and `text`. Propose others, at most two.

## 6. Check and tell

- Compare the counts: tickets per state in the source and on `board`; documents found and `documents`.
- Open three tickets and one long document with the tools, and see that nothing is cut off or misplaced.
- Tell the person: what is there now, what you left out and why, and what they still do themselves: a machine works on a repository only when its own `runner.toml` allows it (`repos`).
- If the repository still holds the old board, say so and offer a ticket to remove it. Do not remove it yourself.
