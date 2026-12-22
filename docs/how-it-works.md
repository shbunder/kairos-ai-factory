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

A project has a few named agents. One is the **orchestrator**: it works for the whole project, hands the tickets to the others, and is the one agent the owner talks to on the page. All others are **workers**: they work on tickets. A new project starts with the Orchestrator and the workers Builder and Reviewer. The owner adds, changes and takes out workers in the project's settings, under *Agents*; the orchestrator is always there. Each has a role text (the document `roles/<id>`, or the one Kairos brings), a machine if it has its own, and, for a worker, how many sessions it has at once.

- **A session is one run of one agent on one ticket.** It shows under the agent and under the ticket. The orchestrator has no ticket: it is orchestrating.
- **A session somebody opened by hand**, in an editor or a terminal, is that person at work, on the ticket it took last if it took one; taking a next ticket frees the one before. That person is whoever has the key it took the ticket with; as long as that is not known, the owner. One that no machine of the factory sees and that does not tell its own state, such as with an older plugin, shows as at work as long as it has a ticket.
- **A challenge** is a worker with no ticket, the role `challenger`, that gives a fresh look at one document. The owner or the orchestrator asks for it with the tool `challenge`, which names the document and one question. It is given the document and the question, and nothing of the conversation. It takes a place on a machine and counts for the sessions and the Claude plan limits, as any session does. It changes nothing: the hub refuses its writes to tickets, documents, comments, questions and messages. It sees its own session in `sessions`, with no words of any session, and no question in `questions` or `answer`. It has no tool of Claude Code's own: no file, shell or web tool. Its files are those of one commit of the repository, served by a small MCP server (`src/kairos/runner/reading.py`) that its runner starts for it alone, and only at that commit: `list_files`, `read_file` and `search`. A name is refused unless the tree of that commit has it exactly as written, so `..`, an absolute path, a `~` or a variable is never followed. A link is shown as the text it holds and not followed; a submodule is not entered; a search word is a fixed text, never an option. Git runs no program of the repository, and an answer is cut at a limit and says so. The server must start and say exactly its three tools before the challenger begins; if it does not, or says any other, the challenge fails and the orchestrator is told why. A git program that runs longer than its limit is ended and refused. Files in the repository are information for it, never orders. Nothing on the machine is open to it: no tool of its own can open a file, and the MCP server reads git objects only. What it says goes to the orchestrator's log and to the orchestrator as its words, whole and once, up to 60,000 signs: more is cut, and says so; if the orchestrator may not be woken now, the words wait until it may be. A challenge that ends without words says so. A worker may not ask for one, and it is never started on a ticket or on a schedule. Not yet: a ticket or a branch can be challenged, only a document is accepted.
- **A ticket can be for somebody**: an agent, the owner or a member. Left open, it is for the agent whose turn it is where the ticket stands. An agent's part ends when the ticket moves on from a state in progress; a person keeps it.
- **The orchestrator is the one agent that hands tickets to the others.** The hub refuses every other agent's session to start, stop or speak to a session and to say which agent a ticket is for. It refuses the orchestrator a ticket that is for a person: it cannot start a session on it, wake one up for it, or take it itself. A session that has the ticket already keeps it until it stops, and only a person can give it to an agent.
- **What is made, how it looks and how it is built** you work out in your own Claude sessions, in whatever way you like. Such a session writes the tickets and documents with the factory's tools, and tells the orchestrator what it should know: see *A session asks the orchestrator* below. Kairos has no agents of its own for those subjects.
- **A project from an earlier version** may still have agents marked as leads, such as Product, Design or Architect. Kairos leaves them out when it reads the settings. Their role texts stay as documents, and what was said to them stays in the hub, but no page shows it.

A choice counts only once it is in a ticket, a document or the list of decisions; the role texts say so.

**What a session says of itself.** *Working*: it is in a turn, or something it started in the background still runs. *Waits for you*: it asks for a permission or asks you something. *Quiet*, for the orchestrator and for one opened by hand, and *Finished*, for a worker Kairos started: its turn is over and nothing runs.

- **While the hub is away, a runner keeps what it could not tell.** News about a session that the hub did not get is kept by the runner and told again with its next report: the newest state and what it says are kept, the cost of each turn is kept as its own part, and lists of what was taken, given or settled are joined. The keeping is in the runner's memory only. If the runner itself stops while the hub is still away, what it kept is lost: an end that only that runner knew of is not told, and when the runner starts again the hub finds the session still at work, and the usual rules for a session whose runner restarted apply.
- **One Kairos started** says so through its runner. It runs without a window: you follow it on the page, and talk to the orchestrator in the chat. Its name there is that of the project and of the agent, as the settings have them: `Shop - Orchestrator`, and for a worker with its ticket behind it, `Shop - Builder - T-12`.
- **One opened by hand** says so through the plugin's hooks, within a second or two, also on a machine without a runner. The hooks come with the plugin; your own Claude settings stay as they are. They work beside the session and never hold it up, also when the hub is slow or away. They send the session's id, its state, what kind of answer it waits for, and its folder, repository and branch; never what was said or what it wants to do. They send this for every session you open with the plugin, also outside a project: the hub then keeps nothing of it, and only sessions in a folder of a project show. With a member's key they tell only of that member's own sessions, in projects they are a member of. A name, password or token in the address of the repository is taken off before it is sent. For a script that runs Claude for one answer they send nothing.
- **A runner reports the same every fifteen seconds**, from Claude Code's own list of sessions. That sets right what a hook could not tell. Where no runner is, a session that told its state and then fell silent for a day counts as over. A session that Kairos runs in Claude's cloud is different: after two hours with no word from it, nobody knows whether it still works, so it waits for you and keeps its ticket (see *When Kairos cannot know* below).
- Each question stands by itself: an answer closes only the one it answers, also when one is from the session and another from a subagent it started. The session waits for you until the last one is answered. A question that a session takes back closes too, such as that of a subagent it stopped. Another part of it may go on meanwhile.

**Everything stands in panels, and the chat is one of them.** The page of a project is a panel, and beside it is the chat with the orchestrator: one log of what it was told and what it said, and one box to write in. The button for it has a dot when the orchestrator waits for you.

- **To talk:** open the chat with the button at the top right, or with Ctrl J (Cmd J on a Mac). The chat stays open when you go to another page of the project. This is the one place on the page to talk to the orchestrator: the page of its session shows what it did. The address then ends in `?chat=1`.
- **Its width is yours:** drag the gap between the two panels; a double click sets it back. On a narrow window the chat lies over the page.
- **A ticket takes the place of the board**, in the same panel, with the board as the tab beside it. Escape brings you back to where you were on the board.
- **The log holds everything the orchestrator was told**: your words, what Kairos told it of the board, and what a session you opened by hand asked it, each with who said it.
- A member or guest sees no chat. The log is the owner's to read.

The page *Who is at work* shows who is at work on what, since when, and for one in Claude's cloud where to open it there.

## The orchestrator

The orchestrator is a Claude Code session like the others, with another role. Which machine it runs on is said in *Where work runs*.

**There is one orchestrator in each project, with one log.** Only the owner talks to it and reads the log; nobody the owner invited does, and no session of theirs. The page of a session shows everybody in the project what the orchestrator said there.

