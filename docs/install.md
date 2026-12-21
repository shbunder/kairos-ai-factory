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
| `repos` | Which repositories may be worked on here |
| `agents` | Which coding agents may work for this machine: `["claude-code"]` unless you say otherwise. Add `"claude-cloud"` to let it start sessions in Claude's cloud |
| `room` | How many sessions at once. One that waits for you does not count, up to this same number of them |
| `horae` | How many of those may be sessions on a schedule, the Horae. 1 when the line is not there |
| `root` | Where the clones and folders go, `~/kairos` unless you say otherwise. Only one runner works on a root at a time: a second one on it says so, waits a minute for the first to end, then stops, and leaves the first one's sessions alone. Two roots on one machine are two runners |
| `name`, `kind` | Another name for the machine; `server`, `laptop` or `computer` |
| `[headers]` | Sent with every call, for a door in front of the hub |
| `[environment]` | Given to the coding agent, like `ANTHROPIC_API_KEY` to use an API key instead of a Claude plan |
| `pass_env` | Names of variables of this machine's own environment that sessions are given too. Nothing by default. A Mac whose push over SSH needs the agent (a key with a passphrase) may name `SSH_AUTH_SOCK` here, and then every session on it gets your SSH agent. See *What a session gets* in `how-it-works.md` |

A session is given the list in *What a session gets* in `how-it-works.md`, and no more. Variables people most often miss, and that a session does not get unless the machine names them in `pass_env`:

- `SSH_AUTH_SOCK`: the address of the SSH agent, for a push over SSH with a key that has a passphrase, as on a Mac.
- `GH_TOKEN` and `GITHUB_TOKEN`: `gh`, and git over `https` with a token.
- `GIT_SSH_COMMAND`: an `ssh` other than the default one.
- `DOCKER_HOST`: a Docker that is not the default socket.
- `DISPLAY` and `WAYLAND_DISPLAY`: a browser that a project's tests open on the screen.
- `LD_LIBRARY_PATH`: libraries a project's tests load from a folder of their own.

A variable a project needs that is not on this list is named here, by the owner, in `pass_env`, and then every session on the machine gets it.

A session can do on a machine what its user can. If that user also holds things a session should never reach, make a user of its own for the runner.

On a Mac, run `kairos runner` in a terminal, or from a launch agent.

Kairos keeps no password or token with a repository's address. Of an `https` address everything before the `@` is taken off; of an address for SSH only a password, so the name in `git@example.com:me/thing.git` stays. So each machine has its own sign-in to a repository, in its own git: an SSH key, or a credential helper for `https`. An address that is not written plainly, such as one with a `/` in its password, is refused. A clone that a machine made with it keeps working there as it did; a new clone needs the machine's own sign-in, and the project's settings say so when it is missing.

What an earlier version kept is cleaned once, when the new version opens the database for the first time: the addresses of each project, what its sessions were told, and what they said (the activity, their last words, their log and the prompts of their jobs). A sign-in in those texts is found by its form, what stands between `://` and the `@` before a host, and taken out wherever it stands, in any project. The file is then written anew. The hub answers only after that: measured with a database of 420 MB on a busy machine it took 17 seconds, and a second start, or one with nothing to clean, less than a tenth of a second. Whenever Kairos took a sign-in out of an address, then or when somebody saves one, it tells the owner with a question on the page: which project, and never the token.

Not cleaned is all other text: tickets (their titles and bodies), documents, questions, decisions, messages, the search index, the conversations with the orchestrator and other leads, and the setup command. In running text a sign-in is taken out only where it follows `://`. One with a `/` before its `@` but no `:` in front of that `/` stays, and so does an `@` after a `/`, which is a path. A check an older version kept under a key with a sign-in, where no address the project has now has that key, is dropped when the database opens. Older copies of the hub's data and the files on the machines keep what they had too. So always end such a token at the repository's server.

A machine that reaches GitHub with an SSH key, while the project gives an `https` address, says so in its `runner.toml`:

```toml
[rewrite]
"https://github.com/" = "git@github.com:"
```

A project whose `https` address asks for a sign-in gets the credential helper that the owner's `~/.gitconfig` names for that address (`git config --global credential.helper ...`, or `gh auth setup-git` for GitHub). The runner hands that helper to git and reads nothing else of the file. Without a helper that works there, the project is refused, and its address must be an ssh one (`git@`) with an ssh key. On a machine without a session user, a session can write `~/.gitconfig` too, as the owner's user. With one, it is the session user's file that it can write.

A machine that starts sessions in Claude's cloud needs `tmux` (`sudo apt install tmux`, `brew install tmux`). Nothing else does.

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

On the machine of the hub, in a checkout of the main branch that is clean and exactly at `origin/main` (`git switch main && git pull --ff-only`):

```sh
make install
```

