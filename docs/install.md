# Install it for good

## The hub and a runner, as services

On Linux with systemd, as your own user:

```sh
uv tool install git+https://github.com/shbunder/kairos-ai-factory
git clone https://github.com/shbunder/kairos-ai-factory && cd kairos-ai-factory
mkdir -p ~/.config/systemd/user && cp deploy/kairos-*.service deploy/kairos-*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now kairos-hub kairos-backup.timer
loginctl enable-linger      # keep going when you are not logged in
```

Sign in at http://127.0.0.1:7450 with the key in `~/.kairos/owner.key`. Then **Settings**, *Connect a computer*, with *Kairos may start work here* ticked, and:

```sh
kairos join http://127.0.0.1:7450 --repo 'github.com/me/*'
systemctl --user enable --now kairos-runner
```

`kairos join` asks for the key. No command takes a key as an option: it would stay in the shell's history, and other users of the machine could read it. Where a command needs one it asks, and what you paste does not show. A script gives it as the input: `kairos join ... < FILE`, with one answer on each line.

`~/.config/kairos/runner.toml` is the machine's own say, and only you change it:

| Line | Meaning |
|---|---|
| `repos` | Which repositories may be worked on here, in the short form the settings page shows: `github.com/me/thing` for one, `github.com/me/*` for all of one owner's. A whole address such as `https://github.com/me/thing.git` does not work here: no machine reads it that way |
| `agents` | Which coding agents may work for this machine: `["claude-code"]` unless you say otherwise. Add `"claude-cloud"` to offer Claude's cloud through this machine: Kairos picks the machine for a session that runs in Claude's cloud, through a machine with `claude-cloud` (see *Where work runs* in how-it-works.md). Nothing is switched on by default |
| `room` | How many sessions at once. One that waits for you does not count, up to this same number of them |
| `horae` | How many of those may be sessions on a schedule, the Horae. 1 when the line is not there |
| `root` | Where the clones and folders go, `~/kairos` unless you say otherwise. Only one runner works on a root at a time: a second one on it says so, waits a minute for the first to end, then stops, and leaves the first one's sessions alone. Two roots on one machine are two runners |
| `name`, `kind` | Another name for the machine; `server`, `laptop` or `computer` |
| `[headers]` | Sent with every call, for a door in front of the hub |
| `[environment]` | Given to the coding agent, like `ANTHROPIC_API_KEY` to use an API key instead of a Claude plan |
| `pass_env` | Names of variables of this machine's own environment that sessions are given too. Nothing by default. A Mac whose push over SSH needs the agent (a key with a passphrase) may name `SSH_AUTH_SOCK` here, and then every session on it gets your SSH agent. See *What a session gets* in `how-it-works.md` |
| `[copy."..."]` | Files git does not know, such as a local settings file, that are copied into each new folder of a ticket. Nothing by default. See *Files git does not know* below |

A line this version does not know stops the runner with a sentence that names it.

A session is given the list in *What a session gets* in `how-it-works.md`, and no more. Variables people most often miss, and that a session does not get unless the machine names them in `pass_env`:

- `SSH_AUTH_SOCK`: the address of the SSH agent, for a push over SSH with a key that has a passphrase, as on a Mac.
- `GH_TOKEN` and `GITHUB_TOKEN`: `gh`, and git over `https` with a token.
- `GIT_SSH_COMMAND`: an `ssh` other than the default one.
- `DOCKER_HOST`: a Docker that is not the default socket.
- `DISPLAY` and `WAYLAND_DISPLAY`: a browser that a project's tests open on the screen.
- `LD_LIBRARY_PATH`: libraries a project's tests load from a folder of their own.

A variable a project needs that is not on this list is named here, by the owner, in `pass_env`, and then every session on the machine gets it.

### Files git does not know

Some projects need a file to build or test that is not in the repository, such as a local settings file. List it on the machine, per repository:

```toml
[copy."github.com/me/thing"]
from = "~/kairos-files/thing"
files = [".env", "config/local.toml"]
```

The heading names one repository in the short form that `repos` takes, without a `*`. `from` is a folder on this machine that you make and fill yourself. `files` are paths from the top of the repository, and the same paths in that folder: here `~/kairos-files/thing/config/local.toml` is copied to `config/local.toml`. Put these lines below the ones without a heading, and start the runner again after a change.

