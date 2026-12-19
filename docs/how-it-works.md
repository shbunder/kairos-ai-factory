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
| **Hub** | Projects, tickets, documents, questions, which session has which ticket, what is on a schedule. Keeps the rules. | Run code, hold a checkout, call a model, call a machine |
| **Runner**, one per machine | Which repositories its owner allows, folders and branches, how to start a coding agent | Decide what is worked on, take a repository its own settings do not allow |
| **Coding agent** (Claude Code) | Its ticket, its role, the code in its own folder | Answer for the owner, change the rules it works under |
| **Plugin** for Claude Code | How to reach the hub; how to bring in a project | Work without a key |
| **Project** | Its code | Know that the factory exists |

## Agents, people and tickets

A project has a few named agents. Some are **leads**: people talk to them. All others are **workers**: they work on tickets. A new project starts with the leads Orchestrator, Product, Design and Architect, and the workers Builder, Reviewer, QA and Lander. The owner adds, changes and takes out leads in the chat, and workers in the project's settings. The orchestrator always is there, and always is a lead. Each has a role text (the document `roles/<id>`, or the one Kairos brings), a machine if it has its own, and how many sessions it has at once.

- **A session is one run of one agent on one ticket.** It shows under the agent and under the ticket. A lead has no ticket: the orchestrator is orchestrating, another lead is in conversation. A session stays the lead or the worker it began as, also when the settings change.
- **A session somebody opened by hand**, in an editor or a terminal, is that person at work, on the ticket it took last if it took one; taking a next ticket frees the one before. That person is whoever has the key it took the ticket with; as long as that is not known, the owner. One that no machine of the factory sees and that does not tell its own state, such as with an older plugin, shows as at work as long as it has a ticket.
- **A ticket can be for somebody**: an agent, the owner or a member. Left open, it is for the agent whose turn it is where the ticket stands. An agent's part ends when the ticket moves on from a state in progress; a person keeps it.
- **The orchestrator is the one agent that hands tickets to the others.** The hub refuses every other agent's session, also that of another lead, to start, stop or speak to a session and to say which agent a ticket is for. It refuses the orchestrator a ticket that is for a person: it cannot start a session on it, wake one up for it, or take it itself. A session that has the ticket already keeps it until it stops, and only a person can give it to an agent.

**Each lead has one subject**, and keeps it in tickets and documents, because leads do not share a memory. Asked about the subject of another, its role text tells it to name that lead and not to answer for it. What it may do with tickets is a rule of the hub (`tickets.py`):

| Lead | You go there to | With tickets it may |
|---|---|---|
| Orchestrator | change priorities, ask how things stand | change and move all of them, put them under gates, hand them out |
| Product | ask for something new, accept or reject a result | add them, and change and move those nobody is at work on |
| Design | discuss screens, flows and wireframes | add them in the first state, and comment |
| Architect | question how it is built, ask for a review | add them in the first state, and comment |
| One the project added | whatever its role text says | add them in the first state, and comment |

- **Product may put a ticket straight in Ready**, without asking you first: you judge the result. The hub refuses it as long as `done_when` is empty, and every later state in progress too. Ready is the last state of the backlog. The same holds for another lead in a project whose backlog is one state.
- **A state marked for you stays yours**, for Product too.
- **These rules go with the id of the lead**, not with its name, so you can rename one.
- **A project from before keeps the agents it has.** *Add a lead* offers the owner those it misses, one click each. Its own agents and role texts stay as they are. An agent of its own with the id `product`, `design` or `architect` is not replaced, and that lead is then not offered.

Which leads a project has, and what they are told, is the same for everybody in it. The conversations are each person's own, so two people can hear different advice from the same lead. A choice counts only once it is in a ticket, a document or the list of decisions; the role texts say so.

**What a session says of itself.** *Working*: it is in a turn, or something it started in the background still runs. *Waits for you*: it asks for a permission or asks you something, or you stopped its turn in its window. *Quiet*, for a lead and for one opened by hand, and *Finished*, for a worker Kairos started: its turn is over and nothing runs.

- **One Kairos started** says so through its runner. When it shows in the Claude app and you answer, stop or write to it there, Kairos hears that too: the question you answered closes on the page. That you stopped a turn in the middle shows within half a minute.
- **One opened by hand** says so through the plugin's hooks, within a second or two, also on a machine without a runner. The hooks come with the plugin; your own Claude settings stay as they are. They work beside the session and never hold it up, also when the hub is slow or away. They send the session's id, its state, what kind of answer it waits for, and its folder, repository and branch; never what was said or what it wants to do. They send this for every session you open with the plugin, also outside a project: the hub then keeps nothing of it, and only sessions in a folder of a project show. With a member's key they tell only of that member's own sessions, in projects they are a member of. A name, password or token in the address of the repository is taken off before it is sent. For a script that runs Claude for one answer they send nothing.
- **A runner reports the same every fifteen seconds**, from Claude Code's own list of sessions. That sets right what a hook could not tell. Where no runner is, a session that told its state and then fell silent for a day counts as over.
- Each question stands by itself: an answer closes only the one it answers, also when one is from the session and another from a subagent it started. The session waits for you until the last one is answered. When Kairos cannot know which one you answered in the window, they stay open until the tool ran or that part of the session stopped. A question that a session takes back closes too, such as that of a subagent it stopped, also when the session runs hidden. Another part of it may go on meanwhile.