It refuses a folder that is not clean, or whose commit is not exactly `refs/remotes/origin/main` after a fetch, and says what to do about it. Files that are not shown by git's settings count too: an untracked file always refuses it. A detached checkout exactly at `origin/main` is accepted. Then it runs `make check`, and installs nothing if that fails: it changes nothing before the check has passed. On a machine where no Chromium starts, `make check` fails with the sentence that says so, and the install shows that sentence as the reason; set `KAIROS_CHROME` or `LD_LIBRARY_PATH` for the browser, then run it again. It installs with the versions `uv.lock` names, not with newer ones, and refuses a build that holds a file git does not track. The version is the count of commits and the commit itself, such as `0.2.308+g6bbb348` (the `g` keeps a commit of digits alone from losing its leading zeros, as uv would do), so a version from a branch cannot pass for main's: `kairos --version` says it. A copy installed from a git address says its commit too, and is not `.dirty`: the file uv leaves in its own checkout is not a change.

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

Then, on every other machine, `uv tool upgrade kairos`, and start its runner again: `systemctl --user restart kairos-runner`, or on a Mac stop it with Ctrl-C and run `kairos runner`. A machine gets no work until it has the same version as the hub. The first page shows which version each runner has, and marks one that differs. The hub never updates a machine: you do. A runner that says only the count of its version, from before the commit was in it, is the same as a hub with that count.


At the step to the version that holds a root for its runner, see that the runner from before has ended (`systemctl --user status kairos-runner` shows it stopped, or on a Mac the terminal is back at its prompt) before you start a new one by hand: a runner from before keeps no hold on its root, so a new one cannot wait for it. A runner that finds its root held by another one says so and stops; under the service it tries again on its own, so it starts once the other one has ended.

The plugin in Claude Code is apart from that, and does not renew itself. On each machine where you connected Claude Code, this line brings the newest one. It needs no key, and Kairos need not be installed there:

```sh
claude plugin marketplace update kairos && claude plugin update kairos@kairos
```

Then open the Claude sessions there again, or type `/reload-plugins` in them. The first half fetches what is on the main branch; the second half alone finds nothing new. The plugin has no version number of its own: its version is the commit it came from, so nobody has to raise a number. After a change elsewhere in Kairos it is renewed too, and is then the same.

Sessions at work stop with the runner and go on where they were when it is back.

The page in your browser is the new one when you next load it, also behind a door that keeps files. A page that was left open says that there is a newer version, with a button that loads it.

## Sessions as a user of their own (Linux, for the owner)

Not ready yet, and built in three steps (design/session-git). In this version a runner whose `runner.toml` names a `session_user` says that this is not ready yet, and starts no session: so do not set `session_user` yet. Built and tested with a stand-in in your own user: the places (systemd units that run the slot as the session user), the slot, the group and umask of the work folders, the notes' modes, the looks at Claude through a place, and the session side's git (a clone made from the server, its worktrees, their answers and removal, by fixed verbs). A machine without a `session_user` keeps working as before, and keeps working after the three steps.

The steps below are what you do on the server, each with a check, before the second step lets sessions start in places. Each step says what to do and then how to check it. Do them in order, as the owner with `sudo`. Nothing here is run by Kairos.

1. **The two users and their shared group.** Make `kairos-session` with its own group, and `kairos-runner` for the runner. Check: `id kairos-session` and `id kairos-runner` both print, and `getent group kairos-session` lists the group.

2. **The runner is in the shared group.** It must be, to make the folders in that group. `sudo usermod -aG kairos-session kairos-runner`. Check: `id -nG kairos-runner` lists `kairos-session`.

3. **The runner, as `kairos-runner`.** Its `kairos` and its `runner.toml` and key are its own, in its home, as in *Install it for good*: `runner.toml` there names `session_user = "kairos-session"`, and a `root` that the session user can enter, for example `root = "/var/lib/kairos/work"`. Make that folder: `sudo install -d -o kairos-runner -g kairos-session -m 3770 /var/lib/kairos/work`. Check: `sudo -u kairos-session ls -ld /var/lib/kairos/work` shows `drwxrws--T` and the group `kairos-session`, and `sudo -u kairos-session sh -c 'mkdir /var/lib/kairos/work/probe && rmdir /var/lib/kairos/work/probe'` succeeds. The runner sets its own umask to 002 while it works in this folder, so the folders it makes here are group-writable; nothing for you to set.

4. **The Python that the runner runs with, readable by the session user.** A session runs the permission hook with the same Python as the runner, so the session user must be able to read and run it. A Python in the runner's home is not, unless that home is readable by others. Check: `sudo -u kairos-session /PATH/TO/PYTHON -I -c 'import kairos.runner.approve'` prints nothing and exits 0, where `/PATH/TO/PYTHON` is the one in the first line of the runner's `kairos` script.

5. **The folder of the places' lists.** The runner writes in it, and the session user only reads. `sudo install -d -o kairos-runner -g kairos-runner -m 0755 /var/lib/kairos/slots`. Check: `sudo -u kairos-session ls /var/lib/kairos/slots` lists nothing and fails with nothing, and `sudo -u kairos-session touch /var/lib/kairos/slots/x` is refused.

6. **The slot program.** It is the runner's Python running `kairos.runner.slot`, the same one, written as a file the units can run: `/usr/local/libexec/kairos/session-slot`, mode 0755, with two lines: `#!/bin/sh` and `exec /PATH/TO/PYTHON -I -m kairos.runner.slot "$@"`. Check: `sudo -u kairos-session /usr/local/libexec/kairos/session-slot; echo $?` prints the usage line and `2`.