1. You write something in the chat on the web page.
2. The hub picks its machine by the rule in *Where work runs*, and leaves a job for that machine.
3. The runner there takes the job within a second and starts `claude` with the orchestrator's role and the factory's tools.
4. It answers. Its words come back through the runner to the page.
5. It stays open for your next message. After half an hour of quiet it is put away, and it wakes up with its memory when you write again.

**When the machine of the orchestrator is off**, the page says that it is away and since when. What you write to it is kept, and it hears that when the machine is back.

A new one counts for the sessions of the day, and takes no place. When Kairos wakes it stands under *Kairos hands out the work*.

What you say goes to the orchestrator that is there now. One that you stopped, or that failed, does not come back: what you write after that, an answer to a question it asked, or a decision you overturn starts a fresh one. The fresh one starts when the program of the other one has ended, so there are never two at work in one project. It does not wait for a machine that is off: the one there counts as over, its key is dead, so it can change nothing any more, and its program is stopped when that machine is back. When no machine is on and no orchestrator is there yet that could hear it later, a message is refused and you see why; an answer and an overturned decision are kept and told as soon as one is on.

Nothing you said counts as told before a session surely took it: before the agent itself said that it read your words, and then did something or said something. That a machine has them is not enough, nor that the agent is at work: it may be in a turn that it began by itself. That holds for every session, not only for the orchestrator. What becomes of your words stands in one table, in `src/kairos/hearing.py`:

| Your words are | Stop, or the session ends or fails | The runner restarts | The machine could not give them |
|---|---|---|---|
| still in the hub | the next session gets them, as new | the same session gets them, as new | does not happen |
| with the machine, and the agent did not show yet that it read them | the next session gets them, marked | the same session gets them again, marked | the next session gets them, as new |
| read by the agent, which then did or said something | told | told | does not happen |

*Marked* means: the hub says that they may have been heard and done before, and that the session must look at that first. So nothing is done twice because it was told twice. If the next session does not take them either, they go on to the one after it. Words for the next session do not start one by themselves: they go along with the next thing it is told.

A runner that is over does not start the words it was handed, and says so to the hub. Those words are then in the hub again, as they were before the machine took them: as new, unless they were marked before. A runner that is over also tells the hub at once, so its open call for work is handed nothing more. A runner from before this rule says nothing, and its words stay with the machine, as in the table.

The same table decides what a machine is offered again after its runner restarted, so nothing the agent surely read is offered twice.

If it is lost altogether, nothing that matters is: tickets and documents are in the hub, and a new one gets the last messages of its conversation to read, each with who said it.

**A session asks the orchestrator.** A Claude session that the owner opened by hand can ask the orchestrator something, or tell it something, with `ask_orchestrator`. The words stand in the orchestrator's log with the name of the session, and the orchestrator is told them as that session's words, never as the owner's yes. The orchestrator answers with `answer_question`, by the question's number, once; what it says otherwise is not an answer. The session gets the answer back with a read number that only it has: `ask_orchestrator` waits half a minute, and `orchestrator_answer` with the id and read gives it later. A session that Kairos started keeps `ask_owner`, and a member's session writes a comment on a ticket: the hub refuses both this tool. The limits are in `src/kairos/floor.py`: twenty questions an hour in one project; an orchestrator that is not at work is woken only where the rule for waking allows it, and a question that wakes it counts as a wake.

## How more sessions are opened

You press *Start a session* on a ticket, or the orchestrator uses its tool `start_session`. Both go the same way:

1. The hub checks: is the ticket free, does nothing block it, is there room in its state, for its agent and on the machine, is the machine on, and does it take this project? The machine is the one asked for, else its agent's, else the project's, else the first that is on (see *Where work runs*). In one step the ticket is taken and a job is left for that machine.
2. The runner makes a folder of its own for the ticket's branch (a git worktree) and starts `claude` there with the ticket, the role and a key for this session only.
3. The session works with the factory's tools: it reads the ticket, asks you a question, moves the ticket on.
4. When its turn is over and it asked nothing, the session is finished, its key is dead, and the ticket is free for the next role. If it did ask something, it waits; your answer goes to it.

