# Install it for good

## The hub and a runner, as services

On Linux with systemd, as your own user:

```sh
uv tool install git+https://github.com/shbunder/kairos-ai-factory
git clone https://github.com/shbunder/kairos-ai-factory && cd kairos-ai-factory
mkdir -p ~/.config/systemd/user && cp deploy/* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now kairos-hub kairos-backup.timer
loginctl enable-linger      # keep going when you are not logged in
```

Sign in at http://127.0.0.1:7450 with the key in `~/.kairos/owner.key`. Then **Settings**, *Let a machine join*, and:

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
| `root` | Where the clones and folders go, `~/kairos` unless you say otherwise. Only one runner works on a root at a time: a second one on it says so, waits a minute for the first to end, then stops, and leaves the first one's sessions alone. Two roots on one machine are two runners |
| `name`, `kind` | Another name for the machine; `server`, `laptop` or `computer` |
| `[headers]` | Sent with every call, for a door in front of the hub |
| `[environment]` | Given to the coding agent, like `ANTHROPIC_API_KEY` to use an API key instead of a Claude plan |

A session can do on a machine what its user can. If that user also holds things a session should never reach, make a user of its own for the runner.

On a Mac, run `kairos runner` in a terminal, or from a launch agent.

Kairos keeps no password or token with a repository's address. Of an `https` address everything before the `@` is taken off; of an address for SSH only a password, so the name in `git@example.com:me/thing.git` stays. So each machine has its own sign-in to a repository, in its own git: an SSH key, or a credential helper for `https`. An address that is not written plainly, such as one with a `/` in its password, is refused. A clone that a machine made with it keeps working there as it did; a new clone needs the machine's own sign-in, and the project's settings say so when it is missing. 
What an earlier version kept is cleaned once, when the new version opens the database for the first time: the addresses of each project, what its sessions were told, and what they said (the activity, their last words, their log and the prompts of their jobs). A sign-in in those texts is found by its form, what stands between `://` and the `@` before a host, and taken out wherever it stands, in any project. The checks of the main branch that were kept under a key with such a sign-in in it are dropped, since no address has that key any more; a finding a check made stays known under the clean key, when that key is the one listing of the repository. The file is then written anew. The hub answers only after that: measured with a database of 420 MB on a busy machine it took 17 seconds, and a second start, or one with nothing to clean, less than a tenth of a second. Whenever Kairos took a sign-in out of an address, then or when somebody saves one, it tells the owner with a question on the page: which project, and never the token.

Not cleaned is all other text: tickets (their titles and bodies), documents, questions, decisions, messages, the search index, the conversations with the orchestrator and other leads, and the setup command. In running text a sign-in is taken out only where it follows `://`. One with a `/` before its `@` but no `:` in front of that `/` stays, and so does an `@` after a `/`, which is a path. A check kept under the key of an address the project no longer has, with no sign-in in that key, stays as it is. Older copies of the hub's data and the files on the machines keep what they had too. So always end such a token at the repository's server.

A machine that reaches GitHub with an SSH key, while the project gives an `https` address, says so in its `runner.toml`:

```toml
[rewrite]
"https://github.com/" = "git@github.com:"
```

With `tmux` on the machine (`sudo apt install tmux`, `brew install tmux`), the sessions started there can also show in the Claude app. Only those of agents that are set to it in the project's settings do; as it comes, those are the leads. They stay open there to answer, about 150 MB each, in at most a tenth of the machine's memory. `tmux attach -t kairos-<first eight characters of the session's id>` opens one that shows there in a terminal.

## A key to read the checks at GitHub

For *Watch the checks on the main branch*. A public repository shows without a key that a check fails, and in which job; GitHub shows the log, and so the test that failed, only with one. A private repository needs a key for all of it.

1. At GitHub: *Settings*, *Developer settings*, *Personal access tokens*, *Fine-grained tokens*, *Generate new token*. Under *Repository access* choose only that repository. Under *Permissions* give *Actions*: *Read-only*, and nothing else. For a repository of an organisation, choose that organisation as the owner of the token.
2. On a machine that works on the repository, as the user of its runner. One is enough, best one that is always on: what another machine saw first without a key, this one completes:

   ```sh
   kairos read-key github.com/me/thing
   ```

   It asks for the key, which does not show, tries it, and keeps it in `~/.config/kairos/read-keys.json`, which only that user can read. The runner uses it from its next look on, without a new start. The key goes to GitHub only: not to the hub, a ticket, a session or a log. A session on that machine runs as the same user, so it could read the file, like `runner.toml`: give the key no more than this.
