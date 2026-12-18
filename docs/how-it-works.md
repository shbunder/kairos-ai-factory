# How it works

```
   you, in a browser                       a Claude session you opened yourself
          |                                          |  plugin: tools and skills
          v                                          v
   +-------------------------- the hub -------------------------------+
   |  tickets, documents, questions, screens, the rules, the web page |
   |  no code, no Claude, no sign-in of yours                         |
   +------------------------------------------------------------------+
          ^                                          ^
          |  the runner calls in, asks for work      |
   +------+-------------+                     +------+-------------+
   | runner on a server |                     | runner on a laptop |
   | claude, claude ... |                     | claude ...         |
   +--------------------+                     +--------------------+
```

## The parts

| Part | Knows | Never does |
|---|---|---|
| **Hub** | Projects, tickets, documents, questions, which session has which ticket. Keeps the rules. | Run code, hold a checkout, call a model, call a machine |
| **Runner**, one per machine | Which repositories its owner allows, folders and branches, how to start a coding agent | Decide what is worked on, take a repository its own settings do not allow |
| **Coding agent** (Claude Code) | Its ticket, its role, the code in its own folder | Answer for the owner, change the rules it works under |
| **Plugin** for Claude Code | How to reach the hub; how to bring in a project | Work without a key |
| **Project** | Its code | Know that the factory exists |

## Agents, people and tickets

A project has a few named agents: Orchestrator, Builder, Reviewer, QA and Lander, unless the owner says otherwise in the project's settings. Each has a role text (the document `roles/<id>`, or the one Kairos brings), a machine if it has its own, and how many sessions it has at once.

- **A session is one run of one agent on one ticket.** It shows under the agent and under the ticket. The orchestrator has no ticket: it is orchestrating.
- **A session somebody opened by hand**, in an editor or a terminal, is that person at work, on the ticket it took last if it took one; taking a next ticket frees the one before. Until people have names of their own, that person is the owner.
- **A ticket can be for somebody**: an agent or a person. Left open, it is for the agent whose turn it is where the ticket stands. An agent's part ends when the ticket moves on from a state in progress; a person keeps it.
- **The orchestrator is the one agent that hands tickets to the others.** The hub refuses that to any other agent's session, and refuses the orchestrator a ticket that is for a person: it cannot start a session on it, wake one up for it, or take it itself. A session that has the ticket already keeps it until it stops, and only a person can give it to an agent.

The page *Who is at work* shows who is at work on what, since when, and where to open it in the Claude app, or why it is not there.

## Where the orchestrator runs

The orchestrator is a Claude Code session like the others, with another role. There is one per project.

1. You write something in the conversation on the web page.
2. The hub picks a machine that is on: the one in the project's settings, or any. It leaves a job for it.
3. The runner there takes the job within a second and starts `claude` in its own clone of the project, with the orchestrator's role and the factory's tools. It can read the code, not change it: it has no shell and no editor.
4. It answers. Its words come back through the runner to the page.
5. It stays open for your next message, is put away after half an hour of quiet, and wakes up with its memory when you write again.

If it is lost altogether, nothing that matters is: tickets and documents are in the hub, and a new one gets the last messages to read.

## How more sessions are opened

You press *Start a session* on a ticket, the orchestrator uses its tool `start_session`, or the project has *Start sessions by itself* on. All three go the same way:

1. The hub checks: is the ticket free, does nothing block it, is there room in its state, for its agent and on the machine, is the machine on? In one step the ticket is taken and a job is left for that machine.
2. The runner makes a folder of its own for the ticket's branch (a git worktree) and starts `claude` there with the ticket, the role and a key for this session only.
3. The session works with the factory's tools: it reads the ticket, asks you a question, moves the ticket on.
4. When its turn is over and it asked nothing, the session is finished, its key is dead, and the ticket is free for the next role. If it did ask something, it waits; your answer goes to it.

A session that waits for you, for an answer or a permission, keeps its folder but gives up its place on the machine, so other work goes on. As many may wait this way as the machine has places; what waits beyond that takes a place again. So a machine with room for 3 has at most 3 at work, and starts nothing new when that would leave more than 6 open. When you answer and every place is taken, the hub keeps your answer, and the session goes on as soon as there is a place, before anything new starts on that machine. The same holds for a session that ended and that you wake up.

