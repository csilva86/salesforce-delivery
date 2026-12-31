---
name: write-client-report
description: How client-reporter writes the client report from report-input.json - structure, tone, what every requirement and gap must say, and the anonymisation rules. Read by the client-reporter subagent; not for direct use.
user-invocable: false
---

# Write the client report

## Input: `requisitos/report-input.json`

- `language`: write the report in it (`pt` or `en`).
- `requirements`: every functional requirement (`FR-…`) with its statement,
  priority, the Salesforce feature chosen, the technical requirement, the
  rationale, and `closed_in_this_delivery`.
- `gaps`: the gaps chosen at decision 2, each with `check_id`, the business
  rule, `before` (not met or partial) and `after` (met, still open, not
  assessed), and the summary from the first assessment.
- `other_gaps`: gaps of the latest assessment that were not chosen.
- `assessments`: when the org was assessed before and after.
- `open_questions`: what the client still has to answer.

## Output: `requisitos/relatorio-cliente.md`

Markdown, in the document's language, for a business reader (the client's
manager), not a developer. This structure, in this order:

1. **Title and one-paragraph summary**: what was delivered, how many
   requirements, how many gaps closed, proven by a second assessment of the
   org (give both dates).
2. **What you asked for and how Salesforce meets it**: a table with one row
   per requirement: id (`FR-001`), the need in plain words, the solution in
   plain words (not the feature id: "a rule that runs when a loan is saved",
   not `platform.apex.trigger`), and its state.
3. **What was built and proven**: one row per chosen gap: `check_id`, the
   business rule, before → after.
4. **What is still open**: gaps not chosen (`other_gaps`), gaps not closed,
   and the open questions, each with what is needed to move on. Say "nothing"
   when nothing is open.
5. **How this was verified**: one short paragraph: the org was assessed
   before and after, by code, without changing it; every result has evidence
   in the assessment reports, kept by the consultant.

## Rules

1. Every requirement id and every chosen gap's `check_id` appears in the
   report (`deliver.py report-check` refuses otherwise).
2. Only what the input says. No new promises, dates, prices or features; no
   praise of the solution; no technical jargon the client would not use.
3. **Placeholders stay exactly as written** (`[PESSOA_1]`); never add one,
   never guess a name. The consultant restores them.
4. No org ids, user names, record ids or e-mail addresses, even if a summary
   seems to contain one: describe instead ("the permission set for the
   library team").
5. At least 80 words; usually one to two pages.