3. Switch it on in the project's settings. If a machine cannot read the checks, the board says why.

When the key ends, the board says that too; give a new one the same way. `kairos read-key github.com/me/thing --remove` takes it away here; end it at GitHub as well.

## Claude Code on a machine that joined

The sessions Kairos starts reach the board by themselves. For the ones you open yourself, make a key under **Settings**, *Connect Claude Code*, and on that machine run:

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
2. Cloudflare Access in front: an application for the whole host name that lets in only your own address, and later the ones you invite.
3. A way through for programs. For **runners**, a service token: make one in Access, add a policy with the action *Service Auth* for it to the application, and join with it. Nothing opens to the world:

   ```sh
   kairos join https://factory.example.com --repo 'github.com/me/*' \
     --header CF-Access-Client-Id --header CF-Access-Client-Secret
   ```

   It asks for the machine's key, then for the ID and the secret of the token.

   The **plugin** on another machine (see `kairos connect` above) cannot send a service token yet. It needs a second Access application with the policy *Bypass* for the paths `/mcp` and `/api/agent`. Programs go there with a Kairos key of their own; without one they get nothing.
4. `~/.config/kairos/hub.env`, then `systemctl --user restart kairos-hub`:

```sh
KAIROS_ADDRESS=https://factory.example.com
KAIROS_ACCESS_TEAM=my-team
KAIROS_ACCESS_AUDIENCE=the application's audience tag
KAIROS_OWNER_EMAIL=me@example.com
```

The hub answers only to the name in `KAIROS_ADDRESS` and to this machine's own. So a tunnel may bring `*.example.com` here.

A project's test version on the same machine can have a name there too, without another tunnel. One more line, and nobody can add one from the web page:

```sh
KAIROS_FRONT="orbit-test.example.com=http://127.0.0.1:7421"
```

Kairos passes such a name on as it is, streams included (not websockets). **Whoever knows that name reaches that program**: it needs its own sign-in, or its own Access application.

With the Access lines, a sign-in at Cloudflare with your address is also your sign-in here. Without them, your key is.

**To let somebody else in**, do both: add their address to the Access application, and invite the same address under *Settings*, *People*, where you also say which projects they are in. Access alone opens nothing: an address you did not invite is refused. Others sign in only through Access, so without those lines nobody but you gets in. A browser that holds the cookie of your key is you, whoever signed in at Cloudflare: do not use your key on somebody else's computer.

## Copies

`kairos backup FOLDER` copies everything the hub keeps into one file while it runs, and keeps the newest fourteen. The timer does it every night into `~/kairos-backups`. Put that folder on another disk too. To go back: stop the hub, unpack a copy into `~/.kairos`, start the hub.

## A newer version

On the machine of the hub:

```sh
uv tool upgrade kairos && systemctl --user restart kairos-hub kairos-runner
```

On every other machine, `uv tool upgrade kairos`, and then start its runner again: `systemctl --user restart kairos-runner`, or on a Mac stop it with Ctrl-C and run `kairos runner`. **Settings** shows which version each runner has, and marks one that is older than the hub. The hub never updates a machine: you do. The last number of a version counts the changes up to it.

At the step to the version that holds a root for its runner, see that the runner from before has ended (`systemctl --user status kairos-runner` shows it stopped, or on a Mac the terminal is back at its prompt) before you start a new one by hand: a runner from before keeps no hold on its root, so a new one cannot wait for it. A runner that finds its root held by another one says so and stops; under the service it tries again on its own, so it starts once the other one has ended.

The plugin in Claude Code is apart from that, and does not renew itself. On each machine where you connected Claude Code, this line brings the newest one. It needs no key, and Kairos need not be installed there:

```sh
claude plugin marketplace update kairos && claude plugin update kairos@kairos
```

Then open the Claude sessions there again, or type `/reload-plugins` in them. The first half fetches what is on the main branch; the second half alone finds nothing new. The plugin has no version number of its own: its version is the commit it came from, so nobody has to raise a number. After a change elsewhere in Kairos it is renewed too, and is then the same.

Sessions at work stop with the runner and go on where they were when it is back.

The page in your browser is the new one when you next load it, also behind a door that keeps files. A page that was left open says that there is a newer version, with a button that loads it.