- **Sessions can read what is copied**, and so can every program they start. List only what they may see, such as a key for testing, never one for the live system.
- The files are copied once, when the folder for a ticket is made. A folder that is there already gets nothing new. The copy a session on a schedule works in, the folder for reading, and a session in Claude's cloud do not get them.
- A file that is already in the folder is kept as it is.
- Git ignores a copied file in that folder, so it does not end up in a commit by accident. If the project's own `.gitignore` says that git must see the file, it is not copied.
- A listed file that is not there, or cannot be copied, does not stop the session: its log names the file. What is in a file is never sent to the hub or written in a log.
- A path that leads outside the repository or outside `from` is refused, also through a link. One in `.git` or `.claude` is refused too. A wrong path in `runner.toml` stops the runner with a sentence that says so; a link that leads outside stops the start of the session.

Only this file on the machine sets the list: the hub and a project cannot.

A session can do on a machine what its user can. If that user also holds things a session should never reach, make a user of its own for the runner.

On a Mac, run `kairos runner` in a terminal, or from a launch agent.

Kairos keeps no password or token with a repository's address. Of an `https` address everything before the `@` is taken off; of an address for SSH only a password, so the name in `git@example.com:me/thing.git` stays. So each machine has its own sign-in to a repository, in its own git: an SSH key, or a credential helper for `https`. An address that is not written plainly, such as one with a `/` in its password, is refused. A clone that a machine made with it keeps working there as it did; a new clone needs the machine's own sign-in, and the project's settings say so when it is missing.

What an earlier version kept was cleaned once, when the database was first opened by a version that cleans: the addresses of each project, what its sessions were told, and what they said (the activity, their last words, their log and the prompts of their jobs). A sign-in in those texts is found by its form, what stands between `://` and the `@` before a host, and taken out wherever it stands, in any project. The file is then written anew. The hub answers only after that: measured with a database of 420 MB on a busy machine it took 17 seconds, and a second start, or one with nothing to clean, less than a tenth of a second. Since 0.2.588 an older database is refused instead (see *A newer version*), so that cleaning is not done again. Whenever Kairos took a sign-in out of an address, then or when somebody saves one, it tells the owner with a question on the page: which project, and never the token.

Not cleaned is all other text: tickets (their titles and bodies), documents, questions, decisions, messages, the search index, the conversations with the orchestrator, and the setup command. In running text a sign-in is taken out only where it follows `://`. One with a `/` before its `@` but no `:` in front of that `/` stays, and so does an `@` after a `/`, which is a path. Older copies of the hub's data and the files on the machines keep what they had too. So always end such a token at the repository's server.

A machine that reaches GitHub with an SSH key, while the project gives an `https` address, says so in its `runner.toml`:

```toml
[rewrite]
"https://github.com/" = "git@github.com:"
```

A project whose `https` address asks for a sign-in gets the credential helper that the owner's `~/.gitconfig` names for that address (`git config --global credential.helper ...`, or `gh auth setup-git` for GitHub). The runner hands that helper to git. Of the rest of the file it uses only the ignore file it names, and only for a folder it copies files into. Without a helper that works there, the project is refused, and its address must be an ssh one (`git@`) with an ssh key. A session can write `~/.gitconfig` too: it runs as the user of the runner.

A machine that starts sessions in Claude's cloud needs `tmux` (`sudo apt install tmux`, `brew install tmux`). Nothing else does. Only a machine whose `runner.toml` lists `"claude-cloud"` under `agents` is offered there: the page does not show the cloud for any other, and only you, on that machine, decide to add it.

## Claude Code on a machine that joined

The sessions Kairos starts reach the board by themselves. For the ones you open yourself, press **Settings**, *Connect a computer*, tick *My own Claude sessions here can use Kairos*, and on that machine run:

```sh
kairos connect
```

It asks for the key, tries it at the factory, installs the Kairos plugin, or brings the newest one when it is there already, and gives it the address and the key. Claude Code keeps the key with its own secrets. A session that is open already has to be opened again. From then on your sessions also say on the board at once when they wait for you. `kairos join ... --connect` does both at once, and asks for both keys: first the machine's, then the one for Claude Code.

On a machine that did not join, give the address too. With uv there, Kairos itself need not be installed:

```sh
uvx --from git+https://github.com/shbunder/kairos-ai-factory kairos connect https://factory.example.com
```

This needs a key for Claude Code. The machine's own key only takes work, and yours would let every session answer for you, so neither is taken. To stop it, end the key under *Settings*, *Keys*.

## From outside, through Cloudflare