Two ceilings hold for all three ways: at most 6 sessions on one ticket, all roles together, and at most 20 in any 24 hours for the project. Only the owner changes these numbers, in the project's settings. Sessions that failed count; sessions you opened by hand do not. A new orchestrator counts for the day too. At a ceiling no session starts, and none that ended wakes up, until you raise the number or, for the day, until older sessions are a day old. The ticket says so on its card, and Kairos puts a message for you on the page. What is at work goes on.

A model never keeps the rules. It can only ask the hub, and the hub can say no.

## Decisions

A session that faces a choice others must know of records it with the tool `record_decision`: what it would do, why, what else it could do, and which kind of decision it is. The hub then says who decides. The session does not.

- **The owner decides** what the project's settings mark as the owner's. To begin with that is: what the product does or looks like for its users, what cannot be undone, and a change to what "done" means. The decision becomes a question on the page, and stands as *waiting* until it is answered.
- **Always the owner's, in every project:** putting a new version live, spending real money, deleting data, installing a new Kairos. No setting takes these away. There is no cap on money yet, so all spending comes to the owner.
- **What is unclear is the owner's too:** no kind given, or one the project does not know.
- **A wrong name does not help.** Most of the owner's kinds have signs: words that give them away. A decision called something small, with such words in it, goes to the owner. A kind without signs is caught only when the session names it. To begin with that is *what the product does or looks like for its users*; a kind added in the settings without signs is another. This compares words and understands nothing: a decision described in other words, or not recorded at all, is not caught.
- **The rest is written down** as decided by that agent. What a rule of Kairos decided, such as stopping at a ceiling, is there under the name of the rule.

The page *Decisions* lists them all, with who decided. The owner can overturn one that was decided without them and says what holds instead; the orchestrator gets that as a message, as soon as a machine is on. The first page shows for each project how many were sent to the owner in the last seven days and how many were decided without them. A question asked with `ask_owner` is not in this list. Only the owner changes the kinds.

## Gates: work that is landed and tested as one

A gate is a ticket of the type `gate` that covers other tickets. It stands on the board like any ticket.

- A gate can be worked on once every ticket under it came as far as the gate stands. Until then it waits, and the board shows for which tickets.
- Who works on a gate follows from where it stands: the project's setting *Who works on a gate*. The usual two: a `lander` puts the reviewed branches on the main branch together, and a `tester` then tests what landed.
- A ticket under a gate closes only with its gate. When the gate is done, everything under it is done.
- A test that finds something adds the finding under the same gate and moves the gate back. The gate waits until the finding is built, and is then landed and tested again. That is the loop.

Which states a project has, and which role works where, is the project's own setting. What a lander or tester does exactly is the project's own document (`roles/lander`, `roles/tester`): one project tests after every merge, another once a night.

## The orchestrator as coordinator

With *The orchestrator coordinates* on, the hub tells the orchestrator what happened on the board since it was last told: a ticket moved, a session stopped and what it said last, a finding came in, the owner answered. The orchestrator then does the next step with its tools: it starts what is free, makes gates, starts a gate whose tickets are all there.

It is told at most once every 45 seconds and 20 times an hour, never while it is still at work, and not when the Claude plan is nearly used up. What it does itself is not news to it. Every limit stays with the hub: the orchestrator can only ask.

## Sessions you also see in the Claude app

Only sessions of agents that are set to it show in the Claude app: the column *In the Claude app* in the project's settings. As it comes, that is the orchestrator alone. The others run hidden and are followed on the Kairos page.

On a machine with `tmux`, the runner starts Claude Code for such a session as the ordinary program in a tmux window, with Remote Control on. It then shows in the Claude app under the name `Kairos <project> <role>`, and you can read along and write to it there as well as on the Kairos page. Claude Code writes the session's address there into its conversation file; the runner passes it on, and Kairos shows it as *Open in Claude*, with the name the app has for it. A session opened by hand has no such link: Kairos only knows its name. Without tmux, or with `show = false` in `runner.toml`, all sessions there run hidden.

A session keeps how it was started: without a link, it says why, also after it ended or after the setting was changed. When it is woken up, it starts as the settings say then; hidden, it loses the link of its earlier run. The permission checks are the same, hidden or not.

