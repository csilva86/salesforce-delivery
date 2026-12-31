# End to end: `/delivery` (M4)

`/delivery` takes the active client from the requirements document to the
closed gap. It says where the client stands, runs the steps of this
repository, and hands over to the two engines, each in its own repository
with its own agents and hooks (G5). It stops at the four decision points; each
one is a command only the consultant runs (the hook blocks them for agents).

| # | Decision | Command (consultant's terminal) | What it records |
| --- | --- | --- | --- |
| 1 | The solution design | `python scripts/design.py approve --by "<name>"` | `solution-design.json` approved, `requirements.yaml` written |
| 2 | The gaps to build | `python scripts/deliver.py choose <CHECK_ID>... --by "<name>"` | `avaliacao/gaps.json` (that assessment), the chosen ids |
| 3 | Code merged and deployed | `python scripts/deliver.py deployed --by "<name>"` | who and when |
| 4 | The report goes to the client | `python scripts/deliver.py send --by "<name>"` | the report checked, the names restored |

## The flow

```
/extract, /design ............................. this repository (decision 1)
/run-assessment <client>/requisitos/requirements.yaml <alias>
                                                Org Assessment checkout, at its tag
deliver.py choose ............................. decision 2
client_repo.py init <client>/construcao ....... pipeline repository, at its tag (once per client)
/develop <client>/avaliacao/gaps.json ......... the client's private construction repository
review, merge, deploy; deliver.py deployed .... decision 3
/run-assessment again; deliver.py close ....... the chosen gaps must come back as met
client-reporter; deliver.py report-check ...... this repository
restore.py; deliver.py send ................... decision 4
```

`python scripts/deliver.py status` prints the stage and the exact next
command at any point; `/delivery` starts from it.

## Setup, once

The engines are pinned by tag in `delivery.config.json` (`v1.0.0` for both).

**Org Assessment** runs from its own checkout at that tag, apart from the
folder where it is developed:

```powershell
git clone --branch v1.0.0 https://github.com/csilva86/org-assessment C:\Users\<you>\Motores\org-assessment
python scripts/engines.py set org-assessment C:\Users\<you>\Motores\org-assessment
python scripts/engines.py check
```

`engines.py check` refuses a checkout that is not at the tag, has local
changes, comes from another repository, misses the files the product relies
on (the org gate, the client-folder hook, the gaps contract), or whose gaps
contract differs from `schemas/v1/gaps.schema.json`.

**The pipeline** runs in each client's private construction repository. The
consultant makes it once per client, in the pipeline repository checked out at
its tag (see its `docs/client-mode.md`):

```powershell
git checkout v1.0.0
python scripts/client_repo.py init C:\Users\<you>\Clientes\<client>\construcao --alias <org alias>
```

`engines.py check` then confirms the construction repository came from the
declared tag.

**The client's org** — a sandbox (or, for the fictitious example, a
Developer Edition): `python scripts/client.py org <alias>`. Both engines read
the Organization record before touching it and refuse production.

## Closing

After decision 3, the consultant runs the assessment again. `deliver.py
close` takes the first assessment newer than the one of decision 2 and checks
each chosen gap: met (it is gone), still open, or not assessed. Only when every
chosen gap is met does it write `requisitos/closure.json` and
`requisitos/report-input.json` (anonymised: requirements, choices, before and
after) and move to decision 4. An older assessment never counts as the proof.

`client-reporter` (Sonnet) writes `requisitos/relatorio-cliente.md` from
`report-input.json` only. `report-check` refuses a report that misses a
requirement or a chosen gap, or brings a placeholder that is not in the
document. The consultant reviews it, puts the real names back with
`restore.py` (into `entrega/`) and sends it.
