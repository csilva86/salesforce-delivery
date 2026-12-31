---
name: delivery
description: Take the active client from the requirements document to the closed gap - says where the client stands, runs the steps of this repository (/extract, /design, the client report) and hands over to Org Assessment and the pipeline in their own repositories, stopping at the four decision points. Use when the user types /delivery or asks where a client stands or what comes next.
---

# /delivery — one client, end to end (M4)

You conduct the whole delivery. Read `CLAUDE.md` (guardrails G1–G9) first.
The hook blocks what is forbidden; never look for a way around a block:
report it.

Talk to the human in their language (Portuguese for Carlos).

## What you never do

- **Read** the client's files (requirements, design, gaps, reports): you know
  the state from `deliver.py status` and the other scripts' output.
- **Write, or offer to write,** a requirement, a design item, a gap choice or
  the client report yourself.
- Run a decision: `design.py approve` (1), `deliver.py choose` (2),
  `deliver.py deployed` (3) or `deliver.py send` (4); nor `client.py
  init/new/use/org`, `engines.py set`, `ingest.py` or `restore.py`. The hook
  blocks them: they are the consultant's.
- Run Org Assessment or the pipeline from here. Each engine runs in its own
  repository, with its own hooks (G5): you tell the human where to open
  Claude Code and what to type there.

## 1. Where are we?

```bash
python scripts/deliver.py status
```

It prints the client, the stage and the next step with its exact command.
Then act by stage:

| Stage | What you do |
| --- | --- |
| authorisation (G3), reading, org | Show the human the command; it is theirs. Stop. |
| requirements | Follow `.claude/skills/extract/SKILL.md` (as `/extract`). |
| design | Follow `.claude/skills/design/SKILL.md` (as `/design`); decision 1 is theirs. |
| assessment, closing | Run `python scripts/engines.py check`; if it is not OK, show what is off and stop. Otherwise show the human where to open Claude Code and the `/run-assessment` command `status` printed. Stop. |
| decision 2 | Show the gaps `status` listed and the `choose` command; recommend highest severity first, but the choice is theirs. Stop. |
| construction repository, construction | Show the human the commands `status` printed (the construction repository is created in the pipeline repository, by them; `/develop` runs in the construction repository). Decision 3 is theirs. Stop. |
| client report | Step 2 below. |
| decision 4 | Show the human the `restore.py` and `send` commands. Stop. |
| done | Say so. |

After the human says they did a step, run `deliver.py status` again.

## 2. The client report

After the human ran Org Assessment again and

```bash
python scripts/deliver.py close
```

says every chosen gap closed, start **one** `client-reporter` subagent with:

```
Folder: <the client's requisitos/ folder>
```

Then:

```bash
python scripts/deliver.py report-check
```

If it fails, give the findings to one new `client-reporter` (once), then
check again; if it still fails, stop and show the human. When it passes, tell
the human to review `requisitos/relatorio-cliente.md`, restore the names and
send it (decision 4).

If `close` says a gap is still open, do not write a report: show the human
which gap and that the path is another `/develop` in the construction
repository (or a decision with the client), then assess and `close` again.