## Sessions in Claude's cloud

An agent of a project can work in Claude's cloud instead of on a machine: choose `claude-cloud` under *Works with* in the project's settings. Or choose it as the project's `agent`, for all its agents. Only the owner changes either, or gives the work of a state to an agent that works with another program. A session goes on with the one it began with; when you take the cloud away, one that is over there does not wake up there again. Only a machine whose owner put `"claude-cloud"` under `agents` in its `runner.toml` starts such sessions. It needs `tmux`, and the Claude GitHub App must have access to the repository.

1. The runner brings the ticket's branch to GitHub and starts the session with `claude --cloud`. It counts on the Claude plan of the person at that machine, and takes a place on that machine.
2. Every 45 seconds the runner reads what was said, from a copy of the conversation, and passes it on to the page. The session also shows in the Claude app, whatever *In the Claude app* and `show` say.
3. When the turn is over, the runner fetches the branch into the folder on the machine and says on the page what arrived.

What is different there:

- **It has none of the factory's tools**, because no key of the hub goes to the cloud. Its ticket is in its first message. It cannot move the ticket or ask a question by itself: it says so in its last words, and you or the orchestrator do it. So the orchestrator itself cannot run there.
- **It cannot ask for permission.** It works only with the permission modes `auto`, `acceptEdits` and `plan`.
- **Stop is a request.** The session hears it at its next step, so a command that is running may finish first. Nothing can force it from here. Kairos shows the session as stopped, and frees its ticket, only when it sees that the work there is over.
- **When Kairos cannot know whether it still works there, it says so.** This is so when the conversation cannot be read, when nothing new came for two hours (ten minutes after a stop), when a start was cut off halfway, or when its machine left the factory. The session then waits for you, with its address, and keeps its ticket. Look there. Stop tells it to stop; if Kairos still cannot see that it did, your next Stop counts as your word that it is over. Only yours counts, not the orchestrator's.
- **A runner that stops does not stop it.** When the runner is back, it follows the session again.
- A message that cannot be sent is tried again for as long as the session is at work.
- What you write to it on the Kairos page reaches it as a message from a script, not as words of your own.
- It reaches only the internet addresses that your cloud environment at claude.ai allows.

## The interfaces

Four, each small and replaceable:

1. **Runner to hub**, HTTPS, always started by the runner: `/api/runner/hello`, `report`, `take`, `jobs/{id}`, `sessions/{id}`. No machine needs an open port.
2. **Any coding agent to hub**, [MCP](https://modelcontextprotocol.io) at `/mcp`. Whatever speaks MCP can work with tickets and documents, also without a runner.
3. **Runner to coding agent**, the class `CodingAgent` in `src/kairos/runner/agents`. Claude Code is the first: see [another agent](another-agent.md).
4. **Project to hub**: only the addresses of its repositories. A project's own rules, roles (`roles/builder` and so on) and screens are documents and data in the hub.

A project has one repository or several. The owner adds further ones on the settings page, each with a short name. A ticket is for one of them, the first unless it says otherwise, and its session works in that repository, on that repository's main branch. On a machine each repository has folders of its own, and a branch of a further repository is shown with its name in front, as in `kit:story/T-4`. A machine works on the repositories its own settings allow, so a project can have one repository on one machine and another elsewhere.

## Who may do what

| Key | For | May |
|---|---|---|
| Owner | You, in the browser | Everything; alone in answering questions |
| Machine | A runner | Take its own jobs and report on them; read no tickets |
| Agent | Claude Code, opened by you | Tickets, documents, roles, screens, sessions, a project's settings. Not: let sessions start by themselves, change how freely they work, say which states are yours alone, change which decisions are yours, or say with which program, and so where, agents work |
| Session | One session the runner started | Its own ticket, new tickets, documents and screens of its own project, as long as it lives. The orchestrator: every ticket of the project, and sessions |

A session that wants to do something Claude Code does not allow by itself asks you, on the page, and you see all of it. What is too long to show cannot be allowed. No answer is a no. Kairos never starts an agent with its permission checks switched off.

A project's own HTML page is shown in a sealed frame: it can draw anything and reach nothing.
