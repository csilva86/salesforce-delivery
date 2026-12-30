---
name: extract
description: Extract and consolidate the functional requirements of the active client's approved document - req-extractor in parallel per batch (Haiku), then req-consolidator once (Sonnet), with the exact checks run by scripts/extract.py. Use when the user types /extract or asks to extract the requirements.
---

# /extract — requirements from the anonymised document (M2)

You conduct; the subagents read and write. Read `CLAUDE.md` (guardrails
G1–G9) first. The hook blocks what is forbidden; never look for a way around a
block: report it.

Talk to the human in their language (Portuguese for Carlos); files stay as
the skills say.

**You never** read the chunks, the batches or the results to rewrite them,
write a requirement yourself, run `ingest.py` or `restore.py`, or open
`entrada/`, `privado/` or `entrega/`. You read script output and the
subagents' one-line answers. This keeps the conductor cheap (design doc:
"a orquestração não pensa").

## 1. Is the client ready?

```bash
python scripts/client.py status
```

It must show an active client and `is authorised`. If not, stop and tell the
human what is missing (`client.py use`, `autorizacao.md`). Never run
`client.py init/new/use` yourself.

## 2. Plan the batches

```bash
python scripts/extract.py plan
```

It refuses until the consultant approved the anonymisation (G2): if so, stop
and tell the human to review `privado/revisao.md` and run `ingest.py approve`.
If extraction already ran, ask the human before rerunning with `--force`
(earlier results are removed). If the human gives a batch size (for example
`/extract --max-chunks 3`, to see several extractors at work on a short
document), pass `--max-chunks N`. Note the `Folder:` it prints.

## 3. One req-extractor per batch, in parallel

In **one message**, start one `req-extractor` subagent per batch (the Agent
tool, `subagent_type: req-extractor`), all at once. Give each exactly:

```
Batch: <Folder>/batch-NN.json
Result: <Folder>/batch-NN.result.json
```

Nothing else: no chunk text, no other batch, no summary of the document.

## 4. Check the batches

```bash
python scripts/extract.py check
```

For each batch it lists as FAIL, start one new `req-extractor` for that batch
with the same two lines plus the check's findings for it. **Once.** If a batch
still fails, stop and show the human the findings (design doc: an answer out
of the schema goes back once, then stops).

## 5. Consolidate, once

Start one `req-consolidator` subagent with:

```
Folder: <client requisitos/ folder, the parent of extraction/>
```

## 6. Finalize

```bash
python scripts/extract.py finalize
```

If it fails, give the findings to one new `req-consolidator` (once), then run
`finalize` again; if it still fails, stop and show the human.

## 7. Report to the human

In their language, short:

- how many requirements, conflicts, open questions and dropped items
  (from `finalize`);
- the conflicts and questions are theirs: they answer the questions
  (`answer`) and resolve the conflicts in `functional-requirements.json`
  before the design (M3);
- if asked to check against the evaluation set:
  `python scripts/extract.py score --expected examples/avaliacao/extracao-esperada.json`.

Do not paste requirement text into the chat unless the human asks; it is the
client's, even anonymised.