**Everything stands in panels, and the chat is one of them.** The page of a project is a panel, and beside it is the chat with your leads, with a tab for each. A tab has the lead's name, its helmet in its own colour, and a dot when it is at work or waits for you. The tabs are there before you ever spoke to a lead.

- **To talk:** open the chat with the button at the top right, or with Ctrl J (Cmd J on a Mac), and choose a tab. The chat stays open when you go to another page of the project. This is the one place on the page to talk to a lead: the page of its session shows what it did. The address then ends in `?lead=` and its id, so you can keep a link to it.
- **Its width is yours:** drag the gap between the two panels; a double click sets it back. When the tabs do not all fit, they slide: swipe, or turn the wheel above them. On a narrow window the chat lies over the page.
- **A ticket takes the place of the board**, in the same panel, with the board as the tab beside it. Escape brings you back to where you were on the board.
- **To set up:** the plus behind the tabs adds a lead, and the sliders in a conversation change that lead: its name, its colour, what you go there for, what it is told and where it runs. The project's settings open the same window. It saves at once. A lead you take out stops; what you said to each other is kept, and is there again when you add it back.
- A member or guest, who cannot start a lead yet, sees no leads there.

The page *Who is at work* shows who is at work on what, since when, and where to open it in the Claude app, or why it is not there. Your own leads are not in it, as they have their tabs in the chat; a member or guest sees there that a lead is at work.

## Where the leads run

A lead is a Claude Code session like the others, with another role.

**There is one conversation for each person, with each lead, in each project**, kept apart from all others. No lead is told what was said in another conversation, and the page gives a conversation only to the person whose it is, also when the owner of the hub asks. For now only the owner can start a lead, because Kairos does not know yet which machines are there for members. The conversation from before there were several leads is the owner's with the orchestrator. There are still other ways to read along: the page of a session shows everybody in the project what a lead said.

1. You choose a lead and write something in the conversation on the web page.
2. The hub picks a machine that is on: the one of that agent or of the project in the settings, or any. It leaves a job for it.
3. The runner there takes the job within a second and starts `claude` in its own clone of the project, with the lead's role and the factory's tools. It can read the code, not change it: it has no shell and no editor. A machine whose runner is older than this knows only the orchestrator, and gets no other lead until it is renewed.
4. It answers. Its words come back through the runner to the page.
5. It stays open for your next message. One that shows in the Claude app stays open there too, see *Sessions you also see in the Claude app*. Any other is put away after half an hour of quiet, and wakes up with its memory when you write again.

**When the machine of a lead is off**, the page says that the lead is away and since when. What you write to it is kept, and it hears that when the machine is back.

A lead takes no place on its machine. A new one counts for the sessions of the day. What only the orchestrator does stands under *The orchestrator as coordinator*: no other lead hears what happens on the board, or hands out work. The orchestrator does not speak to another lead and does not stop one.

What you say goes to the lead that is there now in that conversation. One that you stopped, or that failed, does not come back: what you write after that, an answer to a question it asked, or, for the orchestrator, a decision you overturn starts a fresh one. The fresh one starts when the program of the other one has ended, so there are never two at work in one conversation. It does not wait for a machine that is off: the one there counts as over, its key is dead, so it can change nothing any more, and its program is stopped when that machine is back. When no machine is on and no lead is there yet that could hear it later, a message is refused and you see why; an answer and an overturned decision are kept and told as soon as one is on.

Nothing you said counts as told before a session surely took it: before the agent itself said that it read your words, and then did something or said something. That a machine has them is not enough, nor that the agent is at work: it may be in a turn that it began by itself. That holds for every session, not only for a lead. What becomes of your words stands in one table, in `src/kairos/hearing.py`:

| Your words are | Stop, or the session ends or fails | The runner restarts | The machine could not give them |
|---|---|---|---|
| still in the hub | the next session gets them, as new | the same session gets them, as new | does not happen |
| with the machine, and the agent did not show yet that it read them | the next session gets them, marked | the same session gets them again, marked | the next session gets them, as new |
| read by the agent, which then did or said something | told | told | does not happen |

*Marked* means: the hub says that they may have been heard and done before, and that the session must look at that first. So nothing is done twice because it was told twice. If the next session does not take them either, they go on to the one after it. Words for the next session do not start one by themselves: they go along with the next thing it is told.

The same table decides what a machine is offered again after its runner restarted, so nothing the agent surely read is offered twice. When Kairos itself is replaced by a newer version, what an older one left on its way is put into this table first, by `src/kairos/older.py`. What nobody can know then, such as whether a session in the middle of its turn had read your last words, is told marked. The same holds for a machine whose runner is older than this: it cannot tell what was read, so all it was given is told to the next session too, marked, until that runner is renewed.

If it is lost altogether, nothing that matters is: tickets and documents are in the hub, and a new one gets the last messages of its conversation to read, each with who said it.

## How more sessions are opened

You press *Start a session* on a ticket, the orchestrator uses its tool `start_session`, or the project has *Start sessions by itself* on. All three go the same way:

1. The hub checks: is the ticket free, does nothing block it, is there room in its state, for its agent and on the machine, is the machine on, and does it take this project? When no machine is named, the first one that is on, takes the project and has a place gets it. In one step the ticket is taken and a job is left for that machine.
2. The runner makes a folder of its own for the ticket's branch (a git worktree) and starts `claude` there with the ticket, the role and a key for this session only.
3. The session works with the factory's tools: it reads the ticket, asks you a question, moves the ticket on.
4. When its turn is over and it asked nothing, the session is finished, its key is dead, and the ticket is free for the next role. If it did ask something, it waits; your answer goes to it.

What you say about a ticket reaches the session that has it now. A question a session asks, and its answer, stand on its ticket, also when the session did not name it. When the session that asked was stopped or lost its ticket, the answer goes to the one that has the ticket now, or to the next one on it. A session that is being stopped refuses a message and says why. Messages, answers and the words given at a start that no session surely took are told to the next session on that ticket, by the same table.

A session that waits for you, for an answer or a permission, keeps its folder but gives up its place on the machine, so other work goes on. As many may wait this way as the machine has places; what waits beyond that takes a place again. So a machine with room for 3 has at most 3 at work, and starts nothing new when that would leave more than 6 open. When you answer and every place is taken, the hub keeps your answer, and the session goes on as soon as there is a place, before anything new starts on that machine. The same holds for a session that ended and that you wake up.

Two ceilings hold for all three ways: at most 6 sessions on one ticket, all roles together, and at most 20 in any 24 hours for the project. Only the owner changes these numbers, in the project's settings. Sessions that failed count; sessions you opened by hand do not. A new lead counts for the day too. At a ceiling no session starts, and none that ended wakes up, until you raise the number or, for the day, until older sessions are a day old. The ticket says so on its card, and Kairos puts a message for you on the page. What is at work goes on.

A model never keeps the rules. It can only ask the hub, and the hub can say no.

## Why a ticket does not start

Every ticket that is ready, or that an agent is next on, shows who works on it or the one reason that nobody does, with what frees it. One function decides that, `why_not` in `src/kairos/floor.py`. Starting a session goes by it too, so what the board says and what the hub does are the same. The first of these that holds is the reason:

1. **What stops everybody:** it waits for another ticket; it is for a person; only the owner moves tickets to the state it goes to; no role works on it there; its repository is not in the project any more; it had as many sessions as a ticket gets; no machine with the right agent is on, takes the project and has a place; the project had its sessions of the day; its agent is busy with as many as it does at once; the state it goes to is full.
2. **What only keeps it from starting by itself:** the project is archived; no agent is set to work in its state; the same agent tried it three times; the Claude plan is 90% used; the owner's reserve on the Claude plan is reached (for starts by Kairos and by the orchestrator); the project does not start work by itself. Whoever may hand out work can start it all the same.

**The reserve on the Claude plan** is the owner's, in the project's settings (`reserve`, in percent; 0 is off, which is the start). Each machine's runner reads what Claude Code reports for the plan: the weekly window, and the five-hour one when Claude Code names it. What is left of a window must not go under the reserve, and the reserve shrinks with the time left in the window, so it is nothing at its reset. While it holds, nothing starts by itself or by the orchestrator; the owner's own starts go on. Each machine reads the plan on its own, and the reading of a machine that is off does not count. Numbers that are missing hold nothing. A reading that is old holds only if it was under the reserve when it was read, and then until the window resets, because what is left only goes down until then. An old reading above the reserve holds nothing. After a reset what was read counts for nothing.

The tool `board` gives the same sentence as `why`, and in `can_start` the tickets that `start_session` takes now. Members and guests read that a machine is full, and nothing of what fills it.

Each runner tells the hub what its `runner.toml` allows, so the hub knows at once whether a machine takes a new project. A runner older than that does not tell; it gets the work, and refuses it itself when it may not do it. Something strange about one ticket, such as a repository that was taken out of the project, is the reason of that ticket and leaves the others alone. An open page follows within a few seconds when a reason changes, also when only time or work on another project changed it.

## Sessions on a schedule

The regular upkeep of a project: a session that starts at a set time, without a ticket somebody wrote that day. The list stands in the project's settings, and is empty until the owner puts something on it. Only the owner changes it. The rules are in `src/kairos/schedule.py` (the list and the clock) and `src/kairos/floor.py` (starting and stopping).

**A line of the list** says its name, its role, how often (every day, week or month) and at what time, on which machine, and the most it may use. The document `roles/<role>` holds the brief: what such a session looks at. A lead cannot be on the list. All of them work in the project's first repository.

**The time is by the clock where you are.** The page gives the hub the time zone of your browser when you add a line, so 06:00 stays 06:00 when summer time begins or ends. A time that is skipped that night is done an hour later by the clock; one that comes twice is done once.

**When it starts.** The hub looks every few seconds. What is due goes before tickets that start by themselves. The same limits hold as for a ticket, by the same function `why_not`: a place on the machine, the sessions of the day, how many that agent does at once, a Claude plan that is 90% used, and the owner's reserve on it. Without room it waits, and the list says why, also one that was open already. It also waits as long as the one before it is at work, also when that one waits for you. One that was missed, such as while the hub was off, is done once, however often its time came by. One that started and failed is not tried again before its next time.

