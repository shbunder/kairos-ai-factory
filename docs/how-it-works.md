# How it works

Kairos is an AI factory for a software project. The project's tickets, documents, questions and pages live in a
hub. Agents do the work: a Claude Code session works on one ticket, in its own folder and on its own branch,
on the project's own code. This guide gives the picture and the rules. Each file named here says the rest at
its top. A rule that a test holds is named by its file; it is not repeated here.

## The picture

```
  you, in a browser                      a Claude session you opened yourself
         |                                          |  plugin
         v                                          v
  +------------------------- the hub ------------------------+
  |  tickets, documents, questions, pages, the rules          |
  |  no code, no checkout, no model, no Claude sign-in        |
  +-----------------------------------------------------------+
         ^  runners call in: take jobs, report
  +------+-------------+                  +-------+-----------+
  | runner, a server   |                  | runner, a laptop  |
  +--------------------+                  +-------------------+
```

The hub keeps the state and decides. Runners do the work on each machine, and coding agents run inside their
folders. The page and the plugin are two ways in.

## The parts

| Part | Knows | Never does |
|---|---|---|
| **Hub** (`src/kairos/hub.py`) | Projects, tickets, documents, questions, which session has which ticket, the schedule, the keys. It keeps the rules, in plain code. | Run code, hold a checkout, call a model, or call a machine. Runners call in. |
| **Runner**, one per machine (`src/kairos/runner/`) | Which repositories its `runner.toml` allows, its folders and branches, how to start a coding agent, what the machine has. | Decide what gets worked on. Take a repository its settings do not allow. Start an agent with its permission checks off. |
| **Coding agent** (`src/kairos/runner/agents/`, Claude Code first) | Its ticket, its role, the code in its own folder. | Answer for the owner. Change the rules it works under. |
| **Plugin** (`plugin/`) | How to reach the hub, and what a session opened by hand is doing. | Work without a key. Hold up the session it watches. |
| **Project** | Its code and its repository. | Know that the factory exists. |

A model never keeps the rules: it can only ask the hub, and the hub can say no.

## Agents, sessions and tickets

A project has named agents. The **orchestrator** works for the whole project, decides what goes first, and is the
agent the owner talks to. The **workers** work on tickets; a new project has Builder and Reviewer. The owner sets
them under *Agents* in the project's settings, each with its model and its effort, from what the machines say their
coding agents offer. A role text is the document `roles/<id>`, or the one Kairos brings
(`src/kairos/roles/`).

- **A session** is one run of one agent on one ticket. The orchestrator has no ticket. A session holds its ticket
  until it stops, and only a person gives it to another agent (`src/kairos/tickets_claim.py`).
- **A session opened by hand**, in an editor or a terminal, is the person at work. The plugin's hooks tell the hub
  about it (`src/kairos/byhand.py`). When it moves its ticket to a state where an agent other than a builder is
  next, it gives the ticket up at once, and Kairos starts that agent while the session is still open; a move
  within its own work keeps the ticket (`src/kairos/tickets_move.py`). A session that claimed a ticket, and of
  which no machine and no hook tells anything within 30 minutes, loses it (`free_unseen` in
  `src/kairos/tickets_claim.py`).
- **A challenge** is a worker with no ticket, the role `challenger`. It reads one document at one commit, through
  a read-only server (`src/kairos/runner/reading.py`), changes nothing, and reports to the orchestrator.
- **A ticket** is for a person, for an agent, or left open. Left open, it is for the agent whose turn it is.

A choice counts only once it is in a ticket, a document, or the list of decisions (`src/kairos/decisions.py`).

## From idea to done

The states of a project are its own setting. A new project has these:

| State | Column | What happens there |
|---|---|---|
| **Idea**, **Ready** | backlog | A ready ticket that waits for nothing can start. |
| **Building** | active | A builder works on a branch of its own, checks it, and pushes the branch. |
| **Built** | active | A reviewer judges the work fresh and reports its result. A problem sends the ticket back to Building with a comment; none lets it go on. Agents never move a ticket: Kairos moves it, by the steps of its phase (KAI-333). |
| **Done** | closed | Reviewed. When its work is not on main, the ticket says so. |
| **Dropped** | closed | Given up. |

Each of these two states in progress is a phase whose one step is its agent. A project that is added with other states
or workers gets the phases that match them, and they follow a change of its states or workers until the owner sets the
phases (`_first_phases`, `src/kairos/projects.py`). A state whose next state only the owner moves tickets to gets none.

A command that sent a ticket back judges the same commit again only when an agent hands in that it is right
(`src/kairos/floor/phases.py`).

A done_when that the way of building cannot meet is not built around: the builder or the reviewer comments what cannot be met and what it advises, then stops, leaving the ticket where it stands.

**Finished means proven.** A person who closes a ticket by hand says how the work was proven, and
the hub checks that the ticket's branch is on main as the machines see it. Each runner reports what it sees of each
branch every 15 seconds; the hub only compares (`src/kairos/tickets_move.py`, `proven.py`, `landed.py`). When the
check fails, the ticket stays open and says why. A project with phases, as a new project has, or whose owner turned
`lands` off, is not held to that check: see *A phase with a command*.

**Every session on a ticket ends with a result.** A session hands in one result with `finish`: `success` or
`failed`, one sentence, and a report. Kairos keeps the commit, the machine, and when the session started and how
long it ran with it. A result is judged once, when its session ends, and only for the state the ticket stood in when it
was handed in. A session that is woken up after that and only answers a question changes nothing; one that works again
may hand in a new result, and both are kept. A builder's result never passes a review. A session that ends without
one, that crashes, or whose start is refused gets the result "could not run" with the reason, written by Kairos. A
session's result is for its own ticket only. The ticket shows its results, newest first. One that stops without a
result is asked for it once, before it ends (see Limits).

**A session in Claude's cloud hands in its result through its last message.** It has no key of the hub, so it
cannot call `finish`. Its last message ends with the result on lines of their own: `Result: success` or
`Result: failed`, then `Summary:` with one sentence, then `Report:` and the rest. At the end of each turn the
runner on its machine reads that message and tells the hub the result, with the commit the runner fetched for the
branch. Kairos writes the last turn's result when the session ends, so a turn that only asks a question does not
end it. A last message without the form, or with no commit the runner fetched, is "could not run", with the reason
(`src/kairos/runner/agents/claude_cloud.py`, `result_of`; `src/kairos/floor/results.py`, `hold` and `settle`).
Only a runner of protocol 4 or later tells it, since an older hub would not read it (`PROTOCOL` in
`src/kairos/__init__.py`).

A finding, a new problem a session notices, is a ticket of its own in the backlog. It blocks no other ticket.

## Who may do what

There is one owner. The owner invites others by the address they sign in with, as members or guests. The rights are in `src/kairos/who.py`.

| | Owner | Member, in their projects | Guest, in their projects |
|---|---|---|---|
| See a project | All | Theirs | Theirs |
| Comment | Yes | Yes | Yes |
| Write and move tickets, write documents | Yes | Yes, but not role texts | No |
| Start or wake a session | Yes | Not yet: the hub cannot tell which machines are there for members | No |
| Talk to the orchestrator, read its log | Yes | No | No |
| Limits, settings, roles, the schedule, machines, people | Yes | No | No |

A key belongs to a person and does no more than that person may. Every request looks the key up again, so a right
taken away is gone at once. A machine's key only takes jobs and reports on them. A session's key lives as long as
its session, and opens its own ticket and its project's documents and tickets.

**What is the owner's to decide**: what users notice, what cannot be undone, what "done" means for the project,
putting a new version live, spending real money, deleting data, installing a new Kairos. A session asks the owner
with `ask_owner`. Whatever a session decides that is not the owner's, it writes down with `record_decision`.

**A question on how something is built is not asked of the owner.** The owner's is what "done" means for the project, such as whether a review or a test on a real device belongs to it. Whether a done_when can be met by the way the work is built is not theirs: a builder or a reviewer writes it on the ticket with `comment`, with what it advises, and stops without handing the ticket on: a builder leaves it in Building, a reviewer in Built. The test before any question goes to the owner: would somebody who has never seen the code know what each answer changes for them? If not, it is written on the ticket.