1. A tunnel with `factory.example.com` to `http://localhost:7450`.
2. Cloudflare Access in front: an application for the whole host name that lets in only your own address, and later the ones you invite. Each host name needs its own Access application. One application that covers two host names lets a sign-in at one count at the other, and the hub takes any sign-in Access gives it as somebody's. The one exception is the plugin's application in step 3. A name the hub does not answer to gets *Not here*, whatever its sign-in.
3. A way through for programs. For **runners**, a service token: make one in Access, add a policy with the action *Service Auth* for it to the application, and join with it. Nothing opens to the world:

   ```sh
   kairos join https://factory.example.com --repo 'github.com/me/*' \
     --header CF-Access-Client-Id --header CF-Access-Client-Secret
   ```

   It asks for the machine's key, then for the ID and the secret of the token.

   The **plugin** on another machine (see `kairos connect` above) cannot send a service token yet. So it is the one exception to step 2: a second Access application on the same host name, with the policy *Bypass* for the paths `/mcp` and `/api/agent`. Programs go there with a Kairos key of their own; without one they get nothing.
4. `~/.config/kairos/hub.env`, then `systemctl --user restart kairos-hub`:

```sh
KAIROS_ADDRESS=https://factory.example.com
KAIROS_ACCESS_TEAM=my-team
KAIROS_ACCESS_AUDIENCE=the application's audience tag
KAIROS_OWNER_EMAIL=me@example.com
```

The hub answers only to the name in `KAIROS_ADDRESS` and to this machine's own. So a tunnel may bring `*.example.com` here.

With the Access lines, a sign-in at Cloudflare with your address is also your sign-in here. Without them, your key is.

**To let somebody else in**, do both: add their address to the Access application, and invite the same address under *Settings*, *People*, where you also say which projects they are in. Access alone opens nothing: an address you did not invite is refused. Others sign in only through Access, so without those lines nobody but you gets in. A browser that holds the cookie of your key is you, whoever signed in at Cloudflare: do not use your key on somebody else's computer.

## Copies

`kairos backup FOLDER` copies everything the hub keeps into one file while it runs, and keeps the newest fourteen. The timer does it every night into `~/kairos-backups`. Put that folder on another disk too. To go back: stop the hub, unpack a copy into `~/.kairos`, start the hub.

## A newer version

An update to this version starts from version 0.2.588, the one before it. A database that an older version opened is refused at the start, in one sentence that names 0.2.588: update to that version first, start its hub once, then start this one. Nothing is written to such a database. A database that 0.2.588 or this version opened is read as it is; what 0.2.588 left in it that this version does not use is taken out when it opens, with its rows kept.

On the machine of the hub, in a checkout of the main branch that is clean and exactly at `origin/main` (`git switch main && git pull --ff-only`):

```sh
make install
```

It refuses a folder that is not clean, or whose commit is not exactly `refs/remotes/origin/main` after a fetch, and says what to do about it. Files that are not shown by git's settings count too: an untracked file always refuses it. A detached checkout exactly at `origin/main` is accepted. Then it runs `make check`, and installs nothing if that fails: it changes nothing before the check has passed. On a machine where no Chromium starts, `make check` fails with the sentence that says so, and the install shows that sentence as the reason; set `KAIROS_CHROME` or `LD_LIBRARY_PATH` for the browser, then run it again. It installs with the versions `uv.lock` names, not with newer ones, and refuses a build that holds a file git does not track. The version is the count of commits and the commit itself, such as `0.2.308+g6bbb348` (the `g` keeps a commit of digits alone from losing its leading zeros, as uv would do), so a version from a branch cannot pass for main's: `kairos --version` says it. A copy installed from a git address says its commit too, and is not `.dirty`: the file uv leaves in its own checkout is not a change.

Once the folder is accepted, the install holds this machine: nothing new starts on it, and no words go to a running session, until the install is over. The ticket says why, on the page. The hold is kept while the install runs, and it ends when the install ends, also when that fails; an install that was killed leaves a hold that runs out by itself, within a minute. Before the new version is switched on, the install waits until the runner on this machine says that no session here is in a turn: a session that waits for you to answer holds nothing up, also when you answer it meanwhile: it gets your answer after the switch. It waits 30 minutes at most. Give another time with `make install ARGS="--wait 10"` (minutes), or switch at once with `make install ARGS="--go-on"`. When the time is up and work is still going, the install says what is still at work and does not switch, so the sessions go on; `--go-on` switches anyway, and breaks them off. A machine with no runner set up has nothing to wait for.

Each version gets a folder of its own under `~/.local/state/kairos/install/versions`, made at the place where it stays and never written to again. The new folder is checked first: the program starts and says its commit, and the hub can be imported. Only then is `~/.local/bin/kairos`, the program that the hub and the runner start, moved to it, with one rename. Then the hub and the runner are restarted. If the restart fails, the install is still in place, the command says so, and it exits with an error: start the hub and the runner by hand.

