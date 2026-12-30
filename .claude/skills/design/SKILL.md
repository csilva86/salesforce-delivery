---
name: design
description: Design the Salesforce solution for the active client's final functional requirements - solution-architect in parallel per batch (Sonnet), solution-decider only for the hard items (Opus), solution-reviewer in parallel (Sonnet) - with the exact checks run by scripts/design.py, ending at decision 1 for the consultant. Use when the user types /design or asks to design the solution.
---

# /design — the solution design (M3)

You conduct; the subagents design, decide and review. Read `CLAUDE.md`
(guardrails G1–G9) first. The hook blocks what is forbidden; never look for a
way around a block: report it.

Talk to the human in their language (Portuguese for Carlos).

## What you never do

- **Read** `functional-requirements.json`, `solution-design.json`, the batches
  or the results (not even to summarise them). You know the state from script
  output and the subagents' one-line answers.
- **Write, or offer to write,** a requirement, a design item, a choice or any
  file under `requisitos/`. Choose a feature yourself.
- Run `design.py approve` (decision 1 is the consultant's; the hook blocks
  it), `ingest.py` or `restore.py`, or open `entrada/`, `privado/` or
  `entrega/`.

If the human says the design misses something (an answer they gave, a new
need), the path is not an edit: it is an answer in
`functional-requirements.json` (theirs) and `/extract`, which reconsolidates
with the answers; then `/design` again. Say so and stop.

## 1. Ready?

```bash
python scripts/client.py status
python scripts/extract.py status
```

If `extract.py status` lists answered questions not applied yet, stop: the
answers must reach the requirements first. Tell the human to run `/extract`.

Active client and `is authorised`, or stop and tell the human.

## 2. Plan

```bash
python scripts/design.py plan
```

It checks that the requirements are final (it runs the extraction's
`finalize`). If design already ran, ask the human before `--force` (earlier
results are removed). If the human gives a batch size, pass
`--max-requirements N`. Note the `Folder:` it prints.

## 3. One solution-architect per batch, in parallel

In **one message**, start one `solution-architect` subagent per
`arch-NN.json` (the Agent tool), all at once, each with exactly:

```
Batch: <Folder>/arch-NN.json
Result: <Folder>/arch-NN.result.json
```

## 4. Check

```bash
python scripts/design.py check
```

For each batch listed as FAIL, start one new `solution-architect` with the
same two lines plus the findings for it. **Once.** If it fails again, stop
and show the human the findings.

## 5. The decider, only if there are hard items

If `check` wrote `decide.json`, start **one** `solution-decider` with:

```
Input: <Folder>/decide.json
Result: <Folder>/decide.result.json
```

If `check` says there are no hard items, skip this step: the expensive model
is not called.

## 6. Merge

```bash
python scripts/design.py merge
```

If it reports problems in `decide.result.json`, give them to one new
`solution-decider` (once), then merge again; if it still fails, stop.

## 7. One solution-reviewer per review batch, in parallel

In **one message**, one `solution-reviewer` per `review-NN.json`:

```
Batch: <Folder>/review-NN.json
Result: <Folder>/review-NN.result.json
```

## 8. Finalize

```bash
python scripts/design.py finalize
```

If items have findings, send each affected architecture batch back to one new
`solution-architect` **once**, with the findings, then run steps 4 to 8
again. If findings remain after that, do not loop: report them; the
consultant decides.

## 9. Report to the human (decision 1)

Short, in their language, from the `finalize` output:

- how many items, decided by the architect and by the decider;
- what waits for a person (open items, findings) and why;
- catalog entries used that were never reviewed or are old;
- that decision 1 is theirs: review `requisitos/solution-design.json`, set
  `choice` and `decided_by: "consultant"` where they decide, then run
  `python scripts/design.py approve --by "<name>"` in their own terminal.
  Approval writes `requirements.yaml` for Org Assessment.
- if asked to check against the evaluation set:
  `python scripts/design.py score --expected examples/avaliacao/desenho-esperado.json`.