**A question to the owner is one card**, on the home page and in its project. It says the ticket, how many open tickets
wait for it, since when, the question, the advice, and what each answer does. The cards come one at a time, with a list
of all: permissions first, then what holds up the most tickets, then the oldest (`src/kairos/floor/cards.py`). News that
only wants *Seen* is no question and stands apart. *Later* puts a card aside on that device until the page is loaded
again, and the question stays open. A card never changes while somebody looks at it: when its question ended meanwhile,
it says so and waits for a tap. When no session waits for an answer any more, the card says that and stays until the
owner presses *Put away*; the question and its answer stay in the project's history.
Where another device still shows that card, it says that it was put away and waits for a tap, as every ended question does.

**An open question holds its ticket, and the last answer frees it** (`src/kairos/holds.py`). While a question to the
owner about a ticket is open and no session has that ticket, Kairos starts no session on it, by itself or with
`start_session`, wakes none that is over, and starts no command of its phase; the board names the question by its
number. When the last such question is answered, the ticket is free for whoever is next, and nobody has to touch it. A
session at work, or waiting for its own answer, has the ticket and goes on as before, and so does a command that runs.
A question about a look holds in the same way, so no review starts before the answer. News that only wants *Seen* holds
nothing. What Kairos itself asks, such as the yes of a step or to a landing or *Go on* for a ticket at its most, holds only what its
own rule says.

So a question is enough, and a person's name on a ticket is for something only that person can do. The orchestrator is
refused when it puts a person's name on a ticket that a question holds. When every question about a ticket in the
owner's name is answered, the orchestrator is told so once (`tell_named` in `src/kairos/floor/board.py`): Kairos never
takes the name off by itself. The orchestrator may then take it off, but only a name that a session put there; one that
a person put there only a person takes off (`may_take_off`).

**A question about a look** (`look` of `ask_owner`) has one to four pictures, each at most 1 MB, with a name and a sentence
for who cannot see it; without one it is refused (`src/kairos/pictures.py`). A session puts a picture in with
`upload_address`, as it does for a page. The answers are always *Looks good*, or *Change something* with words. The
question about the files the owner names, and a step of the flow that is a person, ask for words with a *No* in the
same way. The pictures belong to one commit of
the ticket's branch, and the card says that they are old when the branch has moved on. They are removed 30 days after
the ticket closed, or after the answer when the question has no ticket; one that a page still shows stays.

**How the project works** is the document `how-we-work`. Only the owner, people the owner invited, and sessions
the owner opened by hand may change it. A session Kairos started, the orchestrator included, is refused under any
spelling of the name (`RULES` in `src/kairos/docs.py`).

## Where work runs

Kairos picks the machine of every session. Only the owner asks for one, and only when starting a session by hand.
**The owner divides the work over the projects**, 100% in all (`src/kairos/shares.py`), on the pillar of the home
page: a joint, dragged or moved with the arrow keys, changes the two projects beside it, and the - and + of a part move
the others in proportion. *Pause* in the opened row of a project brings it to 0%. A
free place goes to the project furthest below its share; one with no work that fits leaves it to the others. A
project at 0% is paused: nothing starts there by itself until *Resume* gives it an equal part.
What a project used is what its sessions cost, halved for every three days since. A session that began before 23
December 2026 may have been counted too high, so there it counts for no more than sessions of its role usually cost
since; the session itself still shows the cost that was kept (`_cost` in `src/kairos/floor/handout.py`).

Each time a place is free, Kairos goes through these steps in order, and the first that decides it stands
(`src/kairos/floor/place.py`):

1. **Asked for.** A session the owner starts by hand on a named machine goes there, or does not start.
2. **Only on a machine.** Commands of a phase, the orchestrator, a challenge and a session on the schedule run on a
   machine, as does every worker the owner did not allow in a place outside the machines. The exception is a job of
   the catalogue that does not read the board, when the owner allowed its worker outside: it goes by the steps below
   as a ticket does (*A job in a place outside the machines*).
3. **Where its work is.** After a session that ended without a result, the next one goes to the machine where the work
   it left stands (`_left_on`). For a worker allowed outside: work that stands on one machine only, in no commit or in
   commits that are not pushed, goes to that machine (`held_on`). When that machine lacks a need of the ticket,
   a machine that has it takes the ticket, if there is one.
4. **What only a machine has.** A ticket that needs what the place outside lacks, such as `xcodebuild`, `macos` or
   `docker`, goes to a machine that has it. So does a ticket of which two sessions there failed before
   they began (`CLOUD_TRIES`, `failed_outside`), and one that will need the owner's look (`look` of the ticket):
   a session outside cannot ask, or hand in pictures. The first question about a look sets that on its ticket.
   So does a ticket whose needs have the word `machine`, the builder's and the reviewer's alike: its workers must
   ask the owner, and a session outside cannot. It waits for a machine when all are full, and says so.
5. **Outside first.** Every other builder and reviewer goes to a place outside the machines, such as Claude's cloud,
   while it has a free place.
6. **Then a machine, at once.** When that place is full, or no machine that is on offers it, a machine with a free
   place takes it. Nothing waits for the place outside while a machine is free.

Where steps 3, 4 and 6 send a worker to a machine, it runs the machine's own program, also when the program chosen
for it is the one that works outside.

So machines keep their places for commands and for what only they can do. A machine is then chosen thus:

1. **Fits.** The machine is on, takes the project's repository, has the agent, and has every need of the ticket.
2. **Not kept.** A machine is kept for open work that only it can do, while Kairos would start that work there by
   itself if a place were free (`_kept_for`, `src/kairos/floor/rules.py`). Work that waits for another ticket, for a
   person, or for the owner or the orchestrator to start it keeps no machine. Nor does work that goes to a place
   outside the machines now.
3. **Own before outside.** A machine that runs the agent itself comes before one that runs it outside, such as
   Claude's cloud through that machine.
4. **Most free.** Then the machine with the most free places. A tie keeps the machines in name order.

Each choice or wait is one sentence on the ticket that says why: *Runs in Claude's cloud, through bunderserver: work
goes there first.*, *Runs on the Mac: it needs xcodebuild, and Claude's cloud does not have all of it.*, *Runs on
the Mac: it failed to start in Claude's cloud 2 times.*, or *Waits for the Mac: it needs xcodebuild, and both
places there are taken.*

**Needs** are plain words: a system (`linux`, `macos`) or a program on the path (`xcodebuild`). An area of the
project can have needs, and its tickets take them over. A machine only looks for a program and never runs it
(`src/kairos/needs.py`). Two words name no program: `any`, which stands alone and says any machine, and `machine`,
which may stand beside others and says a machine of the factory, whichever, never a place outside them. No machine
is asked for either, and the owner is never asked about them; Kairos does not guess `machine` from the words of a
ticket. A new word reaches the machines in the answer to their next report. The owner is asked about
a need that no machine has only when every machine that is on has answered for it; until then the ticket says that
the machines are being asked. A session whose machine lacks a program ends without a failed start, and its ticket goes
on to a machine that has it: Kairos starts it there by itself, where it starts the project's work. Where a Mac and a
machine that is no Mac both take the project's repository, a ticket says where it can run before it comes to a state
where a worker starts: it has needs of its own, where `any` is any machine, or its area is listed, where an empty list
is any machine (`_check_says_where` in `src/kairos/tickets_move.py`).

**A place outside a machine**, such as Claude's cloud, is a place an agent runs through a machine that offers it.
The owner allows it per worker: *May also work in Claude's cloud*, `cloud` in the agent's settings, off by default.
Only then does Kairos choose such a place, and then first, by the steps above: through the first machine, in name
order, that offers it. A session there takes no place of its machine. Such a place takes 8 sessions at once, through
all machines together, unless the owner sets another number on the Settings page, under Machines (0 sends none
there; `outside_room` in `src/kairos/floor/scene.py`). The machine's runner says what the place has, as it says what
the machine has: Claude's cloud has `linux`, `node`, `uv` and `browser` (`far_has` in its report;
`docs/another-agent.md`, *What Claude's cloud has*). A ticket whose needs are all among those may go there; one with
another need runs on a machine, and the ticket says why. A session there has none of the factory's tools and cannot
ask for permission, so the orchestrator, a challenge and a line of the schedule written by hand never go there, and a
job of the catalogue only when it can do without them. Its cost is not
known: it shows as *cost not known*, and counts in the shares of the projects with the usual cost of its project.
Its details are at the top of `src/kairos/runner/agents/claude_cloud.py`.