The version it replaces is kept: it is the version before. To put that one back, run this in the same folder, and the hub and the runner are restarted:

```sh
make back
```

`make back` moves the link to the version before the one in use, and changes nothing else; the folders stay. It first checks that this version is whole and starts: `kairos --help` must exit 0. That is asked of every version, the first one from plain `uv tool install` included, because a version from before `--version` existed has none. `--help` only prints the usage, so the check starts no hub and writes nothing. If the version is not whole, or does not start, `make back` says so and changes nothing. The newest three versions are kept, and the one in use and the one before it are never let go.

A folder that is removed as an old version is marked unfinished before its first file goes, and the mark goes only when it is gone. So a folder that is part gone is always marked, and never a version that `make back` goes to.

Only one of `make install` and `make back` runs at a time; a second one is refused until the first has finished. A run that is cut off, by a power cut or a kill, leaves the link where it was, so the version in use keeps running. The next command removes a marked folder and says so.

The tests of these commands run in `make check`. The ones that use the real uv read the locked packages and the build backend from this machine's uv cache, offline, and write nothing in the live install. Where that cache cannot serve them, they are skipped, and `make check` says why.

Neither command changes the data. Before each install a copy of it goes to `~/.local/state/kairos/install/before`, with the newest fourteen kept. A version may not read what a newer one wrote, so going back can leave the data as the newer version left it, and `make back` says so. Restoring the copy from before the install loses everything that came after it, and that choice is yours.

A Kairos that plain `uv tool install` made has no folder of its own. The first install leaves that one where it is, and `make back` starts it again. On the hub, `uv tool list` shows uv's own folder, which after the first install is not the one in use.

Do not run `uv tool upgrade kairos` or `uv tool install` for Kairos on the hub. uv writes `~/.local/bin/kairos` itself, and it would move the link to its own folder without the checks above. Use `make install`.

Then, on every other machine, `uv tool upgrade kairos`, and start its runner again: `systemctl --user restart kairos-runner`, or on a Mac stop it with Ctrl-C and run `kairos runner`. A machine gets no work until it speaks the same protocol as the hub: the number `PROTOCOL` in `src/kairos/__init__.py`. A machine of another commit with the same number works. The first page shows which version each runner has, and shows a machine that is refused with the sentence that says which side is behind: the machine, with the command to run there, or the factory. The hub never updates a machine: you do. A runner that says no protocol number, from before the number was in it, works only with a hub of the same version, and a runner that says only the count of its version is the same as a hub with that count.


At the step to the version that holds a root for its runner, see that the runner from before has ended (`systemctl --user status kairos-runner` shows it stopped, or on a Mac the terminal is back at its prompt) before you start a new one by hand: a runner from before keeps no hold on its root, so a new one cannot wait for it. A runner that finds its root held by another one says so and stops; under the service it tries again on its own, so it starts once the other one has ended.

The plugin in Claude Code is apart from that, and does not renew itself. On each machine where you connected Claude Code, this line brings the newest one. It needs no key, and Kairos need not be installed there:

```sh
claude plugin marketplace update kairos && claude plugin update kairos@kairos
```

Then open the Claude sessions there again, or type `/reload-plugins` in them. The first half fetches the marketplace from the main branch; the second half alone finds nothing new. The plugin is not what main holds: `.claude-plugin/marketplace.json` names the commit it is taken from (the `sha`), so what lands on main does not become hooks in a session by itself. A change to the plugin reaches the machines when that commit is moved to a reviewed one that has it. The plugin has no version number of its own: its version is that commit.

Sessions at work stop with the runner and go on where they were when it is back.

The page in your browser is the new one when you next load it, also behind a door that keeps files. A page that was left open says that there is a newer version, with a button that loads it.

## Landing a branch

A branch that a reviewer has read goes onto the main branch with one command, run in any checkout of Kairos:

```sh
make land BRANCHES="story/KAI-323"
```

Several names separated by spaces or commas land one after another. With no `BRANCHES`, the names come from `KAIROS_BRANCHES`. Each branch goes through the same steps, in a folder of its own that git makes at the newest `origin/main` and removes after:

- it is merged onto that main, with a merge commit, and `make check` runs on the result;
- when main moved meanwhile, the merge and the check are made again, three tries at most;
- the commit that was checked is pushed to main as it is, and only as a fast-forward, so nothing already on main is overwritten.

A branch that main holds already is skipped, and named, so starting the same command twice does no harm. A clash, a failed check, or a push that origin refuses lands nothing, and one sentence says why; the run then ends with a failure, and the branches named after it are not tried. When the cause lies outside the branch (origin cannot be reached, or main moved at every try), a file named by `KAIROS_RESULT` is written with `retry`, so whoever started it can start it again.

