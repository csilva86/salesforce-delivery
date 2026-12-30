---
name: extract
description: Extract and consolidate the functional requirements of the active client's approved document - req-extractor in parallel per batch (Haiku), then req-consolidator once (Sonnet), with the exact checks run by scripts/extract.py; and, when the consultant has answered questions, reconsolidate with the answers. Use when the user types /extract or asks to extract the requirements or apply the answers.
---

# /extract — requirements from the anonymised document (M2, M3.1)

You conduct; the subagents read and write. Read `CLAUDE.md` (guardrails
G1–G9) first. The hook blocks what is forbidden; never look for a way around a
block: report it.

Talk to the human in their language (Portuguese for Carlos); files stay as
the skills say.

## What you never do

- **Read** `chunks.json`, the batches, the results or
  `functional-requirements.json` (not even to summarise them). You know the
  state from script output (`extract.py status`, `check`, `finalize`) and the
  subagents' one-line answers.
- **Write, or offer to write,** a requirement, a question, an answer or any
  file under `requisitos/`. New or changed requirements come only from the
  consolidator: when the human wants one, the path is an answer to a question
  in `functional-requirements.json` (theirs to write) and a reconsolidation.
- Run `ingest.py` or `restore.py`, or open `entrada/`, `privado/` or `entrega/`.

This keeps the conductor cheap and the requirements checked (design doc:
"a orquestração não pensa").

## 1. Where are we?

```bash
python scripts/client.py status
python scripts/extract.py status
```

`client.py status` must show an active client and `is authorised`; if not,
stop and tell the human (`client.py use`, `autorizacao.md`). Never run
`client.py init/new/use` yourself.

`extract.py status` says what comes next:

- extraction (plan, extractors) → step 2;
- check or consolidation → step 4 or 5;
- **answered questions not applied yet** → step 8 (reconsolidation), without
  redoing the extraction;
- requirements final → tell the human; nothing to do unless they ask to redo
  it (then step 2 with `--force`, after their yes: it deletes the results and
  their answers' effect).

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

In their language, short, from the `finalize` output:

- how many requirements, conflicts, open questions and dropped items, and how
  many came from their answers;
- the conflicts and questions are theirs: they answer the questions
  (`answer`) and resolve the conflicts in `functional-requirements.json`,
  in their own editor, writing names as the placeholders of the text
  (`[PESSOA_1]`) or as roles; then `/extract` again applies the answers;
- if asked to check against the evaluation set:
  `python scripts/extract.py score --expected examples/avaliacao/extracao-esperada.json`.

Do not paste requirement text into the chat; it is the client's, even
anonymised.

## 8. Reconsolidate with the answers

```bash
python scripts/extract.py reconsolidate
```

It refuses an answer that contains a client name, e-mail, document number or
phone (G2): tell the human which question to rewrite, nothing more. Otherwise
start one `req-consolidator` with:

```
Folder: <the Folder it printed>
Mode: reconsolidate
```

Then step 6 (`finalize`) and step 7.