**A project with Claude settings of its own** (`.claude/settings*.json`) can work in Claude's cloud too. The cloud
loads those settings and runs the commands they name as hooks, by themselves, and Kairos cannot stop that. So a branch
with such settings starts there only when its commit has exactly the files of the project's branch as the server has
it now: then every file a hook can use was accepted there. Any difference, in whatever file, is refused before
anything is pushed, and so is a start when the project's branch cannot be read. The refusal says why on the ticket.
It counts as a start that failed there, so Kairos starts it again, and after the second it goes to a device, where no
hook of the project runs. So the first build of a ticket can go to the cloud, and a review or a repair of it stays on a
device. A job of the schedule works on the project's branch itself, under the same rule. A branch without such
settings goes there with any change. What may run in the cloud by itself is what those hooks start, such as the
project's checks (`make`, `uv run`), on the code the session changed since its start. Whether a worker may go to the
cloud at all stays the owner's switch (`why_not_there` in `src/kairos/runner/agents/claude_cloud.py`).

The orchestrator, a challenge and a session on the Horae that runs on a machine need the factory's tools, so there
they run the machine's own program, never one that works outside it.
On a project with phases of steps, a builder does not move its ticket, wherever it runs, so the ticket stays where it
is after the builder hands in its result. Kairos moves it only by the steps of its phase (KAI-333). A project on its
old rules, until its change-over, keeps the agents' own moves as they were: the agent moves its ticket, and its role
text says so (`src/kairos/roles/old_rules/`, KAI-337). Kairos then starts no second builder on it by itself:
the owner or the orchestrator does (`_left_undone`, `src/kairos/floor/rules.py`).
The settings say, under the machines, how many sessions work in a place outside a machine now, and how many may at
once.

## The home page

It answers two questions: does everything move, and does something wait for you. Every word on it comes from plain code
in the page and the hub's own records; no model writes any (`src/kairos/web/js/stands.js`).

- **The headline** is the first of these that holds: what waits for you (a question, or an open ticket given to you),
  what stands still, who is at work, nothing. *Answer* opens the questions under it, one card
  at a time, and names those tickets. News that only wants *Seen* does not count; it stands under the questions, and
  behind *News* when there are none.
- **A row for each project** has one sentence that says how it stands (a standstill with its cause, below), and then the
  open tickets, who is at work and what is for you. It opens in its place and shows the rest. A paused project is one
  line at the end.
- **The pillar** divides the compute, see *Where work runs*. It is there for the owner of two projects or more.

**Yesterday.** The small line says how many tickets were finished the day before and how many failed. It opens to a line
for each project, with how many landed, failed, were decided without the owner and wait for the owner now
(`src/kairos/summary.py`). It leads to *History* of that project, where the day stands whole (`src/kairos/history.py`).
Both are read from the hub's own records each time, and nothing is sent. A day runs from midnight to midnight by the
clock of the hub. A ticket that failed counts once; a session somebody stopped is not a failure.

The machines and the Claude plans stand in the settings and, in short, on the page *At work*, for whoever may see them.

## The bar and Kairos's field

Every page has one bar at the top, as `docs/page-design.md` says. In it stands Kairos, in a field that finds tickets,
documents and pages. His face and his line come from plain code too (`src/kairos/web/js/face.js`): what waits for you,
a project that stands still, and a machine that is off and holds tickets up. The hub works that last one out at once
(`held_by_off` in `src/kairos/floor/standstill.py`), and not after the half hour of a standstill.

## Starting a session

1. The hub checks the ticket with `why_not` (`src/kairos/floor/rules.py`), the same check the board shows. It takes
   the ticket and leaves a job for the chosen machine, in one step.
2. The runner makes a folder of its own for the ticket's branch (a git worktree), and starts `claude` there with the
   ticket, the role, and a key for this session only. A folder that is there already is first moved forward to the
   server's newest commit of the branch. When its own commits or changes stand in the way, nothing in it is touched
   and the start is refused, with what stands in the way (`_catch_up` in `src/kairos/runner/workspace.py`).
3. The session works with the factory's tools: it reads the ticket, asks the owner, comments on the ticket. It does not
   move the ticket: Kairos moves it, by the steps of its phase. On a project on its old rules, it moves the ticket
   itself, as its role text says.
4. When its turn is over and it asked nothing, the session is finished and its key is dead. If it asked a question,
   it waits, keeps its folder and gives up its place on the machine, so other work goes on.

**The hub never starts the same role twice in a row on a ticket by itself** (`_left_undone` in
`src/kairos/floor/rules.py`). Where the role next on a ticket is the role of its last session (that session failed,
stopped without handing the ticket on, or the ticket was moved back), the owner or the orchestrator starts the next
one. A start that failed before the agent said anything, because its machine or its program refused it, does not
count here: Kairos tries it again by its own rule (see Limits, below). Nor does a session whose machine lacked a
program, one that ended without a result (one more starts by itself, see Limits), or one that handed in its result
before a phase sent its ticket back, such as after a failed `make check`: the same agent starts again, within the
limits of the phase and of the ticket. That also holds when the orchestrator chose to send it back after its phase was
stuck, and when the ticket was moved to Ready after it was sent back, such as to wait for another ticket: it starts
once it waits for nothing.

**Limits**, set by the owner in the project's settings and enforced in code:

- The most builder starts on one ticket is `builder_starts_per_ticket`, 6 by default. Only builder starts count; a
  review never does (`tickets.builder_roles`).
- The most sessions in any 24 hours is `sessions_per_day`, 20 by default, except sessions that found their machine
  lacked a program (`src/kairos/floor/ceilings.py`).
- The most tickets in a state is `at_most`, 4 in Building by default. It holds back new work only: a ticket that goes
  back from a state in progress to an earlier one is never refused for it, whoever moves it. The state can then be over
  its limit, and nothing new enters until it is under it again. A ticket that stands in the state needs no free place
  in it, so its builder starts, before that of a ready ticket (`enters` in `src/kairos/tickets.py`). A ticket whose
  session waits for the answer to its question does not count (`state_full`), as that can last for days. Once it is
  answered it counts again, and its session goes on, also when the state is full by then.
- The most sessions one agent has at once is its `at_once`, any number by default. A session that waits for the answer
  to its question does not count here either (`_agent_full` in `src/kairos/floor/scene.py`). Once it is answered it
  counts again and goes on, also when the agent is at its limit by then. The places of a machine are counted on their
  own.
- A reserve on the Claude plan (`reserve`). At 75% of the plan, reviews and landings go before new builds; at 90%,
  nothing starts by itself and no orchestrator is woken (`src/kairos/floor/rules.py`).

A failed session says why, as one reason (`src/kairos/floor/sessions.py`). A reason that can pass by itself is a
machine, restart or crash failure; *Try again* is offered for those, and only the owner presses it. A session that
could not run for one of them is started again by Kairos, with the same role, after a pause of 1, 5 and 15 minutes,
three times at most in one phase of the ticket; then the orchestrator is woken with the reasons and nothing starts by
itself. A sign-in, a used-up plan, a wrong setting or a failure the session reported itself is never tried again by
Kairos (`src/kairos/floor/rules.py`).

**A session that stops without a result is asked once, before a new one starts** (`src/kairos/floor/handin.py`). It
still knows the work, and a next one would read it all again. Kairos only sees that no result was handed in: it does
not judge the work, and no model does. The same session gets one message: go on when work is left, or hand in, also
when that is `failed`. One that stopped on purpose, because its ticket cannot be met as it is written, is told not to
build around it but to say so with `failed`. The ticket says in one sentence that it was asked. A session in Claude's
cloud is asked for the form with the result in its last message instead. Each session is asked once; when it stops
again without a result, it ends, and the rule below holds. Not asked, and left to their own rules: a session with an
open question, one that somebody stopped, one whose last turn went wrong, as at a limit of the plan, one that named a
missing program, one whose program crashed or is gone, and one whose ticket was closed. Nor are the orchestrator, a
challenge and a session on a schedule. What holds back other words of Kairos holds this too: a Claude plan that is
nearly used up or under its reserve, and an open question about the ticket. Then the session ends without being asked.

**A session that broke off is followed by one more** (`_broke_off` in `src/kairos/floor/rules.py`). It ended without a
result and without a word, or failed for a reason nobody named, such as a machine that was too busy. Kairos starts the
same role once more after the pause of a minute, also when the ticket was put back in Ready since. When that one ends
without a result too, whatever the cause, nothing starts until the owner or the orchestrator looks. This does not hold
for a session that handed in `failed`, for one that somebody stopped, or for a ticket that somebody moved while its
session worked, or put in a state in progress after it.