**What it may do.** With its key the hub takes two things from it: a new ticket of the type `finding`, in the first state of the board and with the next free key, and a comment. Nothing limits how many it adds but its time. All else that changes something is refused, also what a later version adds: moving or changing a ticket, a document, a role text, a screen, a decision, a question for you, another session. It can only ask you for a permission, as any session.

**No doubles.** It gets the titles of what is open when it starts, the newest 150, each in quotes on one line and cut to 200 signs: others wrote them, so they are information and no orders. The hub refuses a finding whose title has the same words as a ticket that is open or was given up, whatever their order. It compares words and understands nothing: the same finding in other words comes through. What is done and is found again is a new finding.

**Where it stops.**

- *Minutes.* The hub counts them from the start, also while it waits for a place or for you, and then stops the session. When its machine is off, it is over for the hub and its key is dead; its program is stopped once that machine is back.
- *Dollars*, when you give them. This is what Claude Code reckons the same work would cost at API prices. On a plan nobody pays them, and they do not say how much of the plan is used: rely on the minutes. Claude Code stops by itself once it is over that amount. It looks only after each answer of the model, so it ends somewhat above: one with a limit of $0.01 stopped at $0.036. The hub hears what a session used only when a turn is over, and stops it then if it is still there. What a turn used that was cut off is not known.

The list then says *Stopped at its limit*, and which. One that is over is not woken up.

**What happened** shows when each one started, and when it is over: after how long, which findings it added, what it said last, and whether it failed or reached its limit. The orchestrator is not told of that; it does hear of the findings, as of any other.

**What the hub cannot hold.** The hub rules over its own tickets and documents, and not over a machine. There the runner does what it can: the session works in a copy of the repository of its own, on no branch, which is removed within a minute after it ends. A `git push` from that copy is refused twice: by a hook, also when the machine's git looks for hooks elsewhere, and, when hooks are skipped, because the copy's git turns every address it pushes to into one that does not exist.

That stops a mistake, and not a session that means to get around it. It has a shell and runs as the same user as the runner, so it can do what that user can:

- *Push all the same:* change the git settings of its copy, give a remote an address of its own for pushing, use another folder or a clone it makes itself, or a program other than `git push`, such as `gh`. One case needs no change of settings: when the machine's own git has a `pushInsteadOf` for an address, a push there that skips the hook goes through. The address of this repository as the project has it is refused then too, unless that `pushInsteadOf` is for exactly this address and the session types the address out.
- *Take another key of Kairos:* it can read `runner.toml`, with the key of the machine, and the keys of other sessions on that machine. With the machine's key it can get the key of a session there. To the hub it then is that session, and may do what that one may, such as move a ticket. This is so for every session a runner starts, and the hub cannot see it.
- *Reach the rest:* other folders, the network, and whatever that user is signed in to.

What stands against that is the project's setting on what a session may do without asking, and a key for the repository that may only read. A machine whose runner is older than this gets none, and neither does an agent that works outside its machine, such as in Claude's cloud.

**What it costs.** Each one counts for the sessions of the day and uses your Claude plan. The list says about how many sessions a week it comes to.

## What a ticket waits for

A ticket can name others it waits for. The hub has one rule for when those are out of the way (`open_blockers` in `tickets.py`), and the board, starting a session and taking a ticket all use it.

- **A ticket is free when the others are closed.** That holds unless the owner chooses otherwise in the project's settings.
- **With `free_when` set to `landed`, on main is enough**: the other stands in the state `landed`, or in one in progress after it. A gate that a ticket waits for counts by where the gate itself stands.
- **A ticket can say that it needs the test** (`needs_test`; on its page: *Waits until they are: Tested and done*). It then waits until the others are closed all the same.
- **One that goes back from main holds again what did not begin yet.** The board shows the lock on those tickets again. A ticket that had begun goes on, and shows no lock; when it goes back to the backlog, it waits again. A wait that is added to a ticket in progress does hold it.

## Decisions

A session that faces a choice others must know of records it with the tool `record_decision`: what it would do, why, what else it could do, and which kind of decision it is. The hub then says who decides. The session does not.

- **The owner decides** what the project's settings mark as the owner's. To begin with that is: what the product does or looks like for its users, what cannot be undone, and a change to what "done" means. The decision becomes a question on the page, and stands as *waiting* until it is answered.
- **Always the owner's, in every project:** putting a new version live, spending real money, deleting data, installing a new Kairos. No setting takes these away. There is no cap on money yet, so all spending comes to the owner.
- **What is unclear is the owner's too.** A session says so with the kind `unclear`. One that names no kind, or a kind the project does not know, gets the list back and is asked to choose; the owner sees nothing of that.
- **The owner gets a question, not a note.** Every question of a session, also one asked with `ask_owner`, is one question of at most 200 characters, with two to four answers to pick from, the advised one first, and at most 700 characters of advice. The hub gives anything else back to the session. It checks the form only: whether the words are clear is up to the session, which is told how to write them.
- **A wrong name does not help.** Most of the owner's kinds have signs: words that give them away. A decision called something small, with such words in it, goes to the owner. A kind without signs is caught only when the session names it. To begin with that is *what the product does or looks like for its users*; a kind added in the settings without signs is another. This compares words and understands nothing: a decision described in other words, or not recorded at all, is not caught.
- **The rest is written down** as decided by that agent. What a rule of Kairos decided, such as stopping at a ceiling, is there under the name of the rule.

