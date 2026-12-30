# Kairos

An AI factory for software projects, on your own server. It keeps what surrounds the code, in place of Jira and Confluence: tickets, documents, decisions, questions for you. It also runs the Claude Code sessions that build, review and test, on your own machines, and shows what each of them does.

Kairos is the Greek word for the right moment. K41-R05, if you are a robot.

![The board](docs/board.png)

- **One place for every project.** A board, documents with all their versions, sessions, branches, and screens of the project's own.
- **Nothing in your repository.** The code stays the code. Kairos finds a project by the address of its repository.
- **Talk to one agent, not to all.** The orchestrator hands out the work and tells you how things stand. What is made and how, you work out in your own Claude sessions, which write the tickets and tell the orchestrator what it should know.
- **You decide.** What needs you is on top, with advice. Only you can answer.
- **Your machines, your sign-in.** Work happens where Claude Code is installed and signed in. Kairos never sees that sign-in.

## Start

You need [uv](https://docs.astral.sh/uv/), git, and Claude Code signed in on the machine that will do the work.

```sh
uv tool install git+https://github.com/shbunder/kairos-ai-factory
kairos hub            # http://127.0.0.1:7450; your key is in ~/.kairos/owner.key
```

Sign in, open **Settings**, and press *Connect a computer*. Tick what the computer is for, and follow the steps it shows. Then, in a project's folder, ask Claude:

> Onboard this project to Kairos

## Read on

- [How it works](docs/how-it-works.md): the parts, what each may do, and how they talk to each other
- [Install it for good](docs/install.md): as a service, behind Cloudflare, with backups
- [Another coding agent than Claude Code](docs/another-agent.md)

MIT licence.