**What it left behind is not lost.** The session after one that ended without a result is told that there may be work
in no commit, or not pushed. When a machine says that it has such work, the session goes to that machine, and waits
for it when it is off or full (`_left_on` in `src/kairos/floor/place.py`). Two things go before that: a machine the
owner asks for by hand, and a need of the ticket that the machine lacks.

A session that hangs is named, from what its runner last reported (`stuck` in `src/kairos/floor/sessions.py`):
*silent* when it is at work and said no line for 45 minutes (`SILENT` in `src/kairos/__init__.py`, not a setting),
with the step its last line shows and when that began, since it may still run; *gone* when its machine went off with it at work. One
that waits for a person is never named. The time it waited, was cut off by a restart, worked outside its machine, or
its machine was off or asleep, is no silence: that counts from when it is back. When the hub itself was away, as
after a restart, no session is named gone in its first minute: each machine first gets the time to call in. Being named changes nothing by itself:
the page puts Stop and Message beside it, and the orchestrator is told once. A program that says nothing for the same time after its input was
closed is ended by its runner, and its ticket says so. One whose permission question is open is not ended, and its
silence counts from the answer. The session is then over, or failed when it was in a turn.

What a session started ends with the session (`src/kairos/runner/programs.py`). While a session is open, its runner
follows every program that comes from its agent: a child of one of them, or one in a group or a session one of them
leads. That still holds once a program has lost its parent, or has a group of its own. On Linux the session's id is in
the environment of each of its programs too, and that is read; a Mac shows no program's environment to another, so
there only what was followed counts. When the hub says the session is over, what is still alive of it is asked to end,
and after 10 seconds whatever is left is ended. The session's log names each program. A session that only waits, for
an answer or for its next words, keeps its programs; one that is woken after it was over starts what it needs again. A
program in the session's folder that began while the session was open, but that nothing shows to be its own, goes on,
and the log names it. Nothing else is ended: not the runner, not a program of the owner or of another session, not a
command of a project (a landing), and not a session in Claude's cloud. While an install holds the machine, nothing is
ended. The programs followed and the hub's word that the session is over are kept in its notes, so a runner that
starts ends what the one before it did not get to. Of each session it finds there with no such word, it asks the hub
once whether it is over. After a job of a session that failed, such as a wake-up that was refused, the runner asks the
hub that too. A session that is woken while its earlier programs are still being ended is followed anew from there.

## The orchestrator

The orchestrator is a Claude Code session with its own role: one per project, with one log. Only the owner talks to
it, in the chat beside the page. Its program is closed after half an hour of quiet, and a message wakes it again
(`ASLEEP` in `src/kairos/runner/run.py`). Claude Code shortens its talk
well before it would for another agent, because every step reads the whole talk again (`LEAD_WINDOW` in
`src/kairos/runner/agents/claude_code.py`).

It never takes a ticket itself (`src/kairos/tickets_claim.py`). It never starts or wakes a session on a ticket that
is for a person. It cannot change the project's settings, the roles or `how-we-work`, and it cannot be on the Horae
list.

It is woken only when the owner turned `coordinator` on. Then a new ticket, a session that failed or stopped
without handing its ticket on, a close the hub refused, a ticket that only it or the owner starts again (*stuck*),
a built ticket whose work is already on the main branch as the machines see it (told to close it), a session
that is silent or gone (see above), and what a
person did or said wake it. Each of these is named once for each time its reason comes. The
ordinary course of the work does not: a session that moves a ticket, starts, ends, comments or asks you does not
wake the orchestrator. With `coordinator` off nothing starts by itself. Nobody is woken by a builder that stops or by a reviewer whose result sends a ticket back to Building: the ticket and its comment wait on the board for the owner or for the orchestrator the owner starts. What it hears is built in `src/kairos/spoken.py`, with the owner's words last, whole
and as typed.

**Words given to a session** count as told only once it surely took them. Words it may have heard without confirming go on to the next session, marked as such (`src/kairos/hearing.py`).

## The Horae: sessions on a schedule

The page calls them jobs, and so does everything a person reads.

The regular upkeep of a project is a session that starts at a set time, with no ticket written that day: the Horae. The orchestrator and a session the owner opened may change it, within the owner's limits of lines and dollars a day, both 0 as they come (`src/kairos/schedule.py`).

A due line waits for a ticket that could start on the same place. A line late by half its own rhythm goes before
new builds, but not before a review or a landing. A missed time is done once, however late. Each session stops at
its limit in minutes and, when given, dollars. Findings it adds are tickets of their own, and one nobody takes up
within the days of its line is given up, also past states the owner guards. Where the owner guards the state for
what is given up, it stays and no longer holds its line. The rules are in `src/kairos/floor/runs.py` and
`src/kairos/floor/rules.py`.

## The jobs that come with Kairos

Kairos brings a catalogue of upkeep jobs, one text file each (`src/kairos/jobs/`, read by `src/kairos/catalogue.py`).
The page *Jobs*, in the project's settings, shows them by group under *Add from the catalogue*, each with one sentence
and a switch. Turned on, a job runs from then on, with the time and the limits it proposes, and stands in the list of
its day, week or month. There you open it to change them, and to say what only holds for this project. An agent does
the same with the tool `schedule` and `job`, within the owner's two numbers. A job can be on once in a project.

- **A job that is on is an ordinary line of the schedule**, with the same clock and the same limits.
- **Its role is `sweeper`**, which comes with Kairos too (`src/kairos/roles/sweeper.md`). The project's own document
  `roles/sweeper` goes before it.
- **Its text is that of the Kairos that runs**, so a better one in a later version reaches the line. A line whose text
  was changed by hand keeps its own. The time and the limits are copied once, when it is turned on. When a later
  version no longer brings the job, the line waits and says so.
- **What it needs**, such as `chromium` or `xcodebuild`, is a program on the path of a machine, as for a ticket (see
  *Where work runs*). Without a machine of the project that has it, the job cannot be turned on, and the page says why.
  Its sessions go only to a machine that has it.
- **What came of it** stands with every line that is a role or a job (`src/kairos/upkeep.py`): the findings of its last
  10 runs, how many of them were taken up and dropped, and how many the last run added. That says which one to turn off.

**A job that looks only at new code does not start when nothing new landed.** Such a job says `new: yes` in its file:
Planted bugs and Security of what changed. At its time the hub compares the commit of the main branch, as the
machines last saw it, with the commit that branch was at when the last session of the job that finished its look
started (`nothing_new_since` in `src/kairos/floor/runs.py`). Is it the same, then no session starts and the job goes
on to its next time. No model is asked.

- It still runs only at its time, not at once when something lands.
- A session that failed, reached its limit or was stopped by somebody has not finished its look. The next one starts,
  and is told to begin where the last one that did finish began.
- The first run always starts. So does one when no machine has told the commit, and one whose text was changed by hand,
  as that text may ask for more than what is new.
- The page *Jobs* says it, such as *Nothing new landed since 28 December, so it did not start.*, until a session of the
  job starts again. It is no failure and no run: it wakes nobody and does not count in the last 10 runs.

A new job is one more file there. It names no project and no coding agent (`tests/test_catalogue.py`). A job whose
material is on the board, such as the rounds of a check, says `board: yes`. One that looks only at new code says `new: yes`.

### A job in a place outside the machines

A job of the catalogue can work in Claude's cloud, and goes there first, when the owner allows its worker there: the
worker with the id `sweeper`, under *Agents* in the project's settings (add one named Sweeper when there is none).
These stay on a machine (`_place_for` in `src/kairos/floor/place.py`):

- a job that needs what that place lacks, such as `xcodebuild` or `chromium`;
- a job that says `board: yes`, as a session there has none of the factory's tools (`may_go_outside` in
  `src/kairos/catalogue.py`): Flaky tests, Tidy board, Mistakes that come back and What the review missed;
- a job whose text was changed by hand, as that text may ask for those tools (`may_go_outside` too). With the text of
  the job put back, it may go there again;
- a job of which two starts there failed in the last 90 days, or for which that place is full.

**No key goes with it.** Its first message holds what it looks for, what the session of that job before it said last,
and the open tickets with their titles, the newest 150. It begins on the project's main branch as the repository's server has
it, and is told to push nothing. Nothing forces that there: what the repository's server lets the cloud push is what
holds.