The page *Decisions* lists them all, with who decided. The owner can overturn one that was decided without them and says what holds instead; the orchestrator gets that as a message, as soon as a machine is on. The first page shows for each project that had any how many were sent to the owner in the last seven days and how many were decided without them. A question asked with `ask_owner` is not in this list. Only the owner changes the kinds.

## Gates: work that is landed and tested as one

A gate is a ticket of the type `gate` that covers other tickets. It stands on the board like any ticket.

- A gate can be worked on once every ticket under it came as far as the gate stands. Until then it waits, and the board shows for which tickets.
- Who works on a gate follows from where it stands: the project's setting *Who works on a gate*. The usual two: a `lander` puts the reviewed branches on the main branch together, and a `tester` then tests what landed.
- A ticket under a gate closes only with its gate. When the gate is done, everything under it is done.
- A test that finds something adds the finding under the same gate and moves the gate back. The gate waits until the finding is built, and is then landed and tested again. That is the loop.

Which states a project has, and which role works where, is the project's own setting. What a lander or tester does exactly is the project's own document (`roles/lander`, `roles/tester`): one project tests after every merge, another once a night.

## Finished means proven

A session cannot close a ticket on its word alone. The report, the board and the main branch must agree:

- **It says how the work was proven**, in the same step that moves the ticket to done.
- **The ticket's branch is on the main branch**, as a machine sees it. Every runner tells the hub each 15 seconds what it sees of each branch; the hub has no code and only compares. Every commit of the branch that a machine sees counts, its own and the server's: that the two differ is fine, as long as both are on the main branch. Work that came there as one new commit (a squash) counts too, on a machine with git 2.38 or newer. A branch no machine sees, commits that are on one machine only, and changes not committed in the folder do not count. A branch that was deleted counts when a machine saw all of it on the main branch before.
- **A gate takes along only what is there.** One ticket under it that is not on the main branch keeps the gate open.

This holds for every closed state, also for work that is given up, and for sessions opened by hand. A ticket without a branch has nothing to compare: there only the sentence is asked. A ticket whose branch is the main branch itself is refused: that does not show which work it was. The history says when a ticket got another branch, and when the project got another main branch. The owner and members close what they want.

When they do not agree, the ticket stays open where it stands:

- **The session hears why at once**, from what the machines told last, also when a machine is slow or off.
- **The ticket shows the reason**, on the board and on its page. It follows what the machines see, and goes by itself when the difference is gone or the ticket is closed.
- **The orchestrator hears it as news**, and looks after it. The owner is asked nothing, and nothing is held up: sessions start on the ticket as before.
- **The machines are asked to look again.** The hub leaves a request for those that are on and work with that repository: fetch now, and say what you see. So after landing from another computer, the first try may be refused and one half a minute later accepted.

Without such a request a runner looks at the repository's server every three minutes. So a commit pushed from another computer in the last minutes may not be seen yet when a ticket closes.

## A check that fails on the main branch

With *Watch the checks on the main branch* on, in the project's settings, a failure there does not go unheard. It is off until a project switches it on. Today it reads the checks of GitHub (Actions).

1. A runner looks every five minutes with a read key, every ten without one, at the last finished runs on the main branch: after a landing, at night, or started by hand (`push`, `schedule` and `workflow_dispatch` at GitHub). Runs of pull requests do not count, and neither does what anybody can start on a public repository, such as with an issue or a comment. A machine that was off looks back as far as GitHub shows: the last 1000 runs of each of the three kinds. The hub never calls out.
2. It tells the hub what came of each job, and of one that failed the step and the tests that its log names.
3. The hub keeps the rules:
   - **One finding for one check** (a workflow), not for each run. It has the jobs, the tests and a link to the run. An open finding or bug that names the run or the test already is used instead of a new one, unless it stands for another check.
   - **Where only the owner may put tickets in the open states, Kairos makes no finding.** The line above the board then says which check fails, until it passes. The orchestrator does not hear of it.
   - **The pass is written on it**, when every job that failed has passed in a later run. A run that skipped such a job shows nothing.
   - What fails besides, and a failure after a pass, are written on the same finding as long as it is open. After one that is done, the next failure makes a new finding. After one that was given up, that happens only once the check has passed in between.
   - **A test whose name differs only in its numbers is the same test**, when the one that was told does not fail any more: a name can hold the time. When more of them fail at once than were told, that is news.
   - At the first look at a check only what fails at that time counts. That holds for a check you choose later too.
   - **The name of the failed test comes as soon as a machine can read it.** A machine without a key may see the run first. The finding is made and told then, and says why the test is not named. A machine with a key reads the log at its next look, also when it was off or got its key later, and the hub puts the name in the finding and in the line that told of it. That is no second piece of news: who heard it already is not told again, who did not yet hears it with the name. If it turns out that another test failed than was known, that is news.
4. The owner's orchestrator hears each of these, in the owner's own conversation with it and nobody else's, also in a project where it does not coordinate, within the same limits as other news.

Names of checks, jobs and tests are text from a stranger. In a ticket they stand as code or in quotes, and the orchestrator gets them as quoted words. Which test failed is known only when the machine can read the log, or when the check wrote it beside the code, and when the log names it the way pytest, unittest, Go, Cargo, Jest, Vitest or Node do. Until then the finding has the job and the step, and says why the log was not read. Of one run the logs of the first five failed jobs are read; the finding says so at the others. A log that is gone or does not come holds up no other run. When even the jobs of a failed run do not come, it is told as a failure of the run as a whole, and a machine with a key puts the jobs and tests in the finding later.

