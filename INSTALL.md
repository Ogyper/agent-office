# Install Agent Office

These steps are written so an AI agent can follow them. A person can too.

## You need
- Python 3.10 or newer (`python --version`).
- The Claude Code CLI, installed and signed in (`claude --version`; run `claude` once and sign in). Without it the office opens but agents cannot work.
- git, to clone the repository.

No other install step: nothing to build, no packages to download.

## Steps
1. `git clone https://github.com/Ogyper/agent-office.git agent-office`
2. `cd agent-office`
3. `python start.py`

`start.py` picks the first free port from 8800, prints the address (for example `http://localhost:8800/`) and opens your browser. Use `--no-browser` to skip that and `--port N` to start looking at another port.

## What you get
Your offices live in `offices/` inside this folder (git-ignored): one folder per office with its `office.json`, its event log and one folder per agent (`CLAUDE.md` with its instructions). Each agent's `CLAUDE.md` is regenerated when the team changes; put standing notes for an agent in a `notes.md` next to it.

## Things to know
- **Cost.** Every agent run is a `claude -p` call on your own Claude account and uses your usage. Autopilot (idle work) and automatic review after each task are off unless you turn it on in an office's `office.json` (`"autopilot": true`, `"auto_review": true`).
- **Guardrails, not a sandbox.** Agents may not run `git push`, delete or copy files off the machine with common commands, or read `.env` and key files. This is a deny list: a determined agent could find another way. Review what agents may do before pointing them at a folder you cannot afford to lose. A per-agent "full access" mode removes the list.
- **Local only.** The server binds to `127.0.0.1` and rejects other origins.

## Uninstall
Stop the server (Ctrl+C) and delete the folder.
