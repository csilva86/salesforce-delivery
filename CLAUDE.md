# CLAUDE.md — salesforce-delivery

One product for the Salesforce consultant: a client's functional requirements
document goes in; the solution design, the org assessment, the code and the
proof that each gap closed come out. Outside it is one command (`/delivery`,
from M4); inside it runs three engines, each with the least privilege it needs:

1. **Requirements** (this repository): document → anonymised chunks →
   functional requirements → solution design → `requirements.yaml`.
2. **Assessment** ([org-assessment](https://github.com/csilva86/org-assessment)):
   reads the org, writes `gaps.json`.
3. **Construction** ([salesforce-dev-pipeline](https://github.com/csilva86/salesforce-dev-pipeline)):
   builds the chosen gaps up to a validated pull request.

A person decides at four points: the design, the gaps to build, the code
(merge and deploy) and the closing report.

Design doc: "CSLLABS · Produto de entrega Salesforce com IA".

## ⚠️ Guardrails — read before doing anything

This repository works on **real client documents**. The rules below are
enforced by `.claude/hooks/guard_delivery.py` (PreToolUse hook, fails closed)
and backed by the deny list in `.claude/settings.json`. If the hook blocks a
call, **do not look for a way around it**: report the block and what you were
trying to do.

| # | Rule | What it means in practice |
|---|------|---------------------------|
| **G1** | **Client data stays on the machine** | Client folders live outside every repository (`scripts/client.py init` refuses a folder inside git). Agents write only `requisitos/` of the active client. No network tools, no WebFetch/WebSearch, no MCP tools. CI fails on client folders, office documents outside `examples/`, valid CPF/CNPJ and real e-mail addresses. |
| **G2** | **The model sees only anonymised text** | `entrada/` (the original document), `privado/` (the anonymisation map) and `entrega/` (the report with real names restored) are sealed: no Read, Grep, Glob or shell command reaches them. `scripts/ingest.py` and `scripts/restore.py` are human-only. Agents work from `requisitos/`, and only on a `chunks.json` whose anonymisation the consultant approved. |
| **G3** | **The client authorises AI first** | `autorizacao.md` in the client folder, filled in by the consultant. `python scripts/client.py check-auth` must pass before any run. `client.py init/new/use` and `delivery.local.json` are the human's. |
| **G4** | **One client per run** | Only the active client's folder is reachable. Another client's folder, or the workspace root, is blocked. |
| **G5** | **Each engine with the least privilege** | Requirements never touches an org (every `sf`/`sfdx` is blocked here). Assessment only reads the org; Construction only validates (their own hooks). |
| **G6** | **Never production** | Every org passes a gate that refuses production (in the engines; the client sandbox alias gets a gate in M4). |
| **G7** | **A person decides** | The four decision points are human (`design.py approve`, `deliver.py choose`, `deliver.py deployed`, `deliver.py send`, all blocked for agents); so are commits, pushes, merges and deploys. git and gh are read-only for agents. |
| **G8** | **No invented features** | A design option or choice is a feature id from `catalog/features.yaml`, offered to that batch; `design.py check` refuses anything else. If nothing fits, the item goes to a person. |
| **G9** | **Cost under control** | A token budget per stage in `run-state.json`; the run stops and asks when a stage passes it. |

The shell is an allowlist: read-only file commands, read-only git and gh,
`python scripts/<name>.py` and `python -m pytest`. No other interpreter, no
`python -c`, no `cd`, no redirection, no links: arbitrary code could open a
sealed folder by a name the hook never sees. Paths are resolved through links
before they are checked.

Honest caveat: anonymised text is still sent to the Anthropic API. That is why
G3 comes first and the plan's data-retention terms are recorded per client.

Never print, store or commit credentials, and never paste client text, names
or org data into commits, PRs, issues or docs.

## Layout

```
.claude/hooks/guard_delivery.py   guardrail hook (tests: tests/test_guard.py)
.claude/settings.json             hook wiring + deny list
.claude/agents/                   req-extractor (Haiku), req-consolidator (Sonnet), solution-architect (Sonnet),
                                  solution-decider (Opus), solution-reviewer (Sonnet), client-reporter (Sonnet)
.claude/skills/extract/           /extract: the M2 conductor (docs/extraction.md)
.claude/skills/design/            /design: the M3 conductor (docs/design.md)
.claude/skills/delivery/          /delivery: the whole client, end to end (docs/delivery.md)
.claude/skills/<agent skills>/    extract-requirements, consolidate-requirements, map-to-salesforce,
                                  decide-tradeoffs, review-solution, write-client-report
catalog/features.yaml             the Salesforce features a design may use (G8), with sources
delivery/contracts.py             schema validation and the traceability chain
delivery/reader.py                docx, pdf (text or OCR), xlsx, md -> segments -> chunks
delivery/anonymize.py             patterns + client terms -> placeholders; review candidates; restore
delivery/state.py                 run-state.json: stage and cost
schemas/v1/                       the six contracts between engines (docs/contracts.md)
scripts/client.py                 client folders and the G3 gate (docs/setup.md)
scripts/ingest.py                 human only: read + anonymise, approve the review (docs/anonymisation.md)
scripts/restore.py                human only: real names back, into entrega/
scripts/extract.py                plan batches, check results, finalize, score (active client only)
scripts/design.py                 plan, check, merge, finalize, score; approve is human only (decision 1)
scripts/deliver.py                status, close, report-check; choose, deployed, send are human only (decisions 2-4)
scripts/engines.py                check the engines at their tags; set is human only
delivery/catalog.py, oa_rules.py  catalog slices and age; the rule types Org Assessment runs
scripts/validate_contracts.py     validate files, or --trace a whole client folder
scripts/check_no_client_data.py   G1 net, run in CI
examples/exemplo-biblioteca/      a fictitious client with every contract filled in
examples/documentos/              fictitious docx/pdf/xlsx/md and their terms list (M1 gate)
examples/avaliacao/               the evaluation set (M2 gate; grows in M5)
delivery.config.json              engine versions, starting model per agent, token budget
tests/                            pytest
```

## Commands

```bash
python -m pytest -q                                          # all tests
python scripts/client.py status                              # workspace, active client, G3
python scripts/client.py check-auth                          # G3 gate for the active client
python scripts/validate_contracts.py --trace examples/exemplo-biblioteca
python scripts/check_no_client_data.py                       # G1 net over tracked files
python scripts/extract.py status | plan | check | finalize | reconsolidate   # around /extract (active client)
python scripts/design.py plan | check | merge | finalize                     # around /design (active client)
```

Start a client end to end with `/delivery` (`.claude/skills/delivery/SKILL.md`); or
start an extraction with `/extract` (`.claude/skills/extract/SKILL.md`), then the design with
`/design` (`.claude/skills/design/SKILL.md`).

## Conventions

- **Talk to the human in the language they write in** (Carlos writes in
  Portuguese). Code, file contents, commit messages and docs stay in English;
  client folder names follow the design (`entrada`, `requisitos`, ...).
- Client names are code names (`acme`, not the company's name): they show up
  in paths and run-state.json.
- Contracts are versioned in `schemas/v1`. A breaking change is a new folder,
  never an edit that old files would fail.
- Windows: the hook reads stdin as UTF-8 bytes and compares paths NFC and
  case-insensitively (paths like `Área de Trabalho`).
- Carlos commits and pushes. A milestone is a branch, a PR and a merge.