**Its findings stand at the end of its last message**, in a fixed form: `Findings:` and their number, then for each one
`Finding:`, `Type:`, `Text:` and `Done when:` (`findings_of` in `src/kairos/runner/agents/claude_cloud.py`). The runner
that follows it tells them to the hub, and when the session is over the hub adds them by the rules of any session on a
schedule, with the name of the job: no more than its line says, and none whose title is that of a ticket that is open
or was given up (`src/kairos/floor/found.py`). A last message in another form adds nothing, nor does one that says
`Findings: 0` below its findings. What was left out, and why, stands with the job on the page *Jobs*. What it
wrote is text from outside: it is kept as a finding at the start of the board, and nothing in it is done.

Its limit in minutes holds: it is then asked to stop and to end with what it has. Its limit in dollars does not, as
what a session there costs is not known.

## A line of the schedule that is a command

A line of the Horae can be a list of commands instead of a role. Then no Claude session starts for it: a machine runs
the commands, as it runs a command of a phase or of the owner, and the result is kept on the line. The owner sets it
on the page, as the owner sets any line; the orchestrator may set one within the owner's numbers, but only the owner
names a branch the line may move (`src/kairos/schedule.py`, `src/kairos/floor/commands.py`).

- **What runs**: the commands, one a line, from top to bottom, on one commit. The script is the project's `setup`
  first, then each command; it stops at the first that fails. Each command is run in a fresh copy of the branch the
  line names, or the project's branch when it names none. Its time limit is the line's minutes, for all of them
  together (at most five commands, 3,000 characters in all).
- **When it starts**: at its time, as a session does (`starts` `time`); or when its branch has something new that
  passed (`starts` `new`): the branch's commit, as the machines last saw it, is not the commit of the line's last run
  that passed. Nothing is run for a commit that passed already. A line at its time is done once, however late.
- **Its place**: from its start for its minutes, a command line keeps a place on its machine. No Claude session starts
  there in that time that would take the place, and a ticket that would take it waits and says why. The settings
  show on each machine the hours that the command lines of every project keep there, and the schedule of a project
  shows the hours its own lines keep; a line that waits for a place says so.
- **The result**: each run shows when it started, how long it took, on which machine, and whether it passed; a run that
  failed says what its last lines were. A run that fails, or reaches its minutes, becomes one finding of the line, with
  the last lines of its output in it. While that finding is open, a later failure of the line is a comment on it, not
  a new finding. A run that could not run is not a finding: it is written on the board.
- **Limits, the same as a session on a schedule**: a missed time is done once. Three runs in a row that failed or could
  not run wait for *Try again*; only the owner, and the orchestrator within the owner's numbers,
  change the list.
- **Pushing**: a line pushes nothing by itself. Its commands may push, but only to a branch the owner named as the
  line's `moves` (shown as an arrow, such as `make promote → main`). After a command of such a line exits with 0,
  Kairos checks that the commit of the run is on that branch on the server. It judges as for a command of a phase
  that moves a branch (below): only on what a machine saw of the server after the run ended, in one place for both
  (`src/kairos/floor/looks.py`). Until a machine has looked, the run waits for its verdict and the line does not
  start again. If the commit is not there, the run failed, whatever the exit code said, and the board says why. In a
  project that lists its branches, the branch must be at exactly the commit the run proved: what came onto the branch
  it runs on meanwhile was not proven, so a run that moved it along failed too. A project with one branch asks only
  that the commit is on the branch, as before.
- **Where it runs**: only on a machine that takes the project's repository, speaks the same protocol as
  the hub (`PROTOCOL`), and is not under an install. The hub never runs code; the machine does.

A command may start a run on GitHub and follow it: the command is the same as any other, and GitHub's own tools do
the work. Kairos needs no code for it. For example, a nightly check on GitHub that runs on the branch `next`:

```
gh workflow run nightly.yml --ref next
sleep 15
gh run watch "$(gh run list --workflow nightly.yml --branch next --limit 1 --json databaseId --jq '.[0].databaseId')" --exit-status
```

`--exit-status` makes the command fail when the GitHub run fails, so the line fails with the output of `gh` as its
last lines. The sign-in for `gh` stays on that machine: Kairos neither reads it nor copies it, and it gets only the
names a session gets (`src/kairos/runner/config.py`).

## A project with two branches