The folder you run it in keeps its branch, its files and its commit, and no other folder changes. It never installs Kairos: `make install` stays a step of its own, for the owner. The project's landing setting `land` can say `make land`. The code is `scripts/land.py`, and the tests are in `tests/test_land.py`.

## The hub in Docker: dev first, then live

The hub can run as a Docker image, built from the Dockerfile in this repository. The runner does not: it stays a service on its machine, with the Claude sign-in and the project folders. Two commands put the hub on Docker, both run in any checkout of Kairos, on a machine with Docker. Neither runs `make check`: a commit is checked before it is reviewed and lands.

The image is built from one commit, in a clean clone of it that is removed after, with the versions `uv.lock` names. It is called `kairos-hub:` and seven digits of its commit, and it says that commit at `/api/health`.

**`make deploy-dev`** puts the newest commit of origin/main on the dev hub:

- It builds the image, and replaces the dev hub with it. The dev hub listens on `127.0.0.1:7460` and keeps its data in `~/.kairos-dev`: its own keys, never the live data, and no live runner joins it.
- It succeeds only when the new dev hub starts, answers, and says that commit. Otherwise the dev hub from before is put back, and the command fails with the reason.
- Run again for a commit that the dev hub already runs and answers for, it changes nothing and succeeds.
- Two at once: the second waits for the first. When it cannot wait, or Docker does not answer, or the network fails, it writes `retry` to the file that `KAIROS_RESULT` names, and the ticket is not sent back for it.
- Old images are removed by name. The newest ten stay, and a container's image never goes.

The names and places are set by `KAIROS_DEV_NAME`, `KAIROS_DEV_PORT` and `KAIROS_DEV_DATA`. The tests use other ones, so that nothing live is touched.

**`make deploy-prod`** is for the owner, by hand. No phase and no session runs it. From a clean checkout at origin/main:

```sh
make deploy-prod ARGS="--wait 10"
```

It puts the image that the dev hub runs on the live hub, without a build of the hub or a test of it:

1. It refuses unless the dev hub runs and answers for origin/main, and this folder is at origin/main and clean. It also refuses when a container called `kairos-live-before` is left from an earlier deploy: remove it with `docker rm`, then run again. Every refusal comes before the runner or the hub is changed.
2. It installs the runner of this machine on that commit, with `scripts/install.py install`: the same hold, the same `--wait` and `--go-on`, and the data copied first. That step builds the runner's program and runs `make check`, as `make install` does.
3. It moves the live hub to the image, on the same data folder, address and settings (`~/.config/kairos/hub.env`), and on port 7450. The live hub is then a container called `kairos-live`. The old container is kept, stopped, until the new one answers.
4. It checks that the new live hub answers and says the commit. If not, it puts the version before back: the old container, or the systemd service, and the runner with `install.py back`. The data is not changed back, and the command says so.

**The first move** takes the live hub from the systemd service `kairos-hub` to the container. The steps:

```sh
make deploy-dev                       # the dev hub runs origin/main and answers
make deploy-prod ARGS="--wait 10"     # the live hub moves, as above
```

**Not proven yet:** the move from the service has not been run on a machine. The builder had no systemd user session to run it under, and used throwaway names with no service, so the step that stops and disables `kairos-hub`, and its way back, are only read, not run. The first real move is the one to watch.

The service is stopped and disabled by the move, and its unit file stays. Its way back, if the new hub does not answer, is what `deploy-prod` does by itself: the service starts again, and the runner goes back with `make back`. Later, by hand, to put the service back after a move that went through:

```sh
docker rm -f kairos-live
systemctl --user enable --now kairos-hub
make back                             # in a checkout of Kairos: the runner goes back one version
```

The data is not changed back in any of these. A version may not read what a newer one wrote (see *A newer version*), so going back can leave the data as the newer version left it. A copy from before each install is kept as before, in `~/.local/state/kairos/install/before`.

To go back one version by hand after a deploy that went through, stop the live container and start the image before it with the same settings: `docker run -d --name kairos-live --restart unless-stopped --user "$(id -u):$(id -g)" -p 127.0.0.1:7450:7450 -v ~/.kairos:/data -e KAIROS_DATA=/data --env-file ~/.config/kairos/hub.env kairos-hub:<seven digits of that commit>`, then `make back` for the runner. The images of the last ten commits are kept for this.

The live names are set by `KAIROS_LIVE_NAME`, `KAIROS_LIVE_PORT`, `KAIROS_LIVE_DATA` and `KAIROS_LIVE_ENV`.
