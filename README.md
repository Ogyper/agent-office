# Agent Office

![Agent Office](docs/media/cover.png)

**Your Claude Code agents, in an office you can watch.** You hire a team, give the manager one request, and see who is working, who passed work to whom, and what came back. Everything runs on your own machine.

![Demo: one request, a designer and a developer, a finished web page](docs/media/demo.gif)

*A real run, sped up: the manager asks the designer for a look, the developer builds a one-page site from it, the manager reports back.*

## What you can do

- **Hire by profession.** Packs: Software, Video production, Design and marketing, Research, Blank. Each hire is a real agent with its own folder and instructions.
- **Talk to one person.** You message the manager. Workers never ask you directly; their questions go to the manager, who asks you only when needed.
- **Watch the hand-offs.** Work flies between desks, busy people show typing dots, and the side panel holds each agent's conversation.
- **Attach images** to a message.
- **Make it yours.** Add rooms beside or in front of the building, decorate them, switch to night.

![The office at night](docs/media/office-night.png)

## Install

You need Python 3.10+ and the [Claude Code CLI](https://docs.claude.com/en/docs/claude-code), installed and signed in. Nothing to build, no packages to download.

```
git clone https://github.com/Ogyper/agent-office.git agent-office
cd agent-office
python start.py
```

Or give the repository link to your own agent and ask it to follow [INSTALL.md](INSTALL.md).

## Before you use it

- **It uses your Claude usage.** Every agent run is a `claude -p` call on your account. A team costs more than a single session. Autopilot and automatic review are off unless you turn them on.
- **Guardrails, not a sandbox.** A deny list stops agents from common push, delete and secret-reading commands. It is easy to get around: workers can run shell commands with your user's rights, and they load your Claude Code settings and skills. Do not point them at a folder you cannot afford to lose, or at files or web pages you do not trust.
- **Local only.** The server binds to `127.0.0.1`.
- **Early.** Tested mainly on Windows. Expect rough edges.

## Develop

Tests: `python -m unittest discover` and `cd ui && npm test`. The built UI is committed in `dist/`; rebuild it with `cd ui && npm run build`.

Licence: MIT.