7. **The socket folder.** systemd makes each place's socket in `/run/kairos`, which must exist after each boot: `sudo install -d -o kairos-runner -g kairos-runner -m 0755 /run/kairos`, and `d /run/kairos 0755 kairos-runner kairos-runner -` in `/etc/tmpfiles.d/kairos.conf`. Check: `ls -ld /run/kairos` shows the owner `kairos-runner`.

8. **The places, one for each place of the machine.** `runner.toml`'s `room` is 3 unless it says otherwise, so three places: `sudo cp deploy/session-user/kairos-session-*.service deploy/session-user/kairos-session-*.socket /etc/systemd/system/`, then `sudo systemctl daemon-reload`. For a room of more, make the rest the same way, with the number changed: `for n in 4 5; do sed "s/\b1\b/$n/g" deploy/session-user/kairos-session-1.service | sudo tee /etc/systemd/system/kairos-session-$n.service >/dev/null; sed "s/\b1\b/$n/g" deploy/session-user/kairos-session-1.socket | sudo tee /etc/systemd/system/kairos-session-$n.socket >/dev/null; done`, then `daemon-reload`. A place that is missing from the first number on is not used, and the runner says in one sentence how many it has. Check: `systemctl cat kairos-session-1.service | head -3` prints the unit, and `systemd-analyze verify /etc/systemd/system/kairos-session-*.service /etc/systemd/system/kairos-session-*.socket` prints nothing.

9. **The runner may start and stop the places, and nothing else.** The rule lets `kairos-runner` start and stop `kairos-session-N` units only: `sudo cp deploy/session-user/50-kairos-session.rules /etc/polkit-1/rules.d/`. Check: `sudo -u kairos-runner systemctl start kairos-session-1.socket && ls -l /run/kairos/session-1.sock` shows the socket, owned by `kairos-runner`; and `sudo -u kairos-runner systemctl restart kairos-hub` is refused.

10. **Claude Code for the session user.** Its own install and its own sign-in, not the owner's: install Claude Code as `kairos-session` (its installer, in its home), then `sudo -u kairos-session -H claude auth login` at the terminal, and put `claude` where the slot finds it: `sudo ln -s /home/kairos-session/.local/bin/claude /usr/local/bin/claude`. Check: `sudo -u kairos-session -H claude auth status --json` shows `"loggedIn": true`. Nobody reads the sign-in file; the check is the command.

11. **Git for the session user.** A session commits and pushes as `kairos-session`, with its own name and key, and not the owner's: `sudo -u kairos-session -H git config --global user.name` prints a name, and `sudo -u kairos-session -H ssh -T git@github.com` (or the address the project uses) says it is signed in as that user. Check both.

12. **The session user fetches the project with its own sign-in.** As `kairos-session`, the project's address is read from the server: `sudo -u kairos-session -H git ls-remote <the project's address>` lists the server's branches, with no prompt for a password. Check: that command lists `refs/heads/main`.

13. **The session user cannot read the runner's secrets.** Its home, its key and its `runner.toml` stay the runner's. Check, with the runner's paths as you set them up: `sudo -u kairos-session cat <the runner's runner.toml>` is refused with `Permission denied`; `sudo -u kairos-session ls <the runner's home>` is refused with `Permission denied`; and `sudo -u kairos-session cat <the runner's key file>` is refused with `Permission denied`. Nobody reads the key; the check is the refusal.

14. **Room for the session side.** A session side has one full clone of each project, plus the checkout of each branch. Check: `df -h <root>` shows the free space, and it is at least the size your report of the project's clone says. The least free space below which no session starts is your value, and it is not set yet.

15. **The runner says it is not ready, and starts nothing.** Start the runner as `kairos-runner` with `session_user` in `runner.toml`. Its first lines say, in one sentence, that the session user is not ready yet and that no session starts. Check: `journalctl --user -u kairos-runner -n 20` (or the place where its log is) shows that sentence; and asking for a session on the page is refused with that sentence, and `systemctl list-units 'kairos-session-*' --all` lists no unit that is active.

**To go back:** remove `session_user` from `runner.toml` and start the runner as the owner again (`session_user` is the only line that makes it so). Then `sudo systemctl disable --now 'kairos-session-*.socket' 'kairos-session-*.service'`, `sudo rm /etc/polkit-1/rules.d/50-kairos-session.rules /etc/systemd/system/kairos-session-*`, and `sudo systemctl daemon-reload`. Check: `systemctl list-units 'kairos-session-*' --all` lists nothing. The folders stay, and what the session user wrote in them stays where it is, in its group.

**Not yet decided, and not built:** a session of the session user does not resume the conversation of an earlier run unless the owner copies it into that user's home (the owner's choice). A session in Claude's cloud is refused on such a machine, in one sentence, until that is built (a ticket of its own). A project whose tests need Docker needs the session user to have its own rootless Docker, which is an admin step not described here.