**What cannot be read is no failing check.** No key, no runs, no connection: the board says so in one line, as long as no machine can read them. How a machine gets a read key: [install](install.md#a-key-to-read-the-checks-at-github).

## The orchestrator as coordinator

With *The orchestrator coordinates* on, the hub tells the orchestrator what happened on the board since it was last told: a ticket moved, a session stopped and what it said last, a finding came in, the owner answered. The orchestrator then does the next step with its tools: it starts what is free, makes gates, starts a gate whose tickets are all there.

With it off, as a project starts, the orchestrator hears only of checks that fail on the main branch and of decisions you overturn. Its role tells it to say what is free, and to start a session only when you ask for that one. It looks the setting up with the tool `project` each time, so a change counts at once. This is in its role only: the hub does not refuse the start, because it cannot tell whether you asked for it.

Whatever a lead is told, the orchestrator or another, is built in one place, `src/kairos/spoken.py`, in two parts:

- **First, lines that each begin with who speaks:** Kairos, a session, a member, a guest, or the lead itself earlier. The hub fills that in from the key that was used. After it comes one of the fixed sentences in that file, and then values in quotes, each with its label, with line breaks written out, so no text can begin a line of its own.
- **Kairos itself says only those sentences.** A name somebody could have chosen, such as the title of a state, a ticket's key or the name of a machine, stands in quotes after its label: `Kairos | the owner moved a ticket | ticket: "T-1" | state: "Building"`. The hub refuses to let Kairos say any other text.
- **Last, under a line of their own, the owner's words**, whole and as typed: messages, answers, comments, reasons, and what holds instead of an overturned decision. Only what came with the owner's key is put there. When the owner chose an option, its number stands there; the option itself is the text of the session that asked.

What Kairos does not know the speaker of is told as `Unknown`, never as the owner's. That holds for activity, messages and waiting jobs from a version that did not keep who speaks, also for what the owner typed then. So right after such an update a fresh lead reads the owner's older messages as `Unknown`; say again what still holds.

One entry that cannot be told does not stop the others: it stands there as `Unknown`, with its ticket, and the rest arrives. A fault in one project does not stop the rounds of the hub for the other projects, and a job that cannot be handed to its machine ends only its own session. A title of a state, a name of an agent, or what a machine reports about itself is refused when it is not of the right type.

A fresh lead gets the last messages of its conversation in the same two parts. How to read this is added below the lead's role, also when the project wrote its own. This says who speaks; what a model makes of it is still up to the model, so the hub keeps the rules that matter.

It is told at most once every 45 seconds and 20 times an hour, never while it is still at work, and not when the Claude plan is nearly used up. What it does itself is not news to it. What a member did is news like any other, told as a member's. A guest's comment is told only together with other news. Of much news it gets the last 40 lines each of members, of guests and of all others, and also every answer and all the owner's words; what is left out is counted, with the tickets it was on. Every limit stays with the hub: the orchestrator can only ask.

## Sessions you also see in the Claude app

Only sessions of agents that are set to it show in the Claude app: the column *In the Claude app* of the workers in the project's settings, and *Where it runs* where a lead is set up. As it comes, those are the leads: the orchestrator and every other agent you talk to. The workers run hidden and are followed on the Kairos page.

On a machine with `tmux`, the runner starts Claude Code for such a session as the ordinary program in a tmux window, with Remote Control on. It then shows in the Claude app, and you can read along and write to it there as well as on the Kairos page: it is the same conversation. What you type there stands on the Kairos page too, and the answer. Claude Code writes the session's address there into its conversation file; the runner passes it on, and Kairos shows it as *Open in Claude*, with the name the app has for it. A session opened by hand has no such link: Kairos only knows its name. Without tmux, or with `show = false` in `runner.toml`, all sessions there run hidden.

**Its name** is that of the project and of the agent, as the settings have them: `Shop - Orchestrator`. A worker has its ticket behind it: `Shop - Builder - T-12`. The Kairos page uses the same name. A new name or colour of a lead shows there at once when that lead is quiet: its program closes and opens again, with all it knew. One that is at work, and a worker, takes it the next time it starts. Its address there stays the same.

**Its colour.** A lead has one of eight colours, the same on the page and in Claude, where it colours the name and the line around the box you type in. You choose it where you set the lead up. Until you do, the orchestrator is blue, Product purple, Design pink and the Architect green.

**Leads are there from the beginning.** Each lead of a project that shows in the Claude app is opened by the machine it would run on, also before anybody spoke to it, and without a word to the model. So you find all of them in its list of sessions. This happens once for each: a lead that was stopped comes back when you write to it on the page. It counts as one session of that day.

**They stay open there.** Nothing you write in the Claude app can wake a session whose program is closed. So a lead that shows there is not put away when it is quiet, and takes no place on its machine:

- **How many a machine keeps open** follows from its memory: a tenth of it, at 150 MB for each lead. That is 20 with 31 GB, and 5 with 8 GB. The machine says its number on the page.
- **When there are more, or less than a tenth of the memory is free**, the runner closes the lead that was quiet longest, one every fifteen seconds, and never one that was spoken with in the last half hour. The page then says that the Claude app does not reach it. A message on the page wakes it. Kairos also tries to open it again, at most every half hour; the runner does so when more than 15% of the memory is free.
- **After a restart** of the runner or the machine, the leads come back by themselves, one after the other, the one you spoke with last first. The runner first ends what the one before it left, so there are never two of one lead. With several leads it can take a few minutes before all are back.
- **What was said there around a restart** comes to the page once. The hub keeps, with each line of the conversation, the mark Claude Code gave it. When a lead opens, its runner goes on after the last line the hub has, and a line the hub already has is not kept twice. So the runner's own notes are not needed for this. Of a conversation from before the hub kept these marks, only what is said from then on is told. When Claude was cut off before it answered words you typed there, it is told to go on. Words that still waited until Claude was ready are told to it again.
- **When the program of a quiet lead ends by itself**, the conversation is not over: it is opened again in the same way. It counts as quiet only when no message it was given is still open. With one open the lead has failed, and the next one is told that message, marked.
- **Whose words they are** follows from the machine: what is typed there stands as yours only when the machine is yours.
- **Switched off** in the settings, a lead is put away after half an hour of quiet like any other, and runs hidden from its next start.

A session keeps how it was started: without a link, it says why, also after it ended or after the setting was changed. When it is woken up, it starts as the settings say then; hidden, it loses the link of its earlier run. The permission checks are the same, hidden or not.

## Sessions in Claude's cloud

An agent of a project can work in Claude's cloud instead of on a machine: choose `claude-cloud` under *Works with* in the project's settings. Or choose it as the project's `agent`, for all its agents. Only the owner changes either, or gives the work of a state to an agent that works with another program. A session goes on with the one it began with; when you take the cloud away, one that is over there does not wake up there again. Only a machine whose owner put `"claude-cloud"` under `agents` in its `runner.toml` starts such sessions. It needs `tmux`, and the Claude GitHub App must have access to the repository.

1. The runner brings the ticket's branch to GitHub and starts the session with `claude --cloud`. It counts on the Claude plan of the person at that machine, and takes a place on that machine.
2. Every 45 seconds the runner reads what was said, from a copy of the conversation, and passes it on to the page. The session also shows in the Claude app, whatever *In the Claude app* and `show` say.
3. When the turn is over, the runner fetches the branch into the folder on the machine and says on the page what arrived.

What is different there:

- **It has none of the factory's tools**, because no key of the hub goes to the cloud. Its ticket is in its first message. It cannot move the ticket or ask a question by itself: it says so in its last words, and you or the orchestrator do it. So a lead cannot run there.
- **It cannot ask for permission.** It works only with the permission modes `auto`, `acceptEdits` and `plan`.
- **Stop is a request.** The session hears it at its next step, so a command that is running may finish first. Nothing can force it from here. Kairos shows the session as stopped, and frees its ticket, only when it sees that the work there is over.
- **When Kairos cannot know whether it still works there, it says so.** This is so when the conversation cannot be read, when nothing new came for two hours (ten minutes after a stop), when a start was cut off halfway, or when its machine left the factory. The session then waits for you, with its address, and keeps its ticket. Look there. Stop tells it to stop; if Kairos still cannot see that it did, your next Stop counts as your word that it is over. Only yours counts, not the orchestrator's or a member's.
- **A runner that stops does not stop it.** When the runner is back, it follows the session again.
- A message that cannot be sent is tried again for as long as the session is at work.
- What you write to it on the Kairos page reaches it as a message from a script, not as words of your own.
- It reaches only the internet addresses that your cloud environment at claude.ai allows.

## The interfaces

Four, each small and replaceable:

1. **Runner to hub**, HTTPS, always started by the runner: `/api/runner/hello`, `report`, `take`, `jobs/{id}`, `sessions/{id}`, `checks`. No machine needs an open port.
2. **Any coding agent to hub**, [MCP](https://modelcontextprotocol.io) at `/mcp`. Whatever speaks MCP can work with tickets and documents, also without a runner.
3. **Runner to coding agent**, the class `CodingAgent` in `src/kairos/runner/agents`. Claude Code is the first: see [another agent](another-agent.md).
4. **Project to hub**: only the addresses of its repositories. A project's own rules, roles (`roles/builder` and so on) and screens are documents and data in the hub.

A project has one repository or several. The owner adds further ones on the settings page, each with a short name. A ticket is for one of them, the first unless it says otherwise, and its session works in that repository, on that repository's main branch. On a machine each repository has folders of its own, and a branch of a further repository is shown with its name in front, as in `kit:story/T-4`. A machine works on the repositories its own settings allow, so a project can have one repository on one machine and another elsewhere.

## Who may do what

There is one owner. The owner invites others by the address they sign in with, gives each a name, and adds them to projects as a member or a guest. An address that was not invited gets nothing, and what the owner takes away is gone at once. Everything somebody does carries their name.

| | Owner | Member, in their projects | Guest, in their projects |
|---|---|---|---|
| See a project | All | Theirs, and no trace of another | Theirs, and no trace of another |
| Comment | Yes | Yes | Yes |
| Write, move and accept tickets; write documents | Yes | Yes, but not into a state marked for the owner, nor the role texts | No |
| Add a link to the page *Links* | Yes | Yes | No |
| Remove a link, or a page the project brought | Yes | No | No |
| Answer a question of a session | Yes | Yes, but not whether a session may do something, a decision that is the owner's, nor what Kairos itself tells the owner | No |
| Speak to a session at work, stop it | Yes, but not speak to a lead of somebody else | Yes, but not a lead | No |
| Talk to a lead, and read that conversation | Yes, their own | Not yet | No |
| Start a session, or wake one up | Yes | Not yet: Kairos cannot tell which machines are there for members too | No |
| Make a key for Claude Code, see and end it | Yes, and every key of others | Yes, their own | No, only end one from before |
| Limits, settings, the sessions on a schedule, which decisions are the owner's, projects, machines, people; overturn a decision | Yes | No | No |

A member's ticket is worked on like the owner's. Where the owner switched on that sessions start by themselves or that the orchestrator coordinates, Kairos may start work on it by itself, within the same limits; what a member does there can so lead to a session, though they start none directly. A guest sets nothing going: their comment starts no session and wakes no orchestrator. A session that is open already goes on with what a member says or answers, also the orchestrator when it asked. Words of a member reach a session with their name and that they are not the owner's, and no line of them can look like the owner's. The tool `answer` says who answered, and whether that was the owner. A member can make keys for Claude Code under Settings; the tools then do what the member may. A guest cannot.

Every project has the page *Links*, among the pages Kairos itself brings, for pages kept elsewhere, such as Claude artifacts. There is one: a project cannot bring another page of links, and the links of one from before are on it. Sessions add to it too, with `post_to_screen`.

**A project makes its own pages with the kairos-sdk.** Such a page is made of the same panels and tabs as Kairos itself. It is written as data: which panels stand in which columns, and what is in each, from nine parts such as text, facts, a table or the tickets on the board now. The hub checks it and the page draws it, so it cannot run anything or speak for you. `docs/kairos-sdk.md` has all of it.

**The agents look after the other pages.** A project gets its own when it is brought into Kairos, and the orchestrator and Design bring, change and remove them after that. A page says which agent keeps it true (`kept_by`) and when it changes (`changes`). Each session of that agent is told the names of the pages it keeps, and no more: what the page itself says is information, as nobody but you says what an agent is told. A page, and an entry on one, is removed by a lead, by the agent that keeps that page, by you, or by a session you opened by hand. Any other session, a member and a guest are refused. *What happened* says who removed a page and why, and the project settings bring it back, with all that was on it. An entry that was removed does not come back.

A field of a ticket, a document or a message that is not of the type it must have is refused, whoever sends it.

| Key | For | May |
|---|---|---|
| Owner | You, in the browser | Everything |
| Machine | A runner | Take its own jobs and report on them; read no tickets. In a project that watches its checks, what it tells of them makes findings |
| Agent | Claude Code, opened by you. One of a member does less: see below | Tickets, documents, role texts, screens, sessions, a project's settings. Not: let sessions start by themselves, change how freely they work, say which states are yours alone, change which decisions are yours, or say with which program, and so where, agents work |
| Session | One session the runner started | Its own ticket, new tickets, documents and screens of its own project, as long as it lives. A lead takes no ticket itself. The orchestrator: every ticket of the project, gates, sessions, and which agent a ticket is for. The others: see *Agents, people and tickets* One on a schedule: only new findings and comments |

**A key belongs to a person, and does no more than that person may.** A member makes and ends keys of their own for Claude Code, on the page. You see every key with whose it is, and can end each. Only you make a key for a machine.

- A key of a member opens only their projects. With it their Claude session can also take a ticket, change a project's screens and write down decisions that are not yours. In a project where they are a guest, also after you made them one, it only reads and comments. Neither answers a question, starts a session, or does anything else that is yours alone. What comes with it carries the name of its person.
- Behind a session Kairos started stand whoever started it and the owner of its machine. It may do only what each of them may.
- This is looked up at every request. What you take from somebody is gone from their keys, and from a session that is at work, at the next thing it asks the hub. What its program does on its machine without the hub, it does until it stops. Somebody you let go and invite again starts without keys.
- The name of a machine stays with the person who had it first. A machine of somebody else than you does not work for the factory yet.

**What agents are told is yours.** The documents under `roles/` are changed only by you on the page, and by a session you opened by hand. A session Kairos started is refused, whatever its role, the orchestrator too: it asks you. So are members, guests and machines. This holds for every way in: the tool, the page, and an address for bringing files in, which may do no more than the session that asked for it. It works for an hour, and ends sooner with the key it was made with: when that session is over, or when you end the key.

**A state marked for you is closed to new tickets too**, however they are made. There is one exception: a session you opened by hand may bring in the tickets of an earlier board through such an address, and those may already stand there.

Kairos knows a session opened by hand by its key: one for Claude Code, made under Settings. It does not see who uses that key, so whoever has it counts as you. Keep it off a machine or an account that others use.

A session that wants to do something Claude Code does not allow by itself asks you, on the page, and you see all of it. What is too long to show cannot be allowed. No answer is a no. Kairos never starts an agent with its permission checks switched off.

A project's own HTML page is shown in a sealed frame: it can draw anything and reach nothing. A new one gets the colours and the controls of Kairos; one from before keeps its own look.
