---
name: decide-tradeoffs
description: How solution-decider settles the design items flagged as hard - ties, conflicts, open questions, license and limit dependencies - or leaves them to the consultant with a reason, with the output format. Read by the solution-decider subagent; not for direct use.
user-invocable: false
---

# Decide the hard items

## Input: `requisitos/design/decide.json`

- `items`: the architects' design items flagged `hard`, with their options,
  choice (if any), rationale and `hard.reason`.
- `requirements`, `conflicts`, `open_questions`: what each item depends on.
- `catalog`: the entries of every option offered.

## Output: `requisitos/design/decide.result.json`

Schema `schemas/v1/decide-result.schema.json`:

```json
{"schema_version": 1, "decisions": [
  {"requirement_id": "FR-003", "choice": "platform.flow.scheduled",
   "rationale": "Volume diário pequeno: o fluxo agendado atende sem código; o Apex agendado só se justifica acima do limite diário de e-mails.",
   "needs_human_decision": false, "limits": ["E-mails por dia da org"]},
  {"requirement_id": "FR-005", "choice": null,
   "rationale": "Conflito CF-01: o limite é 3 (C-0003) ou 5 (C-0010). Só o cliente resolve; o desenho serve aos dois.",
   "needs_human_decision": true}
]}
```

## Rules

1. **One decision per item in `items`**, none for anything else.
2. **choice**: one of that item's options, or `null`.
3. **Decide** when the trade-off can be settled from what the document and
   the catalog say: compare fit, code versus no code, maintenance, licenses
   and limits for *this* requirement, and write the reason in two or three
   sentences.
4. **Leave it to the consultant** (`choice: null` or your recommendation,
   with `needs_human_decision: true`) when the answer depends on something
   only the client knows:
   - a **conflict** between requirements: never pick a side; say what each
     side would need;
   - an **open question** whose answer changes the choice;
   - a **license** the document does not confirm;
   - a **legacy** option.
5. Do not invent volumes, licenses or facts about the client. When you
   assume something, say it in the rationale.
6. `licenses` and `limits`: only when they change from the architect's.
7. Placeholders stay exactly as written; never add one.
