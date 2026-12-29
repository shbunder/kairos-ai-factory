# Install it for good

## On Linux: the hub and the runner as services, each under a user of its own

This is the install to use. The hub and the runner each run under a Linux user that is neither you nor each other, so a session can read neither your folder nor the hub's. The steps marked **owner, with sudo** need an administrator's account on the machine: yours, if you are its only user. Steps in a `sudo -iu` shell are typed as the user that shell is for. Nothing here puts a key on a command line.

| Who | Linux user | Keeps |
|---|---|---|
| You | your own account, `owner` in the examples | your files, your Claude sign-in, your SSH keys. Nothing of Kairos is kept there |
| The hub | `kairos-hub`, home `/var/lib/kairos-hub` | the hub's data in `/var/lib/kairos-hub/.kairos`: the database, the keys, the backups |
| The runner and its sessions | `kairos-run`, home `/var/lib/kairos-run` | the runner's settings with this machine's key, its clones in `/var/lib/kairos-run/kairos`, its own Claude sign-in, its own git key |

The examples use `owner` for your account and `me` for your name on GitHub. Put your own in their place.

### 1. Check the machine (owner, with sudo)

```sh
uname -s              # Linux
systemctl --version   # systemd runs the services
git --version
command -v uv         # uv installs Kairos; if nothing shows, install uv for your own account first
```

Your folder must not be readable by other users. Check it, and close it if it is not:

```sh
ls -ld ~              # the line must start with drwx------
chmod 700 ~           # only if it does not
```

### 2. Make the two users (owner, with sudo)

```sh
sudo useradd --system --create-home --home-dir /var/lib/kairos-hub --shell /usr/sbin/nologin kairos-hub
sudo useradd --system --create-home --home-dir /var/lib/kairos-run --shell /bin/bash kairos-run
sudo chmod 700 /var/lib/kairos-hub /var/lib/kairos-run
sudo mkdir -p /etc/kairos
id kairos-run         # no docker and no sudo in the list of groups
```

Neither user is given a password, and neither is put in the group `docker`, `sudo` or `adm`.

### 3. Install Kairos once, for both (owner, with sudo)

The program goes to `/opt/kairos` and `/usr/local/bin`, where both users can run it, and not into your folder:

```sh
sudo env UV_TOOL_DIR=/opt/kairos/tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR=/opt/kairos/python \
  "$(command -v uv)" tool install git+https://github.com/shbunder/kairos-ai-factory
/usr/local/bin/kairos --version
sudo -iu kairos-run kairos --version
```

Both lines must print the same version. If you have an install under your own user already, start at *Moving an install of today over* below: it says when to do which of these steps.

### 4. Get the service files (owner)