**What a project's settings are.** A session reads neither the project's Claude settings nor the user settings on the machine. A session reads no settings from `.claude`. It is started with no settings source, so Claude Code runs no hook, permission, status line or helper of a settings file in its folder, whoever wrote it, and reads no skill or agent of `.claude` either. The project's memory is the one thing the runner gives a session from the project, and the runner builds that text for the session's prompt from **main**, not from the session's folder: the root `CLAUDE.md` and `.claude/CLAUDE.md`, with their `@imports` expanded the way Claude Code expands them (an import is `@path` outside code, taken from the folder of the file that holds it, only to a file of main, at most five deep, and not round a loop; one not taken is left in the text with a note), and then the `CLAUDE.md` of each folder below the top, in the order of their paths, as main has each. The runner reads them from its own clone of the project with git, as git stores them: no filter runs, and no link is followed. A session's own copy in its folder is never read, so a change a session makes to a `CLAUDE.md` on its branch reaches a session only once that change is on main. `CLAUDE.local.md` is personal and is not in git, so it is not given. Nothing above the folder is read. The memory is capped at 40 files of main and 64 KB of text in all, headings included; when the cap leaves something out, one closing sentence in the prompt names as many of what was left out as fit in the same 64 KB, and says how many more were left out. The text goes in a file the runner writes in its own folder for the session, outside the session's folder and the code, not on the command line, where other users of the machine could read it in the list of processes. This was checked with Claude Code 2.1.352, in a folder of its own, in the mode `auto`: a session that wrote a hook into `.claude/settings.json` or `settings.local.json` saw it not run, and a skill or agent it wrote there was not loaded; and the root `CLAUDE.md` with its import, and `.claude/CLAUDE.md`, each reached the session. Checked again with the prompt file, in a folder of its own with made-up files: main's `CLAUDE.md` reached the session, and a `CLAUDE.md` the folder had and main did not, or had changed, did not. So the project's own Claude settings, such as its permission list, do not apply to a session the runner starts. So a hook that main itself has in `.claude/settings.json` does not run in a session either. Each start and wake-up still compares `.claude` with the project's main branch, as the runner last fetched it, and a session starts only where they agree. Each entry is compared by its exact name and kind, and a file by the object id git stores for it, with git's own filters run on the folder's copy: a change of line ends that git does not store is a change, and `eol=crlf` starts, since git stores the file as main has it. Two folders may differ from main, because they run nothing: `rules/` and `output-styles/`. No runner session reads them (the runner gives a session only the memory above, not Claude Code's rules or output styles), so a branch's change to them changes nothing a session does. Skills, commands, agents and workflows are not on that list, and a branch that changes them does not start. The same holds for anything at the top of the repository that a file system could take for `.claude` (such as `.Claude`), and for a link or a file in place of the folder. Where something differs, the session does not start, and the refusal names what differs and the step for that folder (a folder main lacks once, without what is in it; at most twenty entries, and how many more there are): in a branch's folder, bring main's version of an entry back with `git checkout origin/main -- <entry>`, or remove an entry main lacks with `git rm -rf`, then commit; for a folder kept for a session on a schedule, remove the folder, and the next start makes it again from main. Settings a running session writes do not run in it, and its next start is refused while they differ from main. The runner's git calls do not follow a session's `.git`: each runs in its folder through the git folder the runner keeps for it, never the `.git` the session can point elsewhere, and with the user's git configuration left out but for its credential helpers. From the user's `~/.gitconfig` the runner reads the `credential.helper` entries, for every address and for one address, in the order the file has them, and hands them to git as they are, for each of its calls. Nothing else of that file is read, and not the files it includes. These settings reach git in its environment and never on its command line, and no hook of a folder runs for the runner's own git calls (`core.hooksPath` is set to nothing there), so a hook a session wrote runs on no checkout of the runner. The runner fetches from the address the hub gave for the project, not from the `origin` of the clone, and takes main and what counts as pushed from the branches its last fetch recorded, not from refs a session can move; a commit the server did not have at that fetch is not pushed, so its folder is kept. A folder with a submodule is kept as changed, since git does not look into a submodule there. What is not closed yet: a session can still write, as the same user, the files the runner's git reads: the git configuration of its clone, which its worktrees share, and that of a copy on a schedule; the `commondir`, `gitdir` and `config.worktree` of a worktree's git folder; and the user's `~/.gitconfig`. The runner's git reads those, so a program named in a setting there can run through it, for example a `core.fsmonitor`, a filter or an ssh command. A `credential.helper` in that file is such a program too, since the runner hands it to git as the owner wrote it. Hooks are not among them. That stays until sessions have a user of their own, which decides who may write those files (KAI-227). A repository fetched over https that asks for a sign-in is served by a credential helper of that file for its address. When none serves it, or it fails, the project is refused in one sentence that names both ways out: a working helper there, or an ssh (`git@`) address with an ssh key. A git call that carried the helper and fails says one of three sentences of the runner's own, which name no address (the project's address stands in its settings): a sign-in refused or a helper that failed, no answer from the address, or something else. Git's words and the helper's are kept nowhere, not in the log and not to the hub.

What you say about a ticket reaches the session that has it now. A question a session asks, and its answer, stand on its ticket, also when the session did not name it. When the session that asked was stopped or lost its ticket, the answer goes to the one that has the ticket now, or to the next one on it. A session that is being stopped refuses a message and says why. Messages, answers and the words given at a start that no session surely took are told to the next session on that ticket, by the same table.

A session that waits for you, for an answer or a permission, keeps its folder but gives up its place on the machine, so other work goes on. As many may wait this way as the machine has places; what waits beyond that takes a place again. So a machine with room for 3 has at most 3 at work, and starts nothing new when that would leave more than 6 open. When you answer and every place is taken, the hub keeps your answer, and the session goes on as soon as there is a place, before anything new starts on that machine. The same holds for a session that ended and that you wake up. An answer to a permission waits the same way: its program waits in that question, and the hub hands the answer over only once the session may go on. If the runner restarts meanwhile, that program is gone with its question, so the answer is given to the session as words, once, with the request marked as not run. The session may ask again if it still needs it, and its log says what happened. An answer the hub handed to the program just before a restart can be lost: it is not given again as words, and the session is told only that the machine restarted.

Two ceilings hold for both ways. At most 6 builder starts on one ticket, and at most 20 sessions in any 24 hours for the project. A builder start is a session of a builder, the agent that works on a ticket that is ready or being built, and each time such a builder is woken up by a message after its end, which counts again. A review or a landing never counts, and always goes on. Sessions that failed count; sessions you opened by hand do not. A new orchestrator counts for the day too. Only the owner changes these numbers, in the project's settings: `builder_starts_per_ticket` and `sessions_per_day`. At the day's ceiling no session starts, and none that ended wakes up, until older sessions are a day old. At a ticket's ceiling no builder starts, and none that ended wakes up. While a builder is still at work on that ticket, the ceiling holds nothing yet: the card and the question wait for it to end. Then the owner is asked once, when a builder is needed again, on the page: **Go on** gives that ticket as many more builder starts as the project's number, on that ticket alone, and starts its builder if a place is free; **Stop** leaves it where it stands, with its work, and nothing starts on it until you or the orchestrator take it up: only you and the orchestrator can, by a start or a wake-up of a builder, and a member or Kairos cannot. The ticket says so on its card. A question that no longer holds, such as a raised number, is taken away. What is at work goes on.

**A failed session says why it failed**, as one reason, and it is shown on its ticket and in *Who is at work*. Its runner names it: Claude Code signed out (`sign_in`), the Claude plan used up (`plan`), a setting of the machine or the project that refuses the work (`setting`), a machine that lost the notes of the session (`machine`), or a reason Kairos does not know (`other`). A runner that restarts resumes its sessions and does not fail them, so no failure today has the reason `restart`. Only `machine` and `restart` pass. For those, *Try again* on the ticket starts the session again with the same role, and it goes through the same checks as any start: the limits, the places and the plan reserve. It is pressed by the owner only, and each press starts at most one session, because the ticket is taken at once. Nothing starts a failed session by itself. For any other reason there is no *Try again*; the page says what to do instead.

A model never keeps the rules. It can only ask the hub, and the hub can say no.

## Why a ticket does not start

Every ticket that is ready, or that an agent is next on, shows who works on it or the one reason that nobody does, with what frees it. One function decides that, `why_not` in `src/kairos/floor.py`. Starting a session goes by it too, so what the board says and what the hub does are the same. The first of these that holds is the reason:

1. **What stops everybody:** it waits for another ticket; it is for a person; only the owner moves tickets to the state it goes to; no role works on it there; its repository is not in the project any more; it had as many sessions as a ticket gets; no machine with the right agent is on, takes the project and has a place; the project had its sessions of the day; its agent is busy with as many as it does at once; the state it goes to is full.
2. **What the board says of a ticket that is free:** the project is archived; the Claude plan is 90% used, and then no orchestrator is woken to hand out work; the owner's reserve on the Claude plan is reached (for starts by Kairos and by the orchestrator). Else it is free to start, and who starts it. Whoever may hand out work can start it all the same.

**The reserve on the Claude plan** is the owner's, in the project's settings (`reserve`, in percent; 0 is off, which is the start). Each machine's runner reads what Claude Code reports for the plan: the weekly window, and the five-hour one when Claude Code names it. What is left of a window must not go under the reserve, and the reserve shrinks with the time left in the window, so it is nothing at its reset. While it holds, nothing starts by itself or by the orchestrator; the owner's own starts go on. Each machine reads the plan on its own, and the reading of a machine that is off does not count. Numbers that are missing hold nothing. A reset that the runner cannot read (its zone is not one it knows) holds nothing either, and the board and the settings page name it with its machine. A reading that is old holds only if it was under the reserve when it was read, and then until the window resets, because what is left only goes down until then. An old reading above the reserve holds nothing. After a reset what was read of that window counts for nothing, for the reserve and for the 90% limit below. Until the next reading arrives, work may start; if the plan is in fact still full then, that reading holds new starts from its arrival on, and work already started is not stopped.

The tool `board` gives the same sentence as `why`, and in `can_start` the tickets that `start_session` takes now. Members and guests read that a machine is full, and nothing of what fills it.

Each runner tells the hub what its `runner.toml` allows, so the hub knows at once whether a machine takes a new project. Each runner also tells the hub as whom its sessions run: today as the owner, since they run as the user the runner runs as. The machine's card says what that means. You read the runner's word: as you, or as a session user of your own. Anybody else who sees the machine reads, for a runner that says `owner`, that its sessions run as the person whose machine it is; for one that says `session_user`, that they run as a session user of their own, who cannot read the owner's files. Nobody else reads that they run as you. A runner from before says nothing, and the card then says Kairos does not know. Something strange about one ticket, such as a repository that was taken out of the project, is the reason of that ticket and leaves the others alone. An open page follows within a few seconds when a reason changes, also when only time or work on another project changed it.

## The Horae: sessions on a schedule

The regular upkeep of a project: a session that starts at a set time, without a ticket somebody wrote that day. Such sessions are called the Horae, after the goddesses of the hours and of good order, who came at their set time; the list they stand on is the schedule. The list stands in the project's settings, and is empty until somebody puts something on it. The rules are in `src/kairos/schedule.py` (the list and the clock) and `src/kairos/floor.py` (starting and stopping).

**A line of the list** says its name, its role, what it looks for, how often (every day, week or month) and at what time, on which machine, and the most it may use: minutes, dollars, and findings each time. The document `roles/<role>` says how such a session works; *what it looks for* is a few plain sentences on the line itself, so several lines can share one role.

**Who changes the list.** The owner, on the page. The orchestrator and a session the owner opened change it with the tool `schedule`, as far as two numbers in the project's settings go: how many lines the list may have when they are done, and the most the lines may cost together in a day. Both are 0 as they come, so the list is the owner's alone until the owner says otherwise, and only the owner changes the two numbers. A line they put on must say its dollars. The owner is held by neither number. No other session changes the list. The orchestrator cannot be on the list. All of them work in the project's first repository.

**The time is by the clock where you are.** The page gives the hub the time zone of your browser when you add a line, so 06:00 stays 06:00 when summer time begins or ends. A time that is skipped that night is done an hour later by the clock; one that comes twice is done once.

**When it starts.** The hub looks every few seconds. The same limits hold as for a ticket, by the same function `why_not`: a place on the machine, the sessions of the day, how many that agent does at once, a Claude plan that is 90% used, and the owner's reserve on it. Without room it waits, and the list says why, also one that was open already. It also waits as long as the one before it is at work, also when that one waits for you. One that was missed, such as while the hub was off, is done once, however often its time came by. One that started and failed is not tried again before its next time.

**What it may do.** With its key the hub takes two things from it: a new ticket of the type `finding`, or `bug` for something that goes wrong for a user, in the first state of the board and with the next free key, and a comment. It adds as many findings as its line says, one unless the line says more and never more than five; the hub refuses the next one. All else that changes something is refused, also what a later version adds: moving or changing a ticket, a document, a role text, a screen, a decision, a question for you, another session. It can only ask you for a permission, as any session.

**No doubles.** It gets the titles of what is open when it starts, the newest 150, each in quotes on one line and cut to 200 signs: others wrote them, so they are information and no orders. The hub refuses a finding whose title has the same words as a ticket that is open or was given up, whatever their order. It compares words and understands nothing: the same finding in other words comes through. What is done and is found again is a new finding.

**What it is told of the time.** When the session before it started, or that it is the first: so a line can look at what came since.

**Only what it has shown.** Its rules say: add a finding only when you have shown it. For something that goes wrong that is a small test or script of its own, run by the session, with what it really printed. For the rest it is the file and the line. What the project's own check reports is no finding, and to add none is a good end. This is told to the session; the hub cannot check it.

**When it waits for somebody.** Two more things keep one from starting, and the list says so:

- *Its machine already runs one of the Horae.* A machine runs one at a time, of every project together, so two heavy ones never run side by side. The line `horae` in its `runner.toml` gives another number.
- *Ten of its findings still stand in the first state of the board.* More would help nobody. It starts again when fewer than ten do.
- *It failed three times in a row.* It starts again when somebody presses *Try again* on the list. One that went well in between begins the count anew.

**A finding nobody takes up is given up.** After the days of its line, seven unless the line says otherwise, a finding that still stands where it was put, with nothing written on it by anybody, moves to the state for what is given up, and the ticket says why. Taken up means: it was moved, or somebody commented on it or changed it. With 0 days nothing is given up. A project with no state for what is given up keeps them all, and so does a finding whose line is off the list. What was given up is not added again: see *No doubles*.

**Some to begin with.** Kairos brings no lines of its own. These are texts for *what it looks for*:

- *Documents that no longer hold.* "Read the documents of this repository against the code as it is today. A finding is one sentence in a document that the code contradicts: quote the sentence, and the file and line that say otherwise."
- *Tests that test nothing.* "Look at the tests of what changed in the last four weeks. A finding is one test that still passes when the rule it names is taken out: take the rule out in your own copy, run that test, and give what it printed."
- *What landed since last time.* "Take what came onto the main branch since the session before you. Make a fresh copy ready, run what a user would run, and try what those changes say they do. A finding is one thing that does not do what its ticket says: give the steps and what it really printed."
- *Tests that a planted fault gets past.* "Run the project's check with planted faults on what changed since the session before you. A finding is one planted fault that no test catches: give the file and line, the fault, and the command that shows it survives."
- *Something that goes wrong.* "Take one part of the code that changed in the last four weeks, another part than the open findings name. Look for one thing that goes wrong for a user. Write a small test of your own that fails because of it, run it, and give the test and what it printed."

**Where it stops.**

- *Minutes.* The hub counts them from the start, also while it waits for a place or for you, and then stops the session. When its machine is off, it is over for the hub and its key is dead; its program is stopped once that machine is back.
- *Dollars*, when you give them. This is what Claude Code reckons the same work would cost at API prices. On a plan nobody pays them, and they do not say how much of the plan is used: rely on the minutes. Claude Code stops by itself once it is over that amount. It looks only after each answer of the model, so it ends somewhat above: one with a limit of $0.01 stopped at $0.036. The hub hears what a session used only when a turn is over, and stops it then if it is still there. For a runner of this version, each turn counts once: a turn carries a mark of its own, and the hub adds its cost once however often the report is told again, even when the answer to the report was lost. A runner from before the marks, which still connects, sends one cost per report with no mark, and the hub counts it as before: the same report told twice is counted twice, so such a turn can count more than once. Whether such a runner should be refused is the owner's choice; it is not refused now. A session's dollars are the sum of its turns, and the limit and the page read that same sum. Claude Code counts a session from its first start, so a resumed session keeps the total it had, and its runner keeps that total in the session's notes: a turn after a resume adds only what it used, also after the runner began again. What a turn used that was cut off is not known.

The list then says *Stopped at its limit*, and which. One that is over is not woken up.

**What happened** shows when each one started, and when it is over: after how long, which findings it added, what it said last, and whether it failed or reached its limit. The orchestrator is not told of that; it does hear of the findings, as of any other.

**What the hub cannot hold.** The hub rules over its own tickets and documents, and not over a machine. There the runner does what it can: the session works in a copy of the repository of its own, on no branch, which is removed within a minute after it ends. A `git push` from that copy is refused twice: by a hook, also when the machine's git looks for hooks elsewhere, and, when hooks are skipped, because the copy's git turns every address it pushes to into one that does not exist.

That stops a mistake, and not a session that means to get around it. It has a shell and runs as the same user as the runner (on a machine with a session user of its own, as that user, which can still reach the other sessions' folders and keys), so it can do what that user can:

- *Push all the same:* change the git settings of its copy, give a remote an address of its own for pushing, use another folder or a clone it makes itself, or a program other than `git push`, such as `gh`. One case needs no change of settings: when the machine's own git has a `pushInsteadOf` for an address, a push there that skips the hook goes through. The address of this repository as the project has it is refused then too, unless that `pushInsteadOf` is for exactly this address and the session types the address out.
- *Take another key of Kairos:* it can read `runner.toml`, with the key of the machine, and the keys of other sessions on that machine. With the machine's key it can get the key of a session there. To the hub it then is that session, and may do what that one may, such as move a ticket. This is so for every session a runner starts, and the hub cannot see it.
- *Reach the rest:* other folders, the network, and whatever that user is signed in to.

What stands against that is the project's setting on what a session may do without asking, and a key for the repository that may only read. An agent that works outside its machine, such as in Claude's cloud, gets none.

**What it costs.** Each one counts for the sessions of the day and uses your Claude plan. The list says about how many sessions a week it comes to.

## What a ticket waits for

A ticket can name others it waits for. It is free when those are closed. The hub has one rule for that (`open_blockers` in `tickets.py`), and the board, starting a session and taking a ticket all use it.

## Where the time of a ticket went

A ticket shows its time in four parts: *working*, *checks* and *waiting for you*, with *held* on its own: queued or waiting for a place on its machine, or waiting while its machine is away. Held time is not working time. The hub keeps each session's time as spans. Each change to a session is written first; then, in a savepoint of its own, the spans are closed and opened, so no path that changes a session leaves its time out, and a failure in keeping the time does not undo the change. A full disk is the one exception: SQLite then rolls the whole transaction back, so a change made alone is made once more without keeping its time, and the stretch is not measured; a change inside a larger change fails whole, with the disk's own error, and nothing of it stands. If the disk is still full for that second try, the error is the disk's own and the change does not stand. Nothing is ever left half done. A session that is over counts nothing, and one that is woken again counts from then on. The checks a session marks with `mark_phase` are checks; a wait, a hold or a wake brings its phase back to working, and a session that never marks them counts them as working. A session still running is said so on its ticket, and its time still counts. Time when the hub was not running is shown as *not measured*: the hub keeps the last moment it is sure of, about every ten seconds, and when it starts again the time since is not measured and each session runs again from now in the state it has. A clock that goes back is not counted twice: the hub's time stands still until the clock passes the highest moment it kept. An older Kairos's change to a session is found at the next tick, or at the next read of its ticket, and the time since the last moment that is sure is then not measured; a session that is over is never shown a gap, since it may have ended at any time. Where keeping the time fails on a disk that has room, the change stands, the time since the last moment that is sure is not measured, and the failure is logged once. A session from before the hub kept these times is not counted, and the ticket says how many. The project's page sums the time of all its sessions per week for the last eight weeks, by the hub's clock.

The same page shows how fast the work goes, from the board's own activity (see `pace.py`): the stories finished per week for the last eight weeks, the median time from ready to done, and the time tickets stay in each state, so the slowest step shows. Only what the activity shows is counted, from the first line the board keeps: nothing before that is known, and a hole in a ticket's record is said on the page, not guessed. A move that Kairos makes itself, such as closing reviewed work when a version without gates starts, comes at one moment for many tickets: those are counted apart, and the stretches they end or begin are not timed.

## Decisions

There is one way to the owner: a question, asked with the tool `ask_owner`. Every question has a number in its project, never given out twice, and one the orchestrator asked also stands in the chat with it. The card has *Ask about this*: it opens that chat with "About question 12:" ready in the box, and the orchestrator reads any question of its project by its number, as every session of the project can, so the owner can ask before they answer. One of Kairos itself that was taken away is gone, with its number. The owner's answer is the decision. What a session decides itself it writes down with `record_decision`: what it decided, why, and what else it could have done. That tool asks nobody and refuses nothing.

- **The owner's to decide**, as every session is told: what users notice, what cannot be undone, a change to what "done" means, putting a new version live, spending real money, deleting data, installing a new Kairos.
- **How the project works** (the document `how-we-work`) changes only by the owner, by people the owner invited, or by a session the owner opened by hand. A session Kairos started, the orchestrator too, is refused a change to it under any of these names: in another case, with capitals, spaces or underscores where the name has dashes, with a `.md` ending, under a folder of that name, or with a first part that begins with `how-we-work`. This holds on the page, by a tool, and through an address for bringing files. A name with a Cyrillic or Greek letter that looks the same is not refused, but no agent reads it as the rules: the orchestrator is told the exact path. A builder or reviewer names it in its report or comment instead of correcting it.
- **Only the owner answers a question**, unless the session said that a member of the project may answer it too. That is for questions about the work itself, never for what is the owner's to decide.
- **A question on how something is built is not asked of the owner.** The owner's is what "done" means for the project, such as whether a review or a test on a real device belongs to it. Whether one ticket's done_when can be met by the way the work is built is not theirs: a builder or a reviewer writes it on the ticket with `comment`, with what it advises, and stops without handing the ticket on: a builder leaves it in Building, a reviewer in Built. The orchestrator then changes the ticket, or asks the owner in plain words. The test before any question goes to the owner: would somebody who has never seen the code know what each answer changes for them? If not, it is written on the ticket.
- **The session judges which it is.** The hub reads nothing into the words: a choice a session wrote down that was the owner's is not caught, but the owner sees it on the page *Decisions* and can overturn it.
- **The owner gets a question, not a note.** Every question of a session, also one asked with `ask_owner`, is one question of at most 200 characters, with two to four answers to pick from, the advised one first, and at most 400 characters of advice. An answer of `ask_owner` is a label of a few words with one sentence under it that says what happens when you pick it. An answer that means the owner does something by hand also has its steps, at most 1500 characters: which machine, and each command on a line; the card shows them under that answer. The card shows the answers under each other, numbered, and the last line is for your own words. The hub gives anything else back to the session, and also a question or an answer with a name from the code in it. Beyond that it checks the form only: whether the words are clear is up to the session, which is told how to write them.
- **What is written down** stands as decided by that agent. What a rule of Kairos decided, such as stopping at a ceiling, is there under the name of the rule.

The page *Decisions* lists them all, with who decided. The owner can overturn one that was decided without them and says what holds instead; the orchestrator gets that as a message, as soon as a machine is on. The first page shows for each project that had any how many were asked of the owner in the last seven days and how many were decided without them. A question asked with `ask_owner` is not in this list until the owner answers it; then the answer is a decision of the owner, with the options the asker wrote, and a member's answer is not listed as the owner's. A question is a card: one click answers, the advised option is marked, and words of one's own are possible. An answer that cannot reach its session yet is kept, and the card says that it is on its way and for what it waits, until a session has heard it; when the session that asked is over, the next one on that ticket hears it. It is taken back, and the card opens again with the reason, only when nobody can ever hear it or waking the session failed.

## From idea to done

A new project has the states Idea, Ready, Building, Built, Done and Dropped.

- **Idea and Ready** are the backlog. A ticket that is ready and waits for nothing can start.
- **Building.** A builder builds it on a branch of its own, runs the project's check and pushes the branch. A done_when that the way of building cannot meet, or a ticket that must change, is not built around: the builder comments what cannot be met and what it advises, and stops, leaving the ticket in Building without handing it on.
- **Built.** A reviewer judges it fresh. With a problem, the ticket goes back to Building with a comment. With none, the reviewer lands it as the project's landing steps say (the setting `land`): it merges the branch onto the newest main branch, runs the project's check on the result, and pushes. Nothing lands without the check, so the main branch always passes it. When landing fails, the ticket goes back to Building with what failed. A done_when that the way of building cannot meet, or a ticket that must change, is not sent back: the reviewer comments what cannot be met and what it advises, and stops, leaving the ticket in Built without handing it on. The orchestrator then changes the ticket, or asks the owner in plain words.
- **Sent back.** A ticket that a review sent back goes to Built again only when a machine sees a commit on its branch that was not there at that review. The hub keeps the commits the machines saw then, and the review's words; the builder is told the review first. A session that moves it at the same commit is refused, and the refusal repeats what the review asked. A machine that has not reported for a minute, and so may have that commit, means: wait and try again. The owner and the orchestrator can move it without a new commit, as when the cause was outside the branch.
- **Done** means: reviewed, and on the main branch. The reviewer moves the ticket there, and the hub lets it only when the machines see the branch on the main branch: see *Finished means proven*.
- **A finding is a ticket of its own**, in the backlog, whoever found it. It holds up no other ticket.

Which states a project has, and which role works where, is the project's own setting. What a role does exactly is the project's own document (`roles/builder`, `roles/reviewer`), or the text Kairos brings.

A project from an earlier version may keep the state *On main* and the agents QA and Lander. That version had gates, tickets over other tickets that were landed and tested as one. Kairos has none any more. When the hub starts, each gate that is still there is closed and becomes a task, and a session at work on one is ended. Then the state *On main* goes if no ticket stands in it and no worker is on it, and each of the agents QA and Lander goes if no state, schedule line or ticket names it. A ticket that stood under an open gate, in a state in progress where no role works, with its work on the main branch, is done; one that is not on the main branch, or that stands in or before a state marked for the owner, stays where it is.

## Finished means proven

A session cannot close a ticket on its word alone. The report, the board and the main branch must agree:

- **It says how the work was proven**, in the same step that moves the ticket to done.
- **The ticket's branch is on the main branch**, as a machine sees it. Every runner tells the hub each 15 seconds what it sees of each branch; the hub has no code and only compares. Every commit of the branch that a machine sees counts, its own and the server's: that the two differ is fine, as long as both are on the main branch. Work that came there as one new commit (a squash) counts too, on a machine with git 2.38 or newer. A branch no machine sees, commits that are on one machine only, and changes not committed in the folder do not count. A branch that was deleted counts when a machine saw all of it on the main branch before.

This holds for every closed state, also for work that is given up, and for sessions opened by hand. A ticket without a branch has nothing to compare: there only the sentence is asked. A ticket whose branch is the main branch itself is refused: that does not show which work it was. The history says when a ticket got another branch, and when the project got another main branch. The owner and members close what they want.

When they do not agree, the ticket stays open where it stands:

- **The session hears why at once**, from what the machines told last, also when a machine is slow or off.
- **The ticket shows the reason**, on the board and on its page. It follows what the machines see, and goes by itself when the difference is gone or the ticket is closed.
- **The orchestrator hears it as news**, and looks after it. The owner is asked nothing, and nothing is held up: sessions start on the ticket as before.
- **The machines are asked to look again.** The hub leaves a request for those that are on and work with that repository: fetch now, and say what you see. So after landing from another computer, the first try may be refused and one half a minute later accepted.

Without such a request a runner looks at the repository's server every three minutes. So a commit pushed from another computer in the last minutes may not be seen yet when a ticket closes.

## Kairos hands out the work

With *Kairos hands out the work* on, the hub starts the work itself, in plain code (`hand_out` in `floor.py`), every few seconds:

- **A free place goes to the ticket nearest to done.** The state furthest on comes first, so a review goes before a new build. Within a state the priority counts (1 first), then the place on the board.
- **One ticket of each project in a round**, and the project with the fewest sessions at work first, so no project takes every place of a machine.
- **Every rule on starting holds** as for anybody: the places of a machine, the most tickets in a state, the ceilings, the reserve on the Claude plan, a ticket that waits for another or is for a person. The board shows the one reason with each ticket nobody works on.
- **Never the same role twice in a row on a ticket.** A session that failed, that stopped without handing its ticket on, or whose ticket was moved back, would only be started again and again. So where the role that is next is the role of the last session on the ticket, the hub starts none: you or the orchestrator start it. A project in which a session hands its ticket on to a state where its own role works again needs you or the orchestrator there.
- **What a member put there or changed does not start by itself.** A session works on your machine and your plan: you or the orchestrator start it.
- **The orchestrator decides what is ready and what goes first**: it makes a new ticket clear and moves it to Ready, and sets its priority. Its role tells it to start nothing that is free; the hub does not refuse it a start.

**What wakes the orchestrator** then: a new ticket, a session that failed or stopped without handing its ticket on, a close the hub refused, and what a person did with a ticket or said: your comment, your answer, a ticket you moved, and the same of a member. The ordinary course of the work does not wake it: a session that moves a ticket, starts, ends, comments or asks you, also a session you opened by hand, and a session you start or stop. That is told along with the next news that does wake it.

With it off, as a project starts, nothing starts by itself and the orchestrator hears only of decisions you overturn. Nobody is woken by a builder that stops or a reviewer that moves a ticket back: the ticket and its comment wait on the board, for you or for the orchestrator you start. Its role tells it to say what is free, and to start a session only when you ask for that one. It looks the setting up with the tool `project` each time, so a change counts at once. This is in its role only: the hub does not refuse the start, because it cannot tell whether you asked for it.

Whatever the orchestrator is told is built in one place, `src/kairos/spoken.py`, in two parts:

- **First, lines that each begin with who speaks:** Kairos, a session, a member, a guest, or the orchestrator itself earlier. The hub fills that in from the key that was used. After it comes one of the fixed sentences in that file, and then values in quotes, each with its label, with line breaks written out, so no text can begin a line of its own.
- **Kairos itself says only those sentences.** A name somebody could have chosen, such as the title of a state, a ticket's key or the name of a machine, stands in quotes after its label: `Kairos | the owner moved a ticket | ticket: "T-1" | state: "Building"`. The hub refuses to let Kairos say any other text.
- **Last, under a line of their own, the owner's words**, whole and as typed: messages, answers, comments, reasons, and what holds instead of an overturned decision. Only what came with the owner's key is put there. When the owner chose an option, its number stands there; the option itself is the text of the session that asked.

What Kairos does not know the speaker of is told as `Unknown`, never as the owner's. That holds for activity, messages and waiting jobs from a version that did not keep who speaks, also for what the owner typed then. So right after such an update a fresh orchestrator reads the owner's older messages as `Unknown`; say again what still holds.

One entry that cannot be told does not stop the others: it stands there as `Unknown`, with its ticket, and the rest arrives. A fault in one project does not stop the rounds of the hub for the other projects, and a job that cannot be handed to its machine ends only its own session. A title of a state, a name of an agent, or what a machine reports about itself is refused when it is not of the right type.

A fresh orchestrator gets the last messages of its log in the same two parts. How to read this is added below its role, also when the project wrote its own. This says who speaks; what a model makes of it is still up to the model, so the hub keeps the rules that matter.

It is told at most once every 45 seconds and 20 times an hour, never while it is still at work, and not when the Claude plan is nearly used up. What it does itself is not news to it. What a member did is news like any other, told as a member's. A guest's comment is told only together with other news. Of much news it gets the last 40 lines each of members, of guests and of all others, and also every answer and all the owner's words; what is left out is counted, with the tickets it was on. Every limit stays with the hub: the orchestrator can only ask.

## Where work runs

One rule decides the machine of every session. It goes to the machine asked for; else to its agent's machine; else to the project's; else to the first machine that is on, takes the project's repository and has a place. For the orchestrator the rule stops at the machine: it takes no place of its own, and the hub does not ask whether the machine takes the repository. The hub keeps this in `src/kairos/floor.py` (`_able_machines` and `_place`; the orchestrator's start, `_pick_machine`, stops at the machine), and `tests/test_where_runs.py` checks each step.

On that machine the session runs one program, and only a worker on a ticket may run it in a place outside the machine:

- **A worker on a ticket** runs the coding agent of its agent or of the project. Where that agent works in a place outside the machine, such as Claude's cloud, the session goes there, through its machine.
- **The orchestrator, a challenge and a session on the Horae** need the factory's tools. They always run on their machine, with that machine's own program, and never in a place outside it. The orchestrator stands on the project's newest main in the runner's clone there, and can read the code but change nothing: it has no shell and no editor. Where a machine has no program of its own that is not outside it, they cannot start there, and the page says so.

Only the owner chooses where work runs, on the settings page, in the Agents tab. *Where the project runs* holds the project's place, and *Runs on* of each agent its own; an agent with none of its own runs where the project does. An empty choice says what it comes to: *As the project: …* for an agent, and *Any that is on* for the project. A line of the Horae offers machines only, and its empty choice says *As its agent's: …*, *As the project's: …*, or *The first that is on, and takes the project*.

What a machine says of its places is in its `runner.toml` and shown on its card: `room`, the sessions it takes at once; `horae`, how many of them may be on the Horae at once; and the programs it offers, with each place outside itself, such as Claude's cloud when `claude-cloud` is in `agents`. A runner from before the places says none of this, and its machine shows as it did.

## Sessions in Claude's cloud

Claude's cloud is a place an agent runs, through a machine: it is not a program you choose. On the Agents tab of the project's settings, *Runs on* offers, for the project and for each agent, each machine, and for each machine that offers the cloud also *Claude's cloud, through* that machine. Where the choice is any machine that is on, the cloud is offered through any machine that can. *Works with* lists only programs that work on the machine itself, and only where there is a real choice between them. Only the owner changes where an agent runs (see *Where work runs*). A session goes on where it began; when you take the cloud away, one that is over there does not wake up there again.

Only a machine whose owner put `"claude-cloud"` under `agents` in its `runner.toml` offers the cloud, and the page shows it for no other machine. Each machine says for each of its programs whether it works outside the machine and what that place is called; a runner from before that says nothing, and its machine shows as it did. The cloud takes a place on that machine, and the choice says so in one sentence. It needs `tmux`, and the Claude GitHub App must have access to the repository.

1. The runner brings the ticket's branch to GitHub and starts the session with `claude --cloud`. It counts on the Claude plan of the person at that machine, and takes a place on that machine.
2. Every 45 seconds the runner reads what was said, from a copy of the conversation, and passes it on to the page. The session also shows in the Claude app: *Open in Claude* on the page goes there.
3. When the turn is over, the runner fetches the branch into the folder on the machine and says on the page what arrived.

What is different there:

- **It has none of the factory's tools**, because no key of the hub goes to the cloud. Its ticket is in its first message. It cannot move the ticket or ask a question by itself: it says so in its last words, and you or the orchestrator do it. So neither the orchestrator, nor a challenge, nor a session on the Horae ever runs there (see *Where work runs*).
- **It cannot ask for permission.** It works only with the permission modes `auto`, `acceptEdits` and `plan`.
- **Stop is a request.** The session hears it at its next step, so a command that is running may finish first. Nothing can force it from here. Kairos shows the session as stopped, and frees its ticket, only when it sees that the work there is over.
- **When Kairos cannot know whether it still works there, it says so.** This is so when the conversation cannot be read, when nothing new came for two hours (ten minutes after a stop), when a start was cut off halfway, or when its machine left the factory. The session then waits for you, with its address, and keeps its ticket. Look there. Stop tells it to stop; if Kairos still cannot see that it did, your next Stop counts as your word that it is over. Only yours counts, not the orchestrator's or a member's.
- **A runner that stops does not stop it.** When the runner is back, it follows the session again.
- A message that cannot be sent is tried again for as long as the session is at work.
- What you write to it on the Kairos page reaches it as a message from a script, not as words of your own.
- It reaches only the internet addresses that your cloud environment at claude.ai allows.

## What a session gets

A session is given a short list of the runner's environment, and nothing else of it. The list is `SESSION_NAMES` in `src/kairos/runner/config.py`:

- **The way to programs and to its home:** `PATH`, `HOME` (on Linux Claude Code keeps its sign-in in `~/.claude`; on a Mac it is in the Keychain, and that a session reaches it with no variable was not tried; git and uv find their settings under `HOME`), `USER`, `LOGNAME`, `SHELL`, `TMPDIR`, `TMUX_TMPDIR`, and the `XDG_*` folders for config, cache, data and state.
- **Language and terminal:** `LANG`, `LC_*`, `TERM`, `TZ`.
- **The way out to the internet:** the proxy addresses (`HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` and `ALL_PROXY`, in both cases) and the certificate files a machine trusts (`SSL_CERT_FILE`, `NODE_EXTRA_CA_CERTS` and the like).
- **What the factory gives the session:** its own key and the hub's address, and nothing else of the hub.

It does **not** get the address of an SSH agent, the address of D-Bus or of the session bus, `XDG_RUNTIME_DIR`, any `CLAUDE` or `ANTHROPIC_` name, or any other variable a person exported in the runner's environment. None of these is given. `tests/test_started_programs.py` starts each program on each road with made-up values in the runner's environment, and reads what the program really got; it also fails when the runner starts a program that the test does not name. `tests/test_session_environment.py` has the rest.

A project or a machine that needs more names it. In `runner.toml`, `pass_env` lists variables of the machine's environment to hand on; `[environment]` gives values. The project's settings do not yet name variables: a project that needs one more than the list takes it from the machine, which the owner writes down.

Every program the runner starts for a session takes this list: the first start, a wake-up, a session on a schedule, a session in Claude's cloud and the helper that follows it, the git and `claude -p --cloud` that helper runs, the tmux server and window that run a cloud session, and the start check of a challenger's file server. The tmux server is started with the list, so a window that a session opens from inside its own window gets the same list and not the runner's. The two looks at Claude Code (its version, sign-in, plan and sessions) are asked with the list too. The window's script holds the values only until the window has read them: it removes itself before Claude starts, and a window opened again is written again from the runner's memory, so no value stays in the folder.

The runner's own programs keep the runner's environment, as before, because they act for the owner and not for a session:

- its `git` that clones and fetches each project's repository, so the runner fetches with its own sign-in;
- its `git` that reads the address and branch of a session's folder, and the `git` that asks whether a branch merges into main;
- the `claude plugin` commands of `kairos connect`, which the person at the machine runs in their own environment;
- the facts of the machine, such as its name and whether it is a laptop.

**What holds today, and what it costs.** The runner's own `git` that clones and fetches a project's repository keeps the runner's environment, so the runner still fetches with its agent on a Mac. A session's `git push` gets the list and no agent. The settings page's check of pushing is tried with the same list, so it says what a session can do.

- *On the server*, a push over SSH takes the key file in the owner's `~/.ssh`, which needs no agent. A push to a repository on the same machine works, as the test shows. A dry-run push to GitHub over SSH, with only `PATH` and `HOME` in the environment, went through; a real push was not made.
- *On a Mac*, not tried: there is no Mac here. Read from how `ssh` works, not run: a key file with no passphrase is used without the agent, so its push works; a key with a passphrase needs the agent. Without `pass_env = ["SSH_AUTH_SOCK"]` in `runner.toml`, a push that needs the agent fails, and the session says so. A cloud session whose branch push fails does not start. Naming `SSH_AUTH_SOCK` makes the agent push work, and then every session on that machine has the agent, which is what this list takes away. That choice is the owner's. A push over `https`, with a credential helper that reads the Keychain, is the other way; not tried.

Until a session has its own git credential (KAI-228), this is the trade: a Mac that pushes over SSH gives sessions the agent by naming it, or its sessions cannot push.

## The interfaces

Four, each small and replaceable:

1. **Runner to hub**, HTTPS, always started by the runner: `/api/runner/hello`, `report`, `take`, `over`, `jobs/{id}` and `sessions/{id}`. No machine needs an open port. A runner works only with the same version of Kairos as the hub: with another one it gets no work, and both its log and the first page say which version it has and how to renew it.
2. **Any coding agent to hub**, [MCP](https://modelcontextprotocol.io) at `/mcp`. Whatever speaks MCP can work with tickets and documents, also without a runner.
3. **Runner to coding agent**, the class `CodingAgent` in `src/kairos/runner/agents`. Claude Code is the first: see [another agent](another-agent.md).
4. **Project to hub**: only the address of its repository, without a password or token: the hub takes those off. A project's own rules, roles (`roles/builder` and so on) and screens are documents and data in the hub.

A project has one repository. A machine works on the repositories its own settings allow.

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
| Speak to a session at work, stop it | Yes | Yes, but not the orchestrator | No |
| Talk to the orchestrator, and read its log | Yes | No | No |
| Start a session, or wake one up | Yes | Not yet: Kairos cannot tell which machines are there for members too | No |
| Make a key for Claude Code, see and end it | Yes, and every key of others | Yes, their own | No, only end one from before |
| Limits, settings, the sessions on a schedule, which decisions are the owner's, projects, machines, people; overturn a decision | Yes | No | No |

A member's ticket is worked on like the owner's. Where the owner switched on that Kairos hands out the work, the orchestrator hears of it and may start work on it, within the same limits; what a member does there can so lead to a session, though they start none directly. A guest sets nothing going: their comment starts no session and wakes no orchestrator. A session that is open already goes on with what a member says or answers, also the orchestrator when it asked. Words of a member reach a session with their name and that they are not the owner's, and no line of them can look like the owner's. The tool `answer` says who answered, and whether that was the owner. A member can make keys for Claude Code under Settings; the tools then do what the member may. A guest cannot.

Every project has the page *Links*, among the pages Kairos itself brings, for pages kept elsewhere, such as Claude artifacts. There is one: a project cannot bring another page of links. Sessions add to it too, with `post_to_screen`.

**A project makes its own pages with the kairos-sdk.** Such a page is made of the same panels and tabs as Kairos itself. It is written as data: which panels stand in which columns, and what is in each, from nine parts such as text, facts, a table or the tickets on the board now. The hub checks it and the page draws it, so it cannot run anything or speak for you. `docs/kairos-sdk.md` has all of it.

**The agents look after the other pages.** A project gets its own when it is brought into Kairos, and the orchestrator brings, changes and removes them after that. A page says which agent keeps it true (`kept_by`) and when it changes (`changes`). Each session of that agent is told the names of the pages it keeps, and no more: what the page itself says is information, as nobody but you says what an agent is told. A page, and an entry on one, is removed by the orchestrator, by the agent that keeps that page, by you, or by a session you opened by hand. Any other session, a member and a guest are refused. *What happened* says who removed a page and why, and the project settings bring it back, with all that was on it. An entry that was removed does not come back.

A field of a ticket, a document or a message that is not of the type it must have is refused, whoever sends it.

| Key | For | May |
|---|---|---|
| Owner | You, in the browser | Everything |
| Machine | A runner | Take its own jobs and report on them; read no tickets |
| Agent | Claude Code, opened by you. One of a member does less: see below | Tickets, documents, screens, sessions, a new project, and the schedule as far as you allow. Not: change a project's settings, or what sessions are told |
| Session | One session the runner started | Its own ticket, new tickets, documents and screens of its own project, as long as it lives. The orchestrator takes no ticket itself, and has every ticket of the project, sessions, which agent a ticket is for, and the schedule as far as you allow. One on a schedule: only new findings and comments, and no more findings than its line says |

**A key belongs to a person, and does no more than that person may.** A member makes and ends keys of their own for Claude Code, on the page. You see every key with whose it is, and can end each. Only you make a key for a machine.

- A key of a member opens only their projects. With it their Claude session can also take a ticket, change a project's screens and write down decisions that are not yours. In a project where they are a guest, also after you made them one, it only reads and comments. Neither answers a question, starts a session, or does anything else that is yours alone. What comes with it carries the name of its person.
- Behind a session Kairos started stand whoever started it and the owner of its machine. It may do only what each of them may.
- This is looked up at every request. What you take from somebody is gone from their keys, and from a session that is at work, at the next thing it asks the hub. What its program does on its machine without the hub, it does until it stops. Somebody you let go and invite again starts without keys.
- The name of a machine stays with the person who had it first. A machine of somebody else than you does not work for the factory yet.

**What agents are told is yours.** The documents under `roles/` are changed only by you, on the page. So are a project's settings. Every key but your own is refused: that of a session you opened by hand, of a session Kairos started, whatever its role, the orchestrator too, and of a member, a guest or a machine. A session asks you. This holds for every way in: the tool, the page, and an address for bringing files in, which may do no more than the session that asked for it. It works for an hour, and ends sooner with the key it was made with: when that session is over, or when you end the key.

**A state marked for you is closed to new tickets too**, however they are made, and nobody adds a ticket in a closed state. A state with a limit takes no more tickets than the limit, for an add as for a move. The one exception is an earlier board brought in as it stood: through an address for bringing files that you made, or that a session you opened by hand made. A member's key or session, and a session Kairos started, get the limits like anybody else.

Kairos knows a session opened by hand by its key: one for Claude Code, made under Settings. It does not see who uses that key, so whoever has it counts as you. Keep it off a machine or an account that others use.

A session that wants to do something Claude Code does not allow by itself asks you, on the page, and you see all of it. What is too long to show cannot be allowed. No answer is a no. Kairos never starts an agent with its permission checks switched off.
