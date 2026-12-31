# Contracts between the engines (v1)

The engines talk only through files with a schema. Each schema lives once, in
`schemas/v1/`, and every engine tests against the same version: if a format
changes, the CI of the producer and of the consumer fails before a run does.

| File | Written by | Read by | Carries |
| --- | --- | --- | --- |
| `requisitos/chunks.json` | `scripts/ingest.py` (M1) | `req-extractor` | Anonymised chunks, each with an id, section and page (or sheet and row); the consultant's review of the anonymisation; OCR confidence when scanned (M1.1) |
| `requisitos/functional-requirements.json` | `req-consolidator` (M2) | `solution-architect` | Functional requirements, each with the chunks it came from and the extractor items it merged; conflicts, questions and dropped items |
| `requisitos/solution-design.json` | `design.py merge` from `solution-architect`, `solution-decider`, `solution-reviewer` (M3) | consultant (decision 1), `design.py approve` | Per requirement: technical requirement, options from the catalog, choice, rationale, licenses, limits, hard flag, the Org Assessment checks, review |
| `requisitos/requirements.yaml` | `design.py approve`, from the approved design (M3) | Org Assessment | Business rules and checks in Org Assessment's format, plus `origin` (the requirements behind each rule) |
| `avaliacao/gaps.json` | Org Assessment (`avaliacao/reports/<alias>/<ts>/gaps.json`; `deliver.py choose` copies the one of decision 2 here) | consultant (decision 2), pipeline | Gaps with evidence and the rule they belong to |
| `run-state.json` | orchestrator scripts | orchestrator | Stage, the four decisions, the token budget and the cost per step |

Inside the requirements engine, two more files have schemas (M2):
`extraction/batch-NN.json` (`batch.schema.json`, one batch of chunks for one
extractor) and `extraction/batch-NN.result.json`
(`extracted-batch.schema.json`, what that extractor found, with every chunk
used or skipped). The design adds `design/arch-NN.result.json`
(`design-result.schema.json`), `design/decide.result.json`
(`decide-result.schema.json`) and `design/review-NN.result.json`
(`review-result.schema.json`); the catalog has `catalog.schema.json`.

## The chain

Every file points at the one before it, so a closed gap leads back to the
sentence in the client's document that asked for it:

```
gap BR-01.2 → rule BR-01 → origin FR-004 → sources C-0004 → "Só a equipe da biblioteca cria e edita livros..."
```

`python scripts/validate_contracts.py --trace <client folder>` validates each
file and the chain: unknown chunks, requirements without a design item, rules
whose origin is unknown, gaps whose rule is unknown, and a `requirements.yaml`
without an approved design all fail.

## Rules a schema cannot hold

Checked by `delivery/contracts.py`:

- a design choice is one of its options, and an item without a choice waits
  for a person (`needs_human_decision: true`);
- an approved design has an approver, a date, a choice for every item and
  every item approved by the reviewer;
- check ids start with their rule id and are unique;
- requirement and chunk ids are unique;
- an approved anonymisation has a reviewer, a date and no open candidates.

Every object refuses unknown fields, so free text cannot slip client data into
a place nobody reviews. `chunks.json` must say `"anonymized": true`.

## Versions

A breaking change is a new folder (`schemas/v2`), never an edit that existing
files would fail. `gaps.schema.json` describes what Org Assessment writes
today (`checks/report.py`); from M4 Org Assessment's own CI tests against it.
