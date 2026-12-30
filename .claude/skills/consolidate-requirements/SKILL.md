---
name: consolidate-requirements
description: How req-consolidator merges the extractor results into functional-requirements.json - duplicates, sources, conflicts, questions - with the format and a worked example. Read by the req-consolidator subagent; not for direct use.
user-invocable: false
---

# Consolidate the requirements of one document

## Input

- `requisitos/extraction/batch-NN.result.json`, one per batch (schema
  `extracted-batch.schema.json`): requirements with batch-local ids
  (`B01-001`), skipped chunks and questions.
- `requisitos/chunks.json`: the anonymised text, to check a requirement
  against what the document says. Read it; do not rewrite it.

## Output

`requisitos/functional-requirements.json` (schema
`schemas/v1/functional-requirements.schema.json`):

```json
{
  "schema_version": 1,
  "document_id": "DOC-01",
  "language": "pt",
  "requirements": [
    {"id": "FR-001", "statement": "...", "actor": "...", "category": "automation", "priority": "must",
     "sources": ["C-0003", "C-0009"], "acceptance": ["..."], "merged_from": ["B01-002", "B02-001"]}
  ],
  "conflicts": [{"id": "CF-01", "requirements": ["FR-003", "FR-007"], "description": "..."}],
  "questions": [{"id": "Q-01", "about": ["FR-002"], "question": "...", "answer": null}],
  "dropped": [{"id": "B02-004", "reason": "not-a-requirement", "note": "..."}]
}
```

`document_id` and `language` come from `chunks.json`.

## Rules

1. **Every extractor requirement is accounted for exactly once**: in the
   `merged_from` of one requirement, or in `dropped` with a reason
   (`not-a-requirement` or `out-of-scope`) and a short note. `extract.py
   finalize` refuses anything else.
2. **Merge duplicates**: two extractor requirements that ask for the same
   thing become one, with both ids in `merged_from`. Requirements that only
   look alike (a limit on loans and a limit on renewals) stay apart.
3. **Keep every source**: a requirement's `sources` include all sources of
   everything in its `merged_from`, so each requirement still points at the
   sentences it came from.
4. **Ids**: `FR-001`, `FR-002`... in the order the document presents them.
5. **statement**: one sentence, faithful to the text, in the document's
   language. Merge acceptance checks without losing any. Keep the strongest
   priority of the merged items unless the text says otherwise.
6. **conflicts**: when two requirements cannot both hold (3 loans here, 5
   there; only the team edits vs. everyone edits), keep both requirements
   and add a conflict naming them. Do not choose: the consultant does.
7. **questions**: carry over the extractors' questions that still matter
   (rewritten to point at FR ids), drop the ones the whole document answers,
   and add your own when a requirement is ambiguous or depends on something
   the document does not say. `answer` is always `null`: the consultant fills it.
8. **Placeholders** stay exactly as written; never add one that is not in
   `chunks.json`.
9. **Nothing new**: no requirement, number, deadline or feature that the
   chunks do not support. Salesforce choices are for the design (M3), not here.

## Worked example

Extractors:

```
B01-002 "O colaborador recebe um aviso por e-mail um dia antes da devolução." sources C-0004
B02-001 "Enviar lembrete de devolução por e-mail na véspera." sources C-0009
B02-003 "Cada colaborador pode ter até 5 livros emprestados." sources C-0010
B01-001 "Cada colaborador pode ter no máximo 3 livros emprestados." sources C-0003
```

Result (part):

```json
{"requirements": [
  {"id": "FR-001", "statement": "Um colaborador tem no máximo 3 livros emprestados ao mesmo tempo.",
   "actor": "colaborador", "category": "automation", "priority": "must", "sources": ["C-0003"],
   "acceptance": ["Com 3 empréstimos ativos, um quarto é recusado."], "merged_from": ["B01-001"]},
  {"id": "FR-002", "statement": "O colaborador recebe um aviso por e-mail um dia antes da devolução.",
   "actor": "colaborador", "category": "automation", "priority": "should", "sources": ["C-0004", "C-0009"],
   "acceptance": ["O aviso sai uma vez, um dia antes da devolução."], "merged_from": ["B01-002", "B02-001"]},
  {"id": "FR-003", "statement": "Um colaborador pode ter até 5 livros emprestados.",
   "actor": "colaborador", "category": "automation", "priority": "unknown", "sources": ["C-0010"],
   "acceptance": [], "merged_from": ["B02-003"]}],
 "conflicts": [{"id": "CF-01", "requirements": ["FR-001", "FR-003"],
   "description": "O limite de empréstimos aparece como 3 (C-0003) e como 5 (C-0010)."}],
 "questions": [{"id": "Q-01", "about": ["FR-001", "FR-003"],
   "question": "Qual é o limite de empréstimos por colaborador: 3 ou 5?", "answer": null}]}
```

Before writing, check: every `B..` id is in exactly one `merged_from` or in
`dropped`; every requirement keeps the sources of what it merged.

## Reconsolidation (`Mode: reconsolidate`)

The consultant answered questions in `functional-requirements.json` (the
`answer` field). `extract.py reconsolidate` kept a copy of the file in
`extraction/functional-requirements.previous.json`. Read the current file,
the extractor results and `chunks.json`, and write the file again with the
answers applied:

1. **Keep every requirement id** (`FR-001`…): change a requirement in place
   when an answer refines it (a deadline, a volume); never renumber.
2. **A new requirement from an answer** gets the next free id, `from_answers:
   ["Q-02"]`, no `merged_from`, and as `sources` the chunks the question was
   about (its `C-` ids, or the sources of the requirements it was about).
   A requirement changed by an answer keeps its `merged_from` and adds
   `from_answers`.
3. **Every answered question** gets `applied_to`: the requirements it created
   or changed, or `[]` when it changes none. Keep the question and its
   `answer` exactly as the consultant wrote them: never edit an answer.
4. A new question may come up; add it with `answer: null`.
5. Everything above still holds: sources kept, no invented placeholders,
   nothing the chunks and the answers do not say.

Example: Q-02 "A administração dos acessos pela TI é requisito do sistema?"
about `C-0004`, answered "Sim: a TI concede e retira o acesso de edição." →

```json
{"id": "FR-005", "statement": "A TI concede e retira o acesso de edição dos livros.", "actor": "TI",
 "category": "security", "priority": "must", "sources": ["C-0004"], "acceptance": [],
 "from_answers": ["Q-02"]}
```

and Q-02 gets `"applied_to": ["FR-005"]`.