```sh
git clone https://github.com/shbunder/kairos-ai-factory ~/kairos-ai-factory   # there already? git -C ~/kairos-ai-factory pull
sudo cp ~/kairos-ai-factory/deploy/kairos-hub.service ~/kairos-ai-factory/deploy/kairos-runner.service \
  ~/kairos-ai-factory/deploy/kairos-backup.service ~/kairos-ai-factory/deploy/kairos-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

### 5. Start the hub (owner, with sudo)

```sh
sudo systemctl enable --now kairos-hub kairos-backup.timer
journalctl -u kairos-hub -n 20 --no-pager
```

The first start makes your key to sign in and says where it is. It is in `/var/lib/kairos-hub/.kairos/owner.key`, readable by the hub's user only.

To change the hub's settings, for instance the address it is reached at through a tunnel (see *From outside, through Cloudflare* below), write them in `/etc/kairos/hub.env` and run `sudo systemctl restart kairos-hub`. Keep the file closed to other users: `sudo chmod 600 /etc/kairos/hub.env`. The hub does not need to read it: systemd does, and hands over what is in it.

### 6. Sign in, then take the key off the server (owner, with sudo)

Read the key once, and keep it in your password manager:

```sh
sudo cat /var/lib/kairos-hub/.kairos/owner.key
```

Open http://127.0.0.1:7450 in a browser on this machine, or on your own computer through a tunnel, `ssh -L 7450:127.0.0.1:7450 owner@the-machine`, and sign in with the key. Then take the file off the server:

```sh
sudo rm /var/lib/kairos-hub/.kairos/owner.key
```

The hub keeps the key in its database and does not make the file again. Only the file goes: the key still works. To get in again when the key is lost, make a new one on the hub's machine, as the hub's user, and sign in with the key it prints:

```sh
sudo -H -u kairos-hub sh -c 'cd && /usr/local/bin/kairos key owner recovery'
```

The `cd` is needed: Kairos looks at the folder it is started in, and the hub's user cannot enter yours.

The old key keeps working until you end it. Signed in with the new key, open *Settings*, *Claude Code*. Under *Keys*, the key with *This browser* behind it is the one you are signed in with now. Open the old one, press *End this key* and confirm: it no longer signs in, and every browser that was signed in with it is out. Your only key to sign in cannot be ended, so make the new one first.

### 7. Connect this machine (owner, in the browser)

In **Settings**, *Connect a computer*, tick *Kairos may start work here*, and copy the key that the page shows. It is shown once.

### 8. Make the runner's own settings (owner, in a shell of the runner's user)

```sh
sudo -iu kairos-run
kairos join http://127.0.0.1:7450 --repo 'github.com/me/*'
exit
```

`kairos join` asks for the machine's key. What you paste does not show. It writes `/var/lib/kairos-run/.config/kairos/runner.toml`, which only the runner's user can read. The line `repos` lists what may be worked on here; see the table below.

### 9. Give the runner's user its own Claude sign-in (owner, in a shell of the runner's user)

Install Claude Code for that user. It comes in `/var/lib/kairos-run/.local/bin`:

```sh
sudo -iu kairos-run
curl -fsSL https://claude.ai/install.sh | bash
exit
```

Then sign in, in a new shell, which finds `claude`:

```sh
sudo -iu kairos-run
claude auth login
exit
```

Your own sign-in stays in your own folder. The sessions of this machine use this one.

### 10. Give the runner's user its own way into the repositories (owner, in a shell of the runner's user)

A key with no passphrase, since the runner cannot type one:

```sh
sudo -iu kairos-run
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ''
cat ~/.ssh/id_ed25519.pub
git config --global user.name 'Kairos'
git config --global user.email 'factory@example.com'
exit
```

The last two lines are the name and the address that stand on the commits of the sessions: put in what you want there. Without them git refuses to commit.

Add that public key on GitHub, under *Settings*, *SSH and GPG keys* of an account that is only for the factory, or as a deploy key of each repository. Then, as the runner's user, check it once: `sudo -iu kairos-run ssh -T git@github.com`. The project's address must then be the `git@` form, such as `git@github.com:me/thing.git`.

### 11. Start the runner (owner, with sudo)

The sessions find only the programs that are in `/var/lib/kairos-run/.local/bin`, `/usr/local/bin`, `/usr/bin` and `/bin`. What your projects need and is in your own folder, such as `uv` or `node`, install again for the whole machine or for `kairos-run`. Docker does not work in these sessions: who may use it can read every file on the machine.

```sh
sudo systemctl enable --now kairos-runner
```

### 12. See that it works (owner)

```sh
sudo systemctl status kairos-hub kairos-runner --no-pager
```

Both must say `active (running)`. In the browser at http://127.0.0.1:7450, the machine's card says: *The sessions on this machine run as a Linux user of its own, not as the owner.*

Then check what a session can reach. A session runs as `kairos-run`, so run the same things as that user. Each of the first three must say `Permission denied`, or for the key `No such file or directory` once step 6 has taken it off. The last must list no `docker` and no `sudo` group:

```sh
sudo -H -u kairos-run ls /home/owner
sudo -H -u kairos-run ls /var/lib/kairos-hub
sudo -H -u kairos-run cat /var/lib/kairos-hub/.kairos/owner.key
sudo -H -u kairos-run id
```

Replace `/home/owner` with your own folder. If the first line shows files, your folder is open to other users: go back to step 1.

Then open a project on the page, and start a ticket on it, to see that work goes through the runner.

### What is still open

- **The sessions share one user.** Every session of this machine runs as `kairos-run`, so one session can read the runner's settings with this machine's key (that key takes work and reports on it, and reads no tickets), the keys of the other sessions that are on the machine, and the runner's Claude sign-in and git key. Nothing in this guide stops that. It takes a user for each session, which Kairos does not make yet.
- A session can push with the runner's git key to every repository that key reaches. Give that key access to the repositories of the factory only.
- Updating this install is repeating step 3 with `--reinstall --refresh`, then `sudo systemctl restart kairos-hub kairos-runner`. `make install` and `make back` do not do this yet: they work for an install of your own user only (see *A newer version*).

## The runner's settings

`~/.config/kairos/runner.toml` is the machine's own say, and only you change it:

| Line | Meaning |
|---|---|
| `repos` | Which repositories may be worked on here, in the short form the settings page shows: `github.com/me/thing` for one, `github.com/me/*` for all of one owner's. A whole address such as `https://github.com/me/thing.git` does not work here: no machine reads it that way |
| `agents` | Which coding agents may work for this machine: `["claude-code"]` unless you say otherwise. Add `"claude-cloud"` to offer Claude's cloud through this machine: Kairos picks the machine for a session that runs in Claude's cloud, through a machine with `claude-cloud` (see *Where work runs* in how-it-works.md). Nothing is switched on by default |
| `room` | How many sessions at once. One that waits for you does not count, up to this same number of them |
| `horae` | How many of those may be sessions on a schedule, the Horae. 1 when the line is not there |
| `root` | Where the clones and folders go, `~/kairos` unless you say otherwise. Only one runner works on a root at a time: a second one on it says so, waits a minute for the first to end, then stops, and leaves the first one's sessions alone. `kairos runner --wait` waits for as long as it takes, as the launch agent on a Mac does. Two roots on one machine are two runners |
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

The heading names one repository in the short form that `repos` takes, without a `*`. `from` is a folder on this machine that you make and fill yourself, and that the runner's user can read. `~` is the home of that user: after the guide above, `~/kairos-files/thing` is `/var/lib/kairos-run/kairos-files/thing`, and a folder in your own home does not work. `files` are paths from the top of the repository, and the same paths in that folder: here `~/kairos-files/thing/config/local.toml` is copied to `config/local.toml`. Put these lines below the ones without a heading, and start the runner again after a change.

- **Sessions can read what is copied**, and so can every program they start. List only what they may see, such as a key for testing, never one for the live system.
- The files are copied once, when the folder for a ticket is made. A folder that is there already gets nothing new. The copy a session on a schedule works in, the folder for reading, and a session in Claude's cloud do not get them.
- A file that is already in the folder is kept as it is.
- Git ignores a copied file in that folder, so it does not end up in a commit by accident. If the project's own `.gitignore` says that git must see the file, it is not copied.
- A listed file that is not there, or cannot be copied, does not stop the session: its log names the file. What is in a file is never sent to the hub or written in a log.
- A path that leads outside the repository or outside `from` is refused, also through a link. One in `.git` or `.claude` is refused too. A wrong path in `runner.toml` stops the runner with a sentence that says so; a link that leads outside stops the start of the session.

Only this file on the machine sets the list: the hub and a project cannot.

A session can do on a machine what its user can. The guide above gives the runner a user of its own, which can read neither your files nor the hub's.

On a Mac the runner is started by a launch agent: see *On a Mac: the runner from a launch agent* below. To run it by hand instead, let its output go to a file, so that what it says is still there when the window is closed:

```sh
kairos runner --log ~/Library/Logs/kairos-runner.log
```

The window then shows nothing; `tail -f ~/Library/Logs/kairos-runner.log` in another one shows what the runner says, and Ctrl-C in the first one stops it. At 5 MB the file is moved aside to `kairos-runner.log.1`, in place of the one before, and a new one is begun: the two together never hold much more than 10 MB.

A runner that does write to a window goes on when the window takes no more text. Lines that find no room are lost, and it says how many once the window takes text again.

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

## On a Mac: the runner from a launch agent

A launch agent is how a Mac starts a program for one user: launchd starts the runner when you log in, and again when it ends by a fault. A runner that you stop on purpose stays stopped. **It starts at log-in, not before**: a Mac that was restarted and waits at its log-in screen has no runner, so no work is done on it until somebody logs in. Under *Users & Groups* in the System Settings you can let the Mac log in by itself after a restart (not while FileVault is on), if that suits you; that choice is yours.

### Set it up

In a terminal of the user that runs the runner, after `kairos join`, and where `claude`, `git` and `uv` work (`command -v claude git uv` shows all three):

```sh
kairos launch-agent
```

It writes `~/Library/LaunchAgents/kairos.runner.plist` and starts the runner at once. From then on:

- **Its environment.** A launch agent does not read the shell's files, so it is given the `PATH` of the terminal you ran this in, and the names of that terminal that say where certificates and settings are, when they are set there: `SSL_CERT_FILE`, `SSL_CERT_DIR`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS`, `GIT_SSL_CAINFO`, `KAIROS_RUNNER`, `LANG`, `LC_ALL`, `LC_CTYPE` and the `XDG_` folders. Another name goes along with `--env NAME`, once per name. It refuses when `git`, `kairos` or a coding agent the runner may use is not on that `PATH`. Install a program somewhere else later, and run `kairos launch-agent` again.
- **Never a key.** The machine's key stays in `runner.toml`, where the runner reads it. A name that looks like a secret (with `KEY`, `TOKEN`, `SECRET`, `PASS`, `CREDENTIAL`, `AUTH` or `COOKIE` in it), a value that holds the machine's key, and an address with a name or password in it are refused. A key a project needs goes in `[environment]` of `runner.toml`.
- **The SSH agent.** `SSH_AUTH_SOCK` is not written down: launchd gives the runner the SSH agent of each log-in itself. A runner whose push needs it names it in `pass_env`, as above.
- **Its output** goes to `~/Library/Logs/kairos-runner.log`, never to a window. At 5 MB it is moved aside to `kairos-runner.log.1`, in place of the one before. `tail -f ~/Library/Logs/kairos-runner.log` shows what it says.
- **Never two runners.** A runner that you started by hand keeps its folder. The one of the launch agent then says once, in its log, that another runner holds this folder, and waits; it starts when the other one ends. It is not started again and again.
- **After a fault**, such as a crash, launchd starts it again, at most once every 30 seconds. A runner that cannot start at all, as when its key was refused, is started again at that pace too: its log says why.
- **Awake.** A Mac that is idle goes to sleep, and its runner with it. `kairos launch-agent --awake` keeps the Mac from sleeping for being idle for as long as the runner runs, also when no session is at work (`caffeinate -i`). It is off unless you ask for it. Closing the lid of a laptop still puts it to sleep.

To change any of this, run `kairos launch-agent` again with what you want: it replaces the agent, and starts the runner again.

### Stop it, and start it again

```sh
launchctl kill TERM gui/$(id -u)/kairos.runner    # stops the runner; it stays stopped until you start it, or log in again
launchctl kickstart gui/$(id -u)/kairos.runner    # starts it again
```

The runner closes its sessions first, which can take some seconds; launchd gives it 40. Sessions at work go on where they were when it is back.

### Upgrade it

```sh
uv tool upgrade kairos
launchctl kickstart -k gui/$(id -u)/kairos.runner    # ends the runner of before and starts the new one
```

### Take it away

```sh
kairos launch-agent --remove
```

It stops the runner, waits for it to end and removes `~/Library/LaunchAgents/kairos.runner.plist`. The log stays; delete `~/Library/Logs/kairos-runner.log*` yourself if you want it gone.

`--label NAME` sets up, or takes away, a second launch agent beside it, with a log of its own name: for a try with another `runner.toml` (set `KAIROS_RUNNER` in the terminal before you run it), without touching the runner you have.

## Moving an install of today over, and the way back

*Today's install* runs the hub and the runner as services of your own user (`systemctl --user`), with the hub's data in `~/.kairos`. The move copies, and takes away one file only: `owner.key`. The rest of the old install stays where it is until you remove it yourself, and that is what makes the way back possible.

What today's install keeps, and where it goes:

| Today | After the move | How |
|---|---|---|
| `~/.kairos`, the hub's data | `/var/lib/kairos-hub/.kairos` | copied in step 5 |
| `~/.config/kairos/hub.env`, the hub's settings | `/etc/kairos/hub.env` | copied in step 6 |
| Your own changes to the services, if you made any | `/etc/systemd/system` | by hand, in step 6 |
| `~/.config/kairos/runner.toml`, the runner's settings | `/var/lib/kairos-run/.config/kairos/runner.toml` | a new key, and the other lines by hand, in step 8 |
| The folders that `[copy."..."]` in `runner.toml` names with `from`, such as `~/kairos-files` | `/var/lib/kairos-run/kairos-files` | copied in step 8, if you have them |
| `~/kairos`, the clones and the folders of sessions | `/var/lib/kairos-run/kairos` | not copied: the runner makes its clones again |
| Your Claude sign-in, SSH key and `~/.gitconfig` | the runner's user has its own | steps 9 and 10 of the guide above |
| `~/.claude`: your own instructions and settings for Claude Code | `/var/lib/kairos-run/.claude` | not copied. Write there again what the sessions need, and never copy the sign-in |
| `~/kairos-backups` | `/var/lib/kairos-hub/backups` | not copied: the old copies stay where they are |

### Move (owner, with sudo, and in a shell of each user)

1. **Bring today's install to the newest version**, with `make install` (see *A newer version*). Then the old and the new install are the same version, and the way back can read what the new one wrote.
2. **Do steps 1 to 4 of the guide above.** They make the two users, install the program for them and put the service files in place. They start nothing, and today's install goes on meanwhile.
3. **Let the work finish.** No session should be at work on this machine when you stop the runner: the new runner does not go on with a session of the old one. Work that matters must be pushed to its branch first.
4. **Stop the old services, and keep them off**, as your own user:

   ```sh
   systemctl --user disable --now kairos-runner
   systemctl --user disable --now kairos-hub kairos-backup.timer
   ```

   If your hub runs in Docker (see *The hub in Docker* below), stop that too: `docker stop kairos-live`.
5. **Keep your key, then copy the hub's data to the hub's user.** First see that your key to sign in is in your password manager. If the file is still there, this shows it:

   ```sh
   cat ~/.kairos/owner.key
   ```

   *No such file* is fine when you have the key. If you have it nowhere, go on: step 6 of the guide above says how to make a new one. The hub is stopped, so the copy is whole:

   ```sh
   rm -f ~/.kairos/owner.key
   sudo cp -a ~/.kairos /var/lib/kairos-hub/.kairos
   sudo chown -R kairos-hub:kairos-hub /var/lib/kairos-hub/.kairos
   sudo chmod 700 /var/lib/kairos-hub/.kairos
   ```

6. **Copy the hub's settings**, before the new hub starts. Without them it does not know its address outside or Cloudflare Access, and does not say so:

   ```sh
   sudo install -m 600 -o root -g root ~/.config/kairos/hub.env /etc/kairos/hub.env
   sudo grep KAIROS_DATA /etc/kairos/hub.env
   ```

   - If the first line says that there is no such file, today's hub has no settings of its own. Then there is nothing to copy, and the new hub needs no file either: go on.
   - If the second line shows a `KAIROS_DATA`, your data is in that folder, not in `~/.kairos`. Remove `/var/lib/kairos-hub/.kairos`, do step 5 again with that folder in place of `~/.kairos`, and take the line out with `sudo nano /etc/kairos/hub.env`: the hub's user cannot enter your folder.

   If you ever changed the services themselves, `systemctl --user cat kairos-hub kairos-runner kairos-backup.service kairos-backup.timer` shows them with your changes. Make the same change with `sudo systemctl edit` and the name of the service. Leave out paths into your own folder.
7. **Start the new hub**, and look at what it says:

   ```sh
   sudo systemctl enable --now kairos-hub kairos-backup.timer
   journalctl -u kairos-hub -n 20 --no-pager
   ```

   It makes no new key: sign in with the one you have. Your projects and tickets must be there. If the hub is reached from outside, open that address too.
8. **Connect this machine again.** Do step 7 of the guide above, and give the machine the same name as before (it stands under **Settings**, *Claude Code*), so that it stays the same machine on the page. Then do step 8, and bring over the other lines of your own settings. This shows them without the key:

   ```sh
   grep -v '^key' ~/.config/kairos/runner.toml
   sudo -iu kairos-run nano .config/kairos/runner.toml
   ```

   Bring over `repos`, `room`, `horae`, `agents`, `name`, `kind`, `pass_env`, `[rewrite]`, `[environment]`, `[headers]` and each `[copy."..."]`, as far as they are there. Leave `key` and `address` as `kairos join` wrote them. Leave out `root`: that folder is yours, and the runner's user cannot enter it.

   If you have a `[copy."..."]`, the folder it names with `from` must come over too. It is in your own folder, which the runner's user cannot enter, and a file the runner cannot find is named only in the log of a session. For the folder `~/kairos-files`:

   ```sh
   sudo cp -a ~/kairos-files /var/lib/kairos-run/kairos-files
   sudo chown -R kairos-run:kairos-run /var/lib/kairos-run/kairos-files
   sudo chmod -R go-rwx /var/lib/kairos-run/kairos-files
   sudo -H -u kairos-run ls -RA /var/lib/kairos-run/kairos-files
   ```

   The last line must show your files. A `from` that starts with `~/kairos-files` stays as it is, since `~` is now the home of the runner's user. Write one that starts with `/home/owner` anew, with `/var/lib/kairos-run` in its place. If your files are in another folder, use its name in these lines. Every session on this machine can read this folder, whichever project it works on.

   Then do steps 9 to 12.
9. **When the new install has worked for a while**, end the old machine's key under **Settings**, *Claude Code*: of the two with this machine's name, the one made first. If you will not go back, remove `~/.config/kairos/runner.toml`, `~/.config/kairos/hub.env`, `~/.kairos` and, if you copied it, `~/kairos-files` yourself.

After the move, do not run `make install` (but for the way back, below), `make back` or `make deploy-prod`: they work on the install of your own user, and `make deploy-prod` would start a second hub on the old data.

### The way back (owner, with sudo)

This takes the install of today up again, with everything the new one wrote since. If you updated the new install after the move, first bring your own install to the newest version too, as your own user: an older version may not read what a newer one wrote. The old runner is off and cannot say what is at work, so the install is told not to wait for it, and the old services stay off:

```sh
make install ARGS="--go-on"
```

1. **Let the work finish**, as in step 3 of the move, and push it. Then **stop the new services**, the runner first:

   ```sh
   sudo systemctl disable --now kairos-runner
   sudo systemctl disable --now kairos-hub kairos-backup.timer
   ```

2. **Copy the newest data back.** The old data is set aside first, not written over: two databases must not mix.

   ```sh
   mv ~/.kairos ~/.kairos-before-the-move
   sudo cp -a /var/lib/kairos-hub/.kairos ~/.kairos
   sudo chown -R "$(id -un):$(id -gn)" ~/.kairos
   ```

   If your data was in another folder (`KAIROS_DATA`), use that folder in place of `~/.kairos`.
3. **Know which settings count again.** From now on the hub reads `~/.config/kairos/hub.env` again, and `/etc/kairos/hub.env` counts for nothing. The move did not change your own file. What you changed since in the one in `/etc` is not in it. See the difference, and write what you want to keep in your own file:

   ```sh
   sudo diff /etc/kairos/hub.env ~/.config/kairos/hub.env
   ```

   If neither file is there, there are no settings to bring back. If only the one in `/etc` is there, you made it after the move: copy it with `sudo install -m 600 -o "$(id -un)" -g "$(id -gn)" /etc/kairos/hub.env ~/.config/kairos/hub.env`.

   In the same way the runner reads `~/.config/kairos/runner.toml` again, with the old machine's key. If you ended that key, make a new one under **Settings**, *Connect a computer*, once the hub is back, and put it in the line `key` of that file. The folders that `[copy."..."]` names are your own again too: a file you changed since in `/var/lib/kairos-run/kairos-files` is not changed there, so change it there as well.
4. **Start the old services again**, the hub first, as your own user:

   ```sh
   systemctl --user enable --now kairos-hub kairos-backup.timer
   systemctl --user enable --now kairos-runner
   ```

   If your hub ran in Docker, start it with `docker start kairos-live` in place of `kairos-hub`: it has the settings it was made with, whatever is in the file now.
5. **See that it works:** the page at http://127.0.0.1:7450 shows the machine on again. A runner that does not come on says why in `journalctl --user -u kairos-runner`. Then end the key of the new runner under **Settings**, *Claude Code*: of the two with this machine's name, the one made last.

The two users with their folders, `/etc/kairos`, `/opt/kairos`, the service files in `/etc/systemd/system` and `~/.kairos-before-the-move` stay until you remove them yourself.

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

This needs a key for Claude Code. The machine's own key only takes work, and yours would let every session answer for you, so neither is taken. To stop it, end the key under *Settings*, *Claude Code*.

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
4. `/etc/kairos/hub.env` (owner, with sudo), then `sudo systemctl restart kairos-hub`:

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

`kairos backup FOLDER` copies everything the hub keeps into one file while it runs, and keeps the newest fourteen. The timer does it every night into `/var/lib/kairos-hub/backups`, which only the hub's user can enter, so copy them out with `sudo` to another disk too. To put a copy back, with its own name in place of `COPY` (owner, with sudo):

```sh
sudo ls /var/lib/kairos-hub/backups
sudo systemctl stop kairos-hub
sudo mv /var/lib/kairos-hub/.kairos /var/lib/kairos-hub/.kairos-before
sudo -H -u kairos-hub mkdir -m 700 /var/lib/kairos-hub/.kairos
sudo -H -u kairos-hub tar -xzf /var/lib/kairos-hub/backups/COPY -C /var/lib/kairos-hub/.kairos
sudo systemctl start kairos-hub
```

An install of your own user has its copies in `~/kairos-backups`: stop the hub, set `~/.kairos` aside, unpack a copy into a new `~/.kairos`, start the hub.

## A newer version

An update to this version starts from version 0.2.588, the one before it. A database that an older version opened is refused at the start, in one sentence that names 0.2.588: update to that version first, start its hub once, then start this one. Nothing is written to such a database. A database that 0.2.588 or this version opened is read as it is; what 0.2.588 left in it that this version does not use is taken out when it opens, with its rows kept.

This section is for an install of your own user, as in *Moving an install of today over*. The two-user install of the guide above is updated by its step 3, with `--reinstall --refresh`, and then `sudo systemctl restart kairos-hub kairos-runner`; `make install` does not do that yet.

On the machine of the hub, in a checkout of the main branch that is clean and exactly at `origin/main` (`git switch main && git pull --ff-only`):

```sh
make install
```

It refuses a folder that is not clean, or whose commit is not exactly `refs/remotes/origin/main` after a fetch, and says what to do about it. Files that are not shown by git's settings count too: an untracked file always refuses it. A detached checkout exactly at `origin/main` is accepted. Then it runs `make check`, and installs nothing if that fails: it changes nothing before the check has passed. On a machine where no Chromium starts, `make check` fails with the sentence that says so, and the install gives that as the reason; run `make browser` (below), or set `KAIROS_CHROME` or `LD_LIBRARY_PATH` for the browser, then run it again. It installs with the versions `uv.lock` names, not with newer ones. The check and the build run in a folder of their own, a checkout of that commit beside your folder, which is removed when the install ends, also when it fails. So a file in your folder that git does not track is never installed, and your folder may be used meanwhile: a pull, a switch of branch or an open editor changes nothing in what is checked and installed, which is the commit the install began with. The version is the count of commits and the commit itself, such as `0.2.308+g6bbb348` (the `g` keeps a commit of digits alone from losing its leading zeros, as uv would do), so a version from a branch cannot pass for main's: `kairos --version` says it. A copy installed from a git address says its commit too, and is not `.dirty`: the file uv leaves in its own checkout is not a change.

Once the folder is accepted, the install holds this machine: nothing new starts on it, and no words go to a running session, until the install is over. The ticket says why, on the page. The hold is kept while the install runs, and it ends when the install ends, also when that fails; an install that was killed leaves a hold that runs out by itself, within a minute. Before the new version is switched on, the install waits until the runner on this machine says that no session here is in a turn: a session that waits for you to answer holds nothing up, also when you answer it meanwhile: it gets your answer after the switch. It waits 30 minutes at most. Give another time with `make install ARGS="--wait 10"` (minutes), or switch at once with `make install ARGS="--go-on"`. When the time is up and work is still going, the install says what is still at work and does not switch, so the sessions go on; `--go-on` switches anyway, and breaks them off. A machine with no runner set up has nothing to wait for.

Each version gets a folder of its own under `~/.local/state/kairos/install/versions`, made at the place where it stays and never written to again. The new folder is checked first: the program starts and says its commit, and the hub can be imported. Only then is `~/.local/bin/kairos`, the program that the hub and the runner start, moved to it, with one rename. Then the hub and the runner are restarted. If the restart fails, the install is still in place, the command says so, and it exits with an error: start the hub and the runner by hand.

The version it replaces is kept: it is the version before. To put that one back, run this in the same folder, and the hub and the runner are restarted:

```sh
make back
```

`make back` moves the link to the version before the one in use, and changes nothing else; the folders stay. It first checks that this version is whole and starts: `kairos --help` must exit 0. That is asked of every version, the first one from plain `uv tool install` included, because a version from before `--version` existed has none. `--help` only prints the usage, so the check starts no hub and writes nothing. If the version is not whole, or does not start, `make back` says so and changes nothing. The newest three versions are kept, and the one in use and the one before it are never let go.

A folder that is removed as an old version is marked unfinished before its first file goes, and the mark goes only when it is gone. So a folder that is part gone is always marked, and never a version that `make back` goes to.

Only one of `make install` and `make back` runs at a time; a second one is refused until the first has finished. A run that is cut off, by a power cut or a kill, leaves the link where it was, so the version in use keeps running. The next command removes a marked folder and says so.

`make check` runs one at a time for each user of a machine: a second one says that it waits, and starts when the first is over, so two started together take twice as long as one. As a step of a phase it waits for at most 35 minutes, as the wait counts in the time limit of the step: then it writes `retry` to the file that `KAIROS_RESULT` names, and the ticket is not sent back for it. The tests run on two workers fewer than the machine has cores (on all of them with four or fewer); `KAIROS_TEST_WORKERS=6 make check` sets another number. It prints what failed and how long it took, and names the file with all it said, in `~/.cache/kairos/check/said`, where the last twenty stay.

The tests of the page need a Chromium, and `make check` fails without one. Put it there once, for each user that runs the checks on a machine:

```sh
make browser
```

It needs `uv` and no sudo, and downloads a Chromium of a fixed version into `~/.cache/kairos/browser`. That folder is Kairos's own: an install of Playwright by another project removes browsers from `~/.cache/ms-playwright`, never from here. When the browser is there and starts, the command does nothing. When the machine lacks a library for it, the command says which. The tests take the program that `KAIROS_CHROME` names first, then this one, then a `chromium` or `google-chrome` on the path, then one that Playwright put in `~/.cache/ms-playwright`.

The tests of these commands run in `make check`. The ones that use the real uv read the locked packages and the build backend from this machine's uv cache, offline, and write nothing in the live install. Where that cache cannot serve them, they are skipped, and `make check` says why.

Neither command changes the data. Before each install a copy of it goes to `~/.local/state/kairos/install/before`, with the newest fourteen kept. A version may not read what a newer one wrote, so going back can leave the data as the newer version left it, and `make back` says so. Restoring the copy from before the install loses everything that came after it, and that choice is yours.

A Kairos that plain `uv tool install` made has no folder of its own. The first install leaves that one where it is, and `make back` starts it again. On the hub, `uv tool list` shows uv's own folder, which after the first install is not the one in use.

Do not run `uv tool upgrade kairos` or `uv tool install` for Kairos on the hub. uv writes `~/.local/bin/kairos` itself, and it would move the link to its own folder without the checks above. Use `make install`.

Then, on every other machine, `uv tool upgrade kairos`, and start its runner again: `systemctl --user restart kairos-runner`, or on a Mac `launchctl kickstart -k gui/$(id -u)/kairos.runner` (see *On a Mac* above). A machine gets no work until it speaks the same protocol as the hub: the number `PROTOCOL` in `src/kairos/__init__.py`. A machine of another commit with the same number works. The first page shows which version each runner has, and shows a machine that is refused with the sentence that says which side is behind: the machine, with the command to run there, or the factory. The hub never updates a machine: you do. A runner that says no protocol number, from before the number was in it, works only with a hub of the same version, and a runner that says only the count of its version is the same as a hub with that count.


At the step to the version that holds a root for its runner, see that the runner from before has ended (`systemctl --user status kairos-runner` shows it stopped, or on a Mac `launchctl print gui/$(id -u)/kairos.runner` says `not running`) before you start a new one by hand: a runner from before keeps no hold on its root, so a new one cannot wait for it. A runner that finds its root held by another one says so and stops; under the service it tries again on its own, so it starts once the other one has ended.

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

Several names separated by spaces or commas land together, with one check: all of them, or none. With no `BRANCHES`, the names come from `KAIROS_BRANCHES`. It works in a folder of its own that git makes at the newest `origin/main` and removes after:

- each branch is merged onto that main, one after the other, with a merge commit each, and `make check` runs once on the result;
- when main moved meanwhile, the merges and the check are made again, three tries at most;
- the commit that was checked is pushed to main as it is, and only as a fast-forward, so nothing already on main is overwritten.

A branch that main holds already is skipped, and named, so starting the same command twice does no harm. A clash, a failed check, or a push that origin refuses lands nothing, and one sentence says why; the run then ends with a failure. It does not look for the branch to blame among several: Kairos runs each alone after a group that failed (*Together* in [how it works](how-it-works.md)), and by hand you land each on its own. When the cause lies outside the branches (origin cannot be reached, or main moved at every try), a file named by `KAIROS_RESULT` is written with `retry`, so whoever started it can start it again.

The folder you run it in keeps its branch, its files and its commit, and no other folder changes. It never installs Kairos: `make install` stays a step of its own, for the owner. The project's landing setting `land` can say `make land`. The code is `scripts/land.py`, and the tests are in `tests/test_land.py`.

## The hub in Docker: dev first, then live

This section is for an install of your own user. Do not use `make deploy-prod` with the two users of the guide above: it takes the data and the settings from your own folder.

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
