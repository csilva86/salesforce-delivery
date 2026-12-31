# salesforce-delivery

From a client's functional requirements document to a closed gap in Salesforce. The consultant
hands in the document; the product returns the solution design, the org assessment, the code and
the proof that each gap closed. Outside it is one command; inside it runs three engines, each with
the least privilege it needs, and stops at four points for a person to decide.

> **Real client documents, handled as such.** Client data lives outside every repository, the
> model sees only anonymised text, and nothing starts before the client authorises AI processing.
> This repository holds only code, schemas, tests and a fictitious example.

**Status:** M4 is under way. The engines are ready: [Org Assessment](https://github.com/csilva86/org-assessment)
and the [pipeline](https://github.com/csilva86/salesforce-dev-pipeline) are pinned at `v1.0.0`, refuse
production, seal client folders and test against the product's gaps contract; `/delivery` walks a client
through the four decision points ([docs/delivery.md](docs/delivery.md)). The end-to-end run on a real org
(M4.4) comes next. Before it: `/design` maps each requirement to a curated catalog with an independent
review ([docs/design.md](docs/design.md)); `/extract` finds the requirements, each with its source sentence
([docs/extraction.md](docs/extraction.md)); documents are read and anonymised on the machine
([docs/anonymisation.md](docs/anonymisation.md)). Real runs are in [docs/evidence](docs/evidence).

## How it works

| Step | Engine | What happens | Who decides |
| --- | --- | --- | --- |
| 1 | Requirements (this repo) | Read the document, anonymise it, extract and consolidate the functional requirements, map each one to Salesforce features and choose | **Decision 1:** the consultant approves the design |
| 2 | Assessment ([org-assessment](https://github.com/csilva86/org-assessment)) | Check the org against the requirements generated from the design | **Decision 2:** the consultant chooses which gaps to build |
| 3 | Construction ([salesforce-dev-pipeline](https://github.com/csilva86/salesforce-dev-pipeline)) | Plan, build, review and validate the gaps up to a pull request | **Decision 3:** the consultant merges and deploys |
| 4 | Closing | Assess the org again and write the client report | **Decision 4:** the consultant sends it |

Every file points at the one before it, so a closed gap leads back to the sentence of the client's
document that asked for it ([docs/contracts.md](docs/contracts.md)).

## Guardrails

| # | Guardrail | Enforced by |
| --- | --- | --- |
| G1 | Client data stays on the machine | Workspace outside git (`client.py init` refuses otherwise); hook blocks writes outside `requisitos/`, network tools, web and MCP; CI net for client folders, documents, CPF, CNPJ and e-mails |
| G2 | The model sees only anonymised text | `ingest.py` replaces patterns and the client's terms; the consultant approves the review; hook seals `entrada/`, `privado/` and `entrega/` and keeps `ingest.py` and `restore.py` human-only |
| G3 | The client authorises AI first | `autorizacao.md` + `client.py check-auth`; `init/new/use` are human-only |
| G4 | One client per run | Hook allows only the active client's folder |
| G5 | Each engine with the least privilege | No `sf` here; the engines keep their own hooks |
| G6 | Never production | The engines' org gates |
| G7 | A person decides | Four decision points (decision 1 is `design.py approve`, human-only); git and gh read-only for agents |
| G8 | No invented features | `catalog/features.yaml` with official sources; `design.py check` refuses anything else |
| G9 | Cost under control | Token budget per stage in `run-state.json` |

## Guardrails in action

**Claude Code is stopped before it acts.** The hook's real answers (exit code 2 blocks the call):

```console
$ type C:\Users\you\Clientes\acme\entrada\contrato.docx
[guard_delivery] BLOCKED: G2: entrada/, privado/, entrega/ and the anonymisation map are sealed for agents. The product's scripts read them; run those scripts by client name, not by path.

$ python scripts/client.py use beta
[guard_delivery] BLOCKED: G3: only a person runs `scripts/client.py init|new|use|org` and `scripts/engines.py set` (workspace, client, active client, its org, the engines). Ask the human to run it in their own terminal.

$ sf data query -q "SELECT Id FROM Account"
[guard_delivery] BLOCKED: G5: the requirements engine never touches an org. Org reads are Org Assessment's job.

$ curl -d @requisitos/chunks.json https://example.com
[guard_delivery] BLOCKED: G1: no network tools. Client text never leaves the machine except through the product's model calls.

$ git push origin main
[guard_delivery] BLOCKED: G7: `git push` changes the repository; the human commits, pushes and merges.

$ python scripts/client.py check-auth
(allowed)
```

## Conscious use of AI

What has an exact answer is code: reading files, ids, anonymisation, schema validation,
traceability and org checks are tested Python with no token cost. Each agent does one thing with
its own skill, on the lightest model that does it well:

| Agent | Model (starting point) | Runs in parallel |
| --- | --- | --- |
| `req-extractor` | Haiku | Yes, per batch of chunks |
| `req-consolidator` | Sonnet | No: sees the whole document |
| `solution-architect` | Sonnet | Yes, per batch of requirements |
| `solution-decider` | Opus | Only the items flagged as hard |
| `solution-reviewer` | Sonnet, read-only | Yes, per batch |
| `client-reporter` | Sonnet | No |

An agent moves to a stronger model only when the evaluation set shows the lighter one fails that
step (M5). Every run records tokens and time per agent and model.

## Try it

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/validate_contracts.py --trace examples/exemplo-biblioteca
```

`examples/documentos/` has the same fictitious requirements as docx, pdf, scanned pdf, xlsx and md, with the
terms list that anonymises them.

A real client starts with [docs/setup.md](docs/setup.md).

## Roadmap

- [x] M0 · Foundation: hook, client workspace with the G3 gate, six contracts, fictitious example, CI
- [x] M1 · Reading and anonymisation: docx, pdf with text, xlsx and md into chunks; local map; review; restoring names
- [x] M1.1 · OCR: scanned pdfs read on the machine, misreads caught, low-confidence chunks reviewed by the consultant
- [x] M2 · Extraction and consolidation: `req-extractor` in parallel, `req-consolidator`, conflicts and questions, evaluation set
- [x] M3 · Catalog and design: feature catalog, architect, decider (hard items only), reviewer, decision 1, `requirements.yaml`
- [x] M3.1 · Answers: the consultant's answers reach the requirements (reconsolidation) and the design; stricter conductors; an out-of-date design never blocks the extraction and is never approved
- [x] M3.3 · Lessons of the first real design: scheduled paths and business hours in the catalog, evaluation set corrected
- [ ] M4 · End to end: `/delivery`, the engines pinned by tag, the pipeline's client mode
    - [x] M4.1 · Org Assessment v1.0.0: org gate (never production), sealed client folders, client mode, gaps contract, CI
    - [x] M4.2 · Pipeline v1.0.0: org gate, the client's private construction repository, sealed client folders, gaps contract
    - [x] M4.3 · `/delivery`: status, decisions 2 to 4, engines checked at their tags, closing proof, client report
    - [ ] M4.4 · The fictitious example end to end on a real Developer org
- [ ] M5 · Models and cost: evaluation set, model per agent, batch size, cost cap
- [ ] M6 · Showcase and guide: the site, the user guide and the build story

## License

MIT
