# Solution design (M3)

`/design` turns the final functional requirements of the active client into
`solution-design.json`: for each requirement, the technical requirement, the
Salesforce options from the catalog, the choice and why, licenses, limits and
how Org Assessment will check the org. It stops at **decision 1**: the
consultant approves, and approval writes `requirements.yaml` for Org
Assessment.

```
functional-requirements.json ──plan──▶ arch-01.json … arch-NN.json (+ the catalog slice each needs)
    solution-architect (Sonnet), one per batch, in parallel ──check──▶ decide.json (hard items only)
    solution-decider (Opus), once, only if there are hard items ──merge──▶ solution-design.json (draft)
    solution-reviewer (Sonnet), one per review batch, in parallel ──finalize──▶ decision 1
    the consultant: design.py approve ──▶ solution-design.json (approved) + requirements.yaml
```

## Who does what

| Step | Done by | Model | Why |
| --- | --- | --- | --- |
| Batches with their catalog slice | `design.py plan` | none | exact |
| Technical requirement, options, choice, checks | `solution-architect` | Sonnet | writing and analysis, in parallel |
| Catalog, rules, conflicts, legacy, placeholders | `design.py check` | none | exact |
| Ties, conflicts, open questions, license and limit dependencies | `solution-decider` | Opus | hard trade-offs, **only the flagged items** |
| Independent review | `solution-reviewer` | Sonnet, writes only its review | a second look, in parallel |
| Decision 1 | the consultant (`design.py approve`) | none | human (G7) |

The decider sees only the items flagged as hard, with their requirements,
conflicts, questions and the catalog entries of their options. When nothing
is hard, Opus is not called at all.

The architect and the decider also receive the consultant's answers about
their requirements (`answered_questions`): a deadline, a volume or a yes are
facts the design uses. If the design misses something an answer asked for,
the path is `/extract` (reconsolidation), then `/design` again; the conductor
never edits the requirements or the design.

## The catalog (G8)

`catalog/features.yaml` lists the only features a design may use: 38 entries
across the platform (data model, Flow, Apex, LWC, security, reports,
integration), Sales Cloud, Service Cloud, Experience Cloud, B2B Commerce and
Agentforce. Visualforce and Aura are marked `legacy`: chosen only to keep what
the client has, and always left to a person.

Each entry says what it solves, which requirement categories it serves, the
license it needs, when not to use it, limits worth knowing, and its official
source on help.salesforce.com or developer.salesforce.com. `reviewed_on` is
the date a person last checked the entry against that source. **All entries
start unreviewed (`null`)**: the links and texts were written from knowledge,
not fetched, so `finalize` lists every unreviewed or year-old entry a design
uses until Carlos checks it and sets the date.

Each architect gets only the slice of the catalog that serves its batch's
categories (minimal context, and the catalog at the start of the prompt for
caching).

## What the scripts refuse

`check` (architect):

- an option that is not in the catalog (**G8**) or not offered for that batch;
- a choice that is not one of the options;
- a legacy choice without `needs_human_decision`;
- a requirement in a conflict, or with an open question, that is neither
  flagged as hard nor left to a person;
- a `how: code` check with a rule Org Assessment cannot run (its 7 rule types
  and their parameters, `delivery/oa_rules.py`);
- a placeholder that is not in the requirement; a missing or repeated item.

`merge` (decider): a decision outside the item's options, a missing decision,
a decision for an item that was not hard, no choice without a person.

`finalize` (reviewer): every item reviewed once; findings are listed.

`approve` (consultant): the design covers exactly the current requirements
(a design written before a reconsolidation is out of date: `/design` again);
every item has a choice from the catalog and among its
options; nothing still waits for a person; every item approved by the
reviewer, or decided by the consultant (`decided_by: consultant`), which
overrides the findings and keeps them on record. Then `requirements.yaml` is
written: one rule per requirement with checks (`BR-004` ← `FR-004`), its
`origin`, `status: approved` with the same approver and date. Decision 1
covers the design and its checks, so Org Assessment can run them.

## The gate

`examples/avaliacao/desenho-esperado.json` lists, for each need of the
fictitious document, the features a sound design may choose.

```powershell
python scripts/client.py use exemplo
claude          # in this repository, then: /design
python scripts/design.py approve --by "<your name>"
python scripts/design.py score --expected examples/avaliacao/desenho-esperado.json
```

`tests/test_design.py` runs the whole path with stand-in agents: a correct
architect, decider and reviewer reach `requirements.yaml` and 4/4 accepted
choices; each kind of faulty output is caught.
