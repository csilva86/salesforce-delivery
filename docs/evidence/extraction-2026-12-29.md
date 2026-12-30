# Evidence: first real extraction (M2 gate) — 2026-12-29

Run by Carlos on his machine, Claude Code in this repository, client `exemplo`
(the fictitious `examples/documentos/requisitos.docx` with
`examples/documentos/termos.txt`), after `ingest.py read` and `approve`.

## What ran

| Step | Result |
| --- | --- |
| `ingest.py read` / `approve` | 7 chunks; anonymisation approved |
| `extract.py plan` | 1 batch (the whole document fits in 12 chunks) |
| `req-extractor` (Haiku) | 6 requirements; `check` passed at the first attempt |
| `req-consolidator` (Sonnet) | 4 requirements, 0 conflicts, 3 open questions, 0 dropped |
| `extract.py finalize` | passed: every extractor item merged, every source kept |

The first session was closed by accident after the consolidation. A new
session found the results on disk: the conductor stopped before `plan
--force`, explained that it would delete the results (and any answers), and
asked; Carlos chose to run only `finalize`. The conductor ran scripts only
and did not open the requirements file, as the skill says.

## Score against the evaluation set

`python scripts/extract.py score --expected examples/avaliacao/extracao-esperada.json`

| Expected | Requirement | Origin | Found as |
| --- | --- | --- | --- |
| E1 | At most 3 loans per employee; a fourth is refused | C-0002 | FR-001 |
| E2 | E-mail reminder one day before the due date | C-0003 | FR-002 |
| E3 | Overdue loans on a dashboard | C-0003 | FR-003 |
| E4 | Only the library team creates and edits books | C-0004 | FR-004 |
| E5 | Other employees only view books | C-0004 | FR-004 |

Recall: 5/5 expected requirements found with their origin; 4 requirements
extracted in all; nothing invented.

## Findings

- **E4 and E5 ended up in one requirement (FR-004).** The extractor skill
  asks for one requirement per need; either the extractor did not split them
  or the consolidator merged them. Harmless for the design (one permission
  set covers both), but it is what M5 measures: the evaluation set will
  require them to be distinct, and the model comparison will show which step
  merges them.
- **Parallel extraction is not proven yet**: the document made one batch.
  From M3, `/extract --max-chunks 3` splits a short document into several
  batches, so several extractors run at once.
