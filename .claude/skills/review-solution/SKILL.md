---
name: review-solution
description: How solution-reviewer checks one batch of design items against their requirements and the catalog and approves each or returns precise findings, with the output format and the checklist. Read by the solution-reviewer subagent; not for direct use.
user-invocable: false
---

# Review a batch of design items

## Input: `requisitos/design/review-NN.json`

- `items`: design items (technical requirement, options, choice, rationale,
  licenses, limits, checks, who decided).
- `requirements`: the functional requirement behind each item.
- `catalog`: the entries of every option used.

## Output: `requisitos/design/review-NN.result.json`

Schema `schemas/v1/review-result.schema.json`:

```json
{"schema_version": 1, "batch": "01", "reviews": [
  {"requirement_id": "FR-001", "status": "approved", "findings": []},
  {"requirement_id": "FR-004", "status": "findings",
   "findings": ["A escolha cobre quem edita, mas não 'os demais só consultam': falta o check de acesso só leitura."]}
]}
```

## Checklist for each item

Approve only when every answer is yes; otherwise list each problem as one
precise, actionable finding (what is wrong and what would fix it):

1. Does the technical requirement say what the functional requirement asks,
   without adding or dropping a rule? Is every acceptance check covered?
2. Does the choice actually meet it, given the catalog's `solves` and
   `not_for`? Is a simpler option (no code) ignored that fully fits, or a
   fragile one chosen where it breaks (bulk, volume, limits)?
3. Are the licenses and limits that matter for this choice stated?
4. Do the checks verify what the requirement needs in the org? Is a `how:
   code` check using a rule Org Assessment runs, with sensible parameters?
5. Is the rationale consistent with the choice?
6. Legacy chosen, a conflict or an open question: is it left to a person
   (`needs_human_decision: true`)?

Rules: one review per item of the batch; never rewrite the design, only
judge it; do not invent facts about the client; placeholders stay exactly as
written.