A project can list its branches and say from which one new tickets start (`branches` and `start`, owner
only, in the project's settings beside the main branch), such as `next` and `main`, with new tickets starting
from `next`. A project that lists none has one branch, `branch`, and nothing of this chapter changes anything
for it. Each use of a branch says which of the two it means (`src/kairos/projects.py`):

| | Which branch |
|---|---|
| Where a new ticket's branch starts | `start` |
| What a session is told: `.claude`, the memory, every rule for sessions | `branch`, the main one |
| What a done ticket is compared with, and what *Done* says when the work is not there | `branch` |
| When a finished branch, or the folder of a finished ticket, is removed | once all of its work is on `branch`, not on `start` (*Finished branches*) |
| When a ticket that another waits for no longer holds it up | once its work is on `start`, as the machines see it |

**What sessions are told stays on main.** A session's memory is the `CLAUDE.md` of main, and its folder's
`.claude` is compared with main before each start, also when its branch began on `next`. Work that is not
proven must not change the rules of the sessions that judge it: a rule counts only once it is on main. So a
change of `.claude` that is only on `next` refuses the start of every ticket that has it, until main has it
too. To make this less strict is the owner's to decide.

**A job is the same steps as a phase, on a branch.** A job is a line of the schedule (*The Horae*): it starts
at its time, when its branch has something new, or by hand, keeps its hour, limits and text, and is a role or
a list of commands (*A line of the schedule that is a command*). The lines made from the catalogue are jobs in
the same way. A job of commands names the branch it runs on and the branch it may move, such as Prove on
`next`, `make prove`, then `make promote → main`.

- **Kairos never merges.** The command moves the branch, and Kairos checks afterwards, on what a machine saw
  of the server after the run, that the branch is at exactly the commit the run proved (`tip` of the look,
  `_past_proven` in `src/kairos/floor/commands.py`). Where it is at another commit, as when the command took
  what came onto `next` while it ran, the run failed, whatever its exit code: what was not proven was moved
  along.
- **A job that fails sends back the tickets it names.** The command writes their keys into the file that
  `KAIROS_RESULT` names; the runner hands that in with the outcome (`named`). Each named ticket that stands in
  a phase goes back where its phase sends a failure, first in line, with the job's sentence and output. That is
  no failure of its own phase. A job that names none makes a finding, as before. The branch it moves stays
  where it was.
- **A branch moved outside the flow is shown.** Kairos keeps each commit a step put a branch with an arrow
  at, and the first one it saw it at (`flow_tips`). When the machines see such a branch at any other commit
  while no step that moves it is open, the board and a card that only wants *Seen* say "main moved outside the
  flow", once for each commit (`src/kairos/floor/branches.py`). Kairos changes nothing of it. A project with
  one branch is not watched so.

**A phase can wait until the ticket's work is on a branch**: a step `{"kind": "wait", "on": "main"}`, of a
branch the project lists. It runs nothing and takes no place: it succeeds once the machines see all of the
ticket's work on that branch, and then the ticket goes on, as after any step. So a flow can be Landing
(`make land → next`), then On main (a wait for `main`), then Done: the ticket is done once the job Prove moved
main to a commit that has it. A ticket that came onto `next` after the commit Prove proved waits for its next
round. The runner says of each branch whether all of it is on each listed branch (`on_branches` in
`src/kairos/runner/workspace.py`), and tells the main branch itself too, so the hub sees where it is.

Not built yet: a job with a step that is a person, or with an agent step and command steps in one list; a job
is either a role or a list of commands.

## Finished branches

Kairos removes a finished branch by itself: its folder and the branch on each machine, and the branch on the server
of the repository. The hub says which may go (`src/kairos/floor/finished.py`), and the runner looks again before it
removes anything (`remove` in `src/kairos/runner/workspace.py`). A branch goes only when all of this holds:

- **Every commit of it is on the main branch**, on each machine that has it and on the server. That a ticket is done
  is not enough. In a project with two branches, work that is only on `next` keeps its branch. So does work that came
  to main as another commit, such as a squash, since the commits of the branch itself are then nowhere else.
- **No ticket on it is open.** Of a group, each ticket is closed.
- **Nobody works on it**: no session has it, also none you opened by hand, no command of a phase or of a job runs on
  it or waits to, and no line of the schedule names it.
- **Nothing would be lost with its folder.** A folder with changes that are not committed is never touched, nor one
  with commits that are nowhere else, also when the branch was moved off them, as by an amend. The log of the runner
  says why such a folder stays. Changes that one machine reports in the folder of a branch keep the branch on the
  server and on every other machine too. Files that git ignores, such as an `.env`, go with the folder.
- **Kairos named it**: `story/`, `gate/` or `group/` with the key of a ticket. A branch whose name somebody chose is
  theirs, and stays, also when a ticket is on it.

A runner removes only after the hub took its report, so the hub keeps that the work was on main, and a ticket stays
proven when its branch is gone. It does so each time it has fetched, every three minutes, ten branches of a project at
a time. The server removes a branch only when it still stands at the commit the runner saw: what somebody pushed
meanwhile stays. What could not be removed is tried again after an hour. A runner that cannot tell which sessions
are open on its machine removes nothing.

**To bring one back.** Settings, *Project*, lists under *Removed branches* each branch that is gone, with its last
commit and the command that makes it again; the ticket names that commit too. The commit is on main, so it stays.
Kairos leaves a branch that was brought back alone, until it has another commit. When somebody deletes it again, it is
back in the list.

Of a closed ticket whose work is not on main, such as a dropped one, only the folder goes, once all of it is on the
server. In a project with two branches it stays too.

## Interfaces

Four:

1. **Runner to hub**, HTTPS, always started by the runner, under `/api/runner/` (`src/kairos/hub_runner.py`). No
   machine needs an open port. A runner of another protocol (`PROTOCOL`) gets no work; one of another
   version with the same protocol does. A runner from before the number works only with a hub of its own version.
2. **Any coding agent to hub**, [MCP](https://modelcontextprotocol.io) at `/mcp` (`src/kairos/tools.py`). Whatever
   speaks MCP can work with tickets and documents, without a runner.
3. **Runner to coding agent**, the `CodingAgent` protocol in `src/kairos/runner/agents/__init__.py`. Claude Code is
   the first; see [another agent](another-agent.md).
4. **Project to hub**: only its repository's address, with no password or token (`src/kairos/address.py`).
   A project's rules, roles and pages are documents and data in the hub.

## What a session gets

A session gets a short list of the runner's environment (`SESSION_NAMES` in `src/kairos/runner/config.py`), and
nothing else of it. A machine that needs more names them in `runner.toml` as `pass_env`. Tests check what each
program really gets (`tests/test_started_programs.py`).

A new folder of a ticket also gets the files that `runner.toml` lists for its repository and that git does not know,
such as a local settings file. A session can read them. Only the machine says which, git ignores them in that
folder, and what is in them never goes to the hub (`src/kairos/runner/copies.py`, and *Files git does not know* in
[install](install.md)).

A session does not read the project's Claude settings or the user's, and no hook, permission or skill of `.claude`
runs in it. Only the user's choice of model is handed on, for an agent that has none in the project's settings. It gets the project's memory from **main**: the `CLAUDE.md` files of main, read from the runner's own
clone, also when its branch began on another branch (*A project with two branches*). A branch that changes `.claude` in a way that could run something does not start; the runner compares the
folder with main before each start and names the step that brings it back (`src/kairos/runner/workspace.py`).

These guards stop a mistake, not a session that means to get around them, since a session runs as the user of its machine. The files still open are named at the top of `workspace.py` (KAI-227).

**A builder does not push to the main branch.** In the folder Kairos gives a builder's session, git refuses a push
that would change the project's main branch, and says why. The builder's own branch goes through, and so do the
project's own git hooks. A reviewer gets the same folder without that refusal, so it can land with `make land`
(`guard_main` in `src/kairos/runner/workspace.py`). This stops an accident. It is no wall against a session that sets
out to get round it: `git push --no-verify` goes past it, as does a push from another folder. It does not reach a
session in Claude's cloud, which has no folder of the runner's. Only a rule for the main branch at the server of the
repository, such as GitHub's, holds for all of them. While the guard is there, git has `core.hooksPath` set in that
folder, so a tool that installs git hooks, such as `pre-commit install`, may refuse to; hooks that are installed
already keep running.

## A phase with a command

A state in progress can be a phase of steps: `steps`, in order, each an agent (the state's agent, a session), a
command (a machine runs it, with no session), a person (their yes is waited for) or a wait (until the ticket's
work is on a branch, see *A project with two branches*). Only the owner sets them, in the project's settings (`phases`,
`src/kairos/projects.py`). A phase with one command and no `steps` is one command step. For a command: its time
limit, where it runs, the branch it moves, the state a failure goes back to, whether one runs at a time, and how many
tickets one run takes together (`src/kairos/floor/phases.py`).

- **One command at a time for a ticket**: a command is given on what the ticket says at that moment, decided and given
  in one change of the database. A command's end and the move of its ticket are one change too, so a ticket that was
  just sent back does not get its command once more (`_go_on`, `src/kairos/floor/phases.py`).
- **Steps**: they run from top to bottom and stop at the first that does not succeed. All succeeded: the ticket goes on
  to the next state, and nobody moves it. A step that did not succeed is a failure of the phase.
- **Success**, exit code 0: the next step goes on. **Failed**: the ticket goes back to the state the owner names, with
  the command's output as a comment. A phase of steps may name its own state: its agent works it again.
- **The next builder is told why its ticket came back**, before anything else: which step failed, on which commit, the
  reason, and the end of the command's output (2,000 characters) or the start of the agent's report (4,000). A builder
  outside the machines cannot read the ticket. The output is given as information, not as an order. Only the latest
  return is told, also a no of a person and what the orchestrator sent back with a note, and nothing once the ticket
  has gone on past that step (`src/kairos/floor/returned.py`).
- **At most twice** for one ticket and phase: the third failure is handed to the orchestrator, and the ticket stays
  where it is. It chooses one with `choose_after_failure` (`src/kairos/floor/orchestrator.py`): try again, send back
  with a note, change the ticket (after an edit of it), ask the owner, or give it up. A failed step is never passed:
  `move_ticket` refuses it. Within half an hour, with no choice, Kairos asks the owner (`ask_if_unchosen`,
  `src/kairos/floor/phases.py`). The count is kept when a new commit comes.
- **A result counts only for its commit.** A new commit on the ticket's branch voids the results of its phase, and its
  steps run again. So does a command that ends when the branch has moved on since it started: what it says is void, a
  pass and a failure alike. A ticket sent back by a failed command waits for a new commit before that command judges
  it again. Its agent repairs meanwhile. When there is nothing to repair, as after a check that failed by chance, the
  agent hands in success on the same commit, and the command judges that commit once more. Its runner says on which
  commit the agent's folder stood when it ended: the same commit is judged again at once; another commit
  is judged once the machines name it. Until they do, Kairos asks each machine that is on to look at the server now
  (`_look_for_push` in `src/kairos/floor/phases.py`), and the first that looked decides. When the server does not have
  a new commit, as after a push that was refused, the ticket goes back with that reason. When no machine could look,
  they are asked again after a minute. Only where the runner said no commit do the machines get 90 seconds first. The
  failures still count, so the third one goes to the orchestrator.
  An agent's result counts for the commit its folder had when its last turn ended, as its runner says it then, also
  when the machines have not reported that push yet. The runner names the commits it builds on too: a machine that
  still names one of those is only behind, also when it is the only one left on. At any other commit somebody else
  pushed, and the result is void. This holds for an agent that is the last step of its phase too, as a review: its
  ticket does not go on with a commit that no step of the phase saw.
- **The whole check runs twice for a ticket**: once in the flow, and once at landing on the merged code. A builder
  whose phase has a command after it, in the ticket's branch, is told to run only the tests of what it changed and
  the linter; without one it runs the whole check. A reviewer is given what the flow's commands said when they passed
  on the commit it judges, and runs the whole check only when there is no such pass. From the second review on it is
  given the last one and its commit, and looks at what changed since. After the third failed review none starts by
  itself: that is the third failure of its phase (`src/kairos/floor/checks.py`).
- **Each command step** runs on a machine of its own, with the exact commit the step before it passed on: the runner
  checks that commit out, so the next machine judges what the last one did. A command in a fresh copy of another
  branch runs that branch as it is: its result counts for the commit the step before passed on, and a newer commit
  of the ticket's branch makes it void.
- **Could not run**: tried again after 1, 5 and 15 minutes, three times at most; then it is handed to the
  orchestrator as a third failure is, and the owner is asked after half an hour. A choice starts the count again.
- **Where it runs**: in the ticket's branch, or in a fresh copy of the branch the phase names. In a fresh copy the
  script that runs is the one on that branch, not the one of the ticket's branch.
- **A command that moves a branch** (`to`), such as a landing: after exit 0 Kairos checks that the ticket's work is
  on that branch on the server. It judges only what a machine saw of the server after the command ended. The
  machine that ran the command fetches from the server as soon as it ends, and hands in with its result whether the
  ticket's branch there is all on the branch moved (`on_server` in `src/kairos/runner/workspace.py`). Kairos judges
  on that at once. When that machine could not look then, as when the server was away or its runner started again,
  Kairos asks each machine that is on to look now (`differs` in `src/kairos/floor/looks.py`). That question is made
  after the command ended, and the machine fetches for it, so its answer is never from before the push and no clock
  is compared. One machine that sees the work there is enough. When all that are on have answered and none sees it,
  the command failed. When none could look, they are asked again after a minute. A machine that is off or behind
  makes no landing fail, and a machine's own folder does not count.
  A server may delete the ticket's branch once it is merged. Then the commit that the command was given is judged: on
  the branch moved, or not. So every machine that reached the server gives a verdict.
  Until the verdict the command counts as open: it is not started again, and it keeps its turn. Work that is not on
  the branch then, as after a command that exits 0 without pushing, fails the command, with what is missing and which
  machine saw it (`settle`).
- **Pushing**: a command that moves a branch may push to that branch of the project's repository, at the address
  the machine uses for it, and to no other branch or address. A command that moves none pushes nowhere, as a session
  on a schedule. That holds in the copy the runner makes for the command, and in a folder that the command makes
  from it, as `make land` does (`for_once` in `src/kairos/runner/workspace.py`). It stops a mistake: a hook refuses
  another branch, and `--no-verify` goes past that hook.
- **One at a time** (the default): one command of the phase runs over all machines at once. A waiting ticket says
  which one it waits for. The hub holds the turn: when a machine goes away while its command runs, the turn is not
  given on by the clock. The hub knows the command ended only when its machine hands in the outcome, which the runner
  does when it is back and finds the command's folder. Until then the ticket says that its command runs on that
  machine, which is away. Nothing else starts in that phase. When the machine is removed from the factory, its open
  commands could not run, and the turn goes on.
- **Together** (`together`, 5 when the owner sets no number, at most 20): a command in a fresh copy takes several tickets
  in one run, such as a landing with one check. When it is free, Kairos takes the first tickets that wait there, up to
  that number, and never waits for more: one ticket alone starts at once. With 1 each ticket has a run of its own. A
  command in the ticket's own branch always takes one.
  - **One machine** must have what all of them need. A ticket for which there is none is left out and has a run of its
    own, so tickets that need different machines are never in one group. So does a ticket without a branch. One that
    a step before passed on, such as a builder in the same phase, does join.
  - **The command gets** all the tickets in `KAIROS_TICKETS` and all the branches in `KAIROS_BRANCHES`, separated by
    spaces, and skips a branch that landed already. `KAIROS_COMMIT` is the commit of its fresh copy.
  - **It succeeded**: each ticket is judged by itself, on its own branch, and goes on.
  - **It failed**: that is a failure of none of them. Each then runs alone: what passes goes on, what fails goes back. The
    same holds for a ticket whose work is not on the branch moved after a run that ended with 0. A ticket stays alone
    until its branch has a new commit. **It could not run**: all are tried again after the pause, together.
  - **Who splits a group that failed**: Kairos or the project's script, never both, as each ticket would be checked
    twice. To leave it to Kairos, as Kairos does for itself, the script checks all branches together, once, and fails
    without splitting them. A script that splits by itself keeps the number at 1, and Kairos hands it one ticket at a
    time; to land several together, take the splitting out of the script first.
  - **The number**: beside it on the page Flow stand the most tickets that waited at once and how many runs failed, over
    the last 30 days (`counted` in `src/kairos/floor/groups.py`). A ticket shows with which others its command runs now,
    and ran before. The group is chosen in `_together`, `src/kairos/floor/phases.py`.
- **Where it may run**: only on a machine that takes the project's repository, speaks the same protocol as
  the hub, and has the needs of the command: its own when it names any, else the ticket's. Never in Claude's cloud,
  even when the project's agents work there.
- **Its own needs**: a command may name `needs` too, plain words such as `linux` or `docker`, set by the owner like the
  rest of `phases`. They take the place of the ticket's needs for that command, so a ticket that needs `macos` can be
  checked and landed on a machine with `linux`; `any` is any machine. They count for that command only: the sessions
  of the ticket, such as its builder and its reviewer, still go by the ticket's needs. When no machine has them all,
  the ticket's reason names only the words the command needs.
- **Started by itself** only when the project's `coordinator` is on, and the project has a share of the work.
- **Started twice**: a command that moves a branch must do no harm when it is started twice. A machine that loses its
  answer may be offered the command again, so its script checks what is already done first (for `make land`: a branch
  that is already on main is not merged again).
- **Landing**: there is no landing in Kairos. A reviewer on phases of steps does not land and is told so; where a
  command moves a branch, it is not told how work lands either. A project with phases is not held to the rule that a
  done ticket is on main. A ticket that is done while its work is on no main branch says so, as information, and its
  branch is kept (KAI-208). A project without phases keeps that rule, unless its owner turns `lands` off.
- **Files the owner names** (`owner_files`, owner only): a landing, a command step that moves a branch, waits
  for the owner's yes when the branch's commit changes one of them. The owner is asked with the files and the commit's
  subject; a yes counts for that commit only, a no sends the ticket back with the owner's words. It is asked and
  answered in the same way as a step that is a person, but always of the owner, and a yes to the one is no yes to the
  other. A branch that changes none of them lands with no question (`src/kairos/floor/phases.py`, `_wanted`,
  `_ask_for_yes`).
- **Built together** (KAI-319): the owner or the orchestrator puts 2 to 5 tickets that touch the same files in one group
  (`group_tickets`), before any of them has started; the first leads it. Tickets that have nothing to do with each other
  are not grouped: they run side by side. Refused: one ticket or more than five, a ticket that started or is in a group
  already, tickets that stand in different states, and tickets that need different machines, as one session builds them
  all on one machine.
  - **One builder** starts on the first, in one session, on one branch, `group/` and the first's key. It is told every
    ticket of the group, and builds them one after the other, with a commit for each whose message names its key. The
    others start nothing of their own: they say that they go where the first goes.
  - **It waits as one**: the group starts only when nothing that any of its tickets waits for is open, outside the
    group; a ticket that waits for another of the same group is built with it (`open_blockers`). An open question to
    the owner about any of them holds the whole group, as does one of them in a person's name. A group with a ticket
    that a member put there or changed last is not started by Kairos itself, and one with a ticket the owner will have
    to look at, or that needs `machine`, runs on a machine. One that had all its builder starts, or on which the
    owner said Stop, holds the group too. A rule that reads something of one ticket is asked of each (`_of_each`, `src/kairos/floor/rules.py`).
    A standstill counts a group once.
  - **One machine, for good**: a change of a grouped ticket's needs or area, or of the needs of an area, that would
    leave the group needing different machines is refused, until the group is closed (`one_machine_per_group`,
    `src/kairos/projects.py`). A program the group's machine lacks becomes a need of every ticket of the group.
  - **They move as one**: each move of the first takes the others along, by its phase or by a person, so one check, one
    review and one landing judge the whole group, and it lands as one branch. A command is told each ticket of it in
    `KAIROS_TICKETS`. Nobody moves one of the others alone. In a state with a limit the group counts once.
  - **A commit for each**: the group leaves its builder's state only when each of its tickets has a commit on the branch
    that names its key, as the machines see the branch; else that step fails, as any does. Each runner tells the
    subjects of a branch's own commits for this (`unnamed`, `src/kairos/tickets_group.py`). When no machine told them
    for that commit, the group goes on, and its move says that Kairos did not see it.
  - **Taken out** (`take_out`, by its builder, the owner or the orchestrator): a ticket that cannot be finished in the
    group goes back to the first state, without a branch, with its reason; the others go on. When it led the group,
    the next one leads it, with its session, branch and phase. A ticket closed with its group is not taken out.
  - A ticket lists its group. On the board each of them stands on its own way, or in Next under what holds it.
- **A step that is a person** (`who`, `look`): the ticket waits until that person says yes to the commit it is at
  (`src/kairos/floor/yes.py`). `who` is the owner or one member of the project.
  - **It asks with a card**, as every question to the owner. The answer goes to the hub, and the next round of its clock
    moves the ticket. No session and no command waits for it: it takes no place on a machine, and does not count for
    the limit of its state. As a command, it is only asked while the project's `coordinator` is on.
  - **Who may answer**: the owner, always, and the member the step names. No other member, and never a session or a key
    for Claude Code, whoever it belongs to (`may_answer`, `src/kairos/asks.py`). A named member who left the project
    stays named, and the owner answers.
  - **A yes counts for one commit.** A new commit is asked again, and the open question about the old one is taken away,
    as it is when the ticket leaves the step or the step names somebody else.
  - **A no goes back** to the state the phase names, with the words, which a no always has. It is no failure of the
    phase: it does not count towards the third, so the orchestrator is not asked. A no sends the ticket back
    once: the same commit is asked again only when an agent hands in that it is right, also when another step failed
    on it meanwhile.
  - **About a look** (`look`): the answers are *Looks good* and *Change something*, and the question shows the pictures
    that an agent handed in of that commit, with `pictures` of `finish`. So an agent must work before such a step in the
    flow. The one right before it is told so at its start, runs on a machine, and its success without pictures is
    refused, also when the commit had pictures before. When there is no picture of the commit all the same, nobody is
    asked: the ticket goes back for them, as after a failed step.
- A phase with an agent step needs the state's agent.
- **The page Flow** (project settings, *Flow*): a list from top to bottom, of the states with their steps. Open, a state
  or a step has its fields. The owner adds, orders and removes states and steps, and says where a failure goes back to;
  *Try it* runs a command once, with nothing moved (`src/kairos/web/js/phases.js`). A ticket shows its phases with each step, every
  round (result, time, and the report on a click) and one sentence: what runs now and what comes next
  (`src/kairos/floor/flow.py`, `src/kairos/web/js/flow.js`). The board draws each ticket in progress on its way through
  every step of the flow: at work, waiting, waiting for the owner, or standing still, with a red mark at a step it came
  back from and has not passed since; a ticket that waits to start stands under the kind of what holds it
  (`src/kairos/floor/way.py`, `src/kairos/web/js/marks.js`).
  A round is kept with the state it ran in (`results.state`).

## The change-over of a project to phases of steps

A project that was there before phases of steps (`flow` `old`) is carried over by a table, made per project
(`src/kairos/changeover.py`). Each of its states gets a row: the phase it has, who works there, and what a ticket
standing there does next: where a success goes, and where a failure goes back. Nothing moves a ticket by the switch.
The owner is shown the table first: `GET /api/projects/{project}/changeover`, with its digest. The switch is made by
`POST` with `do` `switch` and that digest as `shown`, and refused when the table has changed since, or does not hold.
`do` `undo` puts back the phases the project had before, and the project is `old` again. A project added now starts
on steps. A session open at the switch keeps the old rules until it ends: ending without a finish is no 'could not
run', so no second session starts beside it. The page does not show the table yet.

## A command of a project, with no session

The owner can run one command of a project once: `POST /api/projects/{project}/commands`, and the last ones with
`GET` (owner only, `src/kairos/hub_api.py`). The hub picks the first machine, by name, that is on, takes the
project's repository, speaks the same protocol as the hub, and is not under an install. No other place is looked
at, so a project whose agent runs in Claude's cloud still runs its commands on a machine (`src/kairos/floor/commands.py`).

The machine runs the command as a shell script, in a fresh checkout of the project's branch, with a time limit the
owner gave in whole minutes. It gets the names a session gets, plus `KAIROS_TICKETS`, `KAIROS_BRANCHES`,
`KAIROS_COMMIT` and `KAIROS_RESULT`, and no key of Kairos (`src/kairos/runner/command.py`). Each run has one
outcome, with one sentence and the last 4000 characters of its output: success (exit 0), failed (another exit, or
the time limit reached), or could not run (the command wrote `retry` into `KAIROS_RESULT`, or it ended without an
exit code). Three could-not-run results in a row stop that command until it changes. An outcome the factory did not
hear is sent again by the runner, with a growing pause, until it hears it. A runner that restarts while a command
runs finds it again by its folder and hands in its outcome; a command taken but not yet started when its runner
stopped could not run, and that is what is handed in. When a command is over, its checkout is removed and the programs
it left in the background end with it. A take that got no answer is offered again after the same
pause as any job, unless the runner holds the command: its take names the commands it holds, by their folders not yet
handed in. Nothing runs a command twice. A machine on an older protocol
gets no command, and its page says that it must be upgraded.

## Time and the page

A ticket shows its time as working, checks, waiting for you, and held for a place or a machine that is away (`src/kairos/clock.py`). Time while the hub was off is shown as not measured, never guessed. Pages a project brings are made with the kairos-sdk (`docs/kairos-sdk.md`); the look is in `docs/page-design.md`.

**Notices on the owner's devices.** A question or a permission that holds a session up, every question of an orchestrator, and a project that stands still (below) are sent, once, by web push to each device whose owner switch is on (`src/kairos/push.py`). Nothing else is sent: not what an orchestrator says otherwise, not what else Kairos itself tells or asks. The hub tries for a day, while the ask is still open: at every round in the first five minutes, then once a minute. The push service keeps it a day for a device that is off. An ask answered before its push went out is not sent. A tap on the notice opens that question. The message is a declarative one, with the whole address of the question (from `KAIROS_ADDRESS`), so the browser opens it by itself; a browser that does not know those leaves it to the page's script (`src/kairos/sw.js`). The hub calls the browser's push service, never a machine. On an iPhone the page must first be added to the Home Screen. The switch shows what the hub holds: the page asks the hub when it opens and when it is shown again, and a device the hub does not hold (never turned on, or dropped by its push service) is switched off there. A member has no switch, so a member's device gets the page's own notice. On a device where push is off, the open page gives its own notice of a new question while it is in the background, and gives none where push is on, so nothing is shown twice (`web/js/told.js`).

Each open ticket is at work, waits for something named, is with the orchestrator, or is with the owner, and its page line says which. A ticket with none of these is shown as a fault of Kairos (`_why_nobody`, `src/kairos/floor/board.py`).

A project with open tickets, and nothing at work or asked of the owner, says on its page why nothing moves, with the reason of its first open ticket. The line is written again only when that reason changes, and it wakes nobody (`tell_idle` in `src/kairos/floor/board.py`).

**A standstill is said at once, and why.** A project with tickets that could be worked on, and no work on a ticket for half an hour, is named once on the home page and in one notice to the owner's phone, with the cause that frees the most tickets first, such as "6 tickets wait for KAI-358, which waits for your answer". Work is a session on a ticket at work on a machine that is on, or a command a machine that is on has in hand; the orchestrator talking is none. A machine that is off is named with the number of tickets that wait for it, also behind another ticket, but not for a ticket that goes to Claude's cloud, and a step that failed or could not run on two tickets or more with the same cause is said as one fault of the flow, also once the owner was asked what should happen to each of them. A bare exit code is no cause: then the end of the output must be the same too, apart from what differs per run. A project the owner paused, at 0%, does not stand still. The line goes when work goes on, nothing is left to do or the owner pauses the project, and only then can the next standstill be told (`src/kairos/floor/standstill.py`). Typed words that only say the owner cannot answer now, such as "I can't now, maybe later", are no answer: the question stays open. An option the owner picks always counts, and so do words that may mean something else (`not_now` in `src/kairos/asks.py`).

## Where to read next

| To change | Read first |
|---|---|
| How a ticket moves, what must hold | `src/kairos/tickets_move.py`, `src/kairos/proven.py`, `src/kairos/landed.py` |
| What a job of the catalogue looks for | `src/kairos/jobs/`, `src/kairos/roles/sweeper.md` |
| Why a ticket does not start | `src/kairos/floor/rules.py` (`why_not`) |
| Where a session goes | `src/kairos/floor/place.py`, `src/kairos/needs.py` |
| What the orchestrator hears | `src/kairos/spoken.py`, `src/kairos/floor/orchestrator.py`, `src/kairos/hearing.py` |
| Limits on sessions | `src/kairos/floor/ceilings.py`, `src/kairos/floor/handout.py` |
| What an open question holds | `src/kairos/holds.py` |
| What the card of a question shows | `src/kairos/asks.py`, `src/kairos/pictures.py`, `src/kairos/floor/cards.py`, `src/kairos/web/js/asks.js` |
| Who may do what | `src/kairos/who.py`, `src/kairos/docs.py` |
| What a session gets | `src/kairos/runner/config.py`, `src/kairos/runner/workspace.py` |
| A session in Claude's cloud | `src/kairos/runner/agents/claude_cloud.py` |
