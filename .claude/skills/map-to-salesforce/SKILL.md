---
name: map-to-salesforce
description: How solution-architect maps one batch of functional requirements to Salesforce features from the catalog - technical requirement, options, choice or flag, Org Assessment checks - with the output format and a worked example. Read by the solution-architect subagent; not for direct use.
user-invocable: false
---

# Map requirements to Salesforce features

## Input: `requisitos/design/arch-NN.json`

- `requirements`: the functional requirements of this batch (`FR-…`), with
  category, priority, sources and acceptance.
- `related_requirements`, `conflicts`, `open_questions`: what touches them.
- `answered_questions`: the consultant's answers about these requirements.
  They are facts for the design (a deadline, a volume, a yes): use them, and
  say in the rationale when an answer decided the choice.
- `catalog`: the **only** features you may use, already cut to the
  categories of this batch. Each has `id`, what it `solves`, `not_for`,
  `license`, `limits` and `legacy`.

## Output: `requisitos/design/arch-NN.result.json`

Schema `schemas/v1/design-result.schema.json`, only JSON:

```json
{"schema_version": 1, "batch": "01", "items": [
  {"requirement_id": "FR-001",
   "technical_requirement": "Antes de inserir um empréstimo, contar os empréstimos ativos do colaborador e recusar acima de 3, em lote.",
   "options": [
     {"feature": "platform.apex.trigger", "fit": "good", "pros": ["Conta em lote com uma consulta"], "cons": ["Exige desenvolvedor e testes"]},
     {"feature": "platform.flow.record-triggered", "fit": "partial", "pros": ["Sem código"], "cons": ["Contagem em carga em lote é frágil"]}],
   "choice": "platform.apex.trigger",
   "rationale": "A regra precisa valer em cargas em lote; o trigger conta com uma consulta agregada.",
   "licenses": [], "limits": ["Consultas por transação"],
   "needs_human_decision": false, "decided_by": "architect",
   "checks": [
     {"area": "objects-config", "what": "O objeto de empréstimo existe na org.", "how": "judgement", "severity": "high",
      "notes": "O nome da API do objeto é definido na construção."}]}
]}
```

## Rules

1. **One item per requirement of the batch**, none for related requirements.
2. **technical_requirement**: what Salesforce must do, in the document's
   language, concrete enough to build and test: object, event, condition,
   result. No new business rules.
3. **options**: one to three features **from the batch's `catalog` only**
   (G8; `design.py check` refuses anything else). For each: `fit` (good,
   partial, poor), real pros and cons for *this* requirement. Prefer what
   needs no code (validation rule, formula, flow, standard feature) when it
   fully fits; choose code when the declarative option is fragile (bulk
   counting, complex logic). If nothing in the catalog fits, give the closest
   option with `fit: poor`, `choice: null` and `needs_human_decision: true`,
   and say so in the rationale.
4. **choice**: one of the options, or `null`.
5. **Flag as hard** (`"hard": {"reason": ..., "note": ...}`) instead of
   choosing alone when:
   - `tie`: two options fit equally and the choice changes cost or maintenance;
   - `conflict`: the requirement is in a conflict (**always**);
   - `open-question`: an open question changes the answer (**always** when
     the requirement has one);
   - `license`: the best option needs a license the document does not confirm;
   - `limit`: volume or limits could break the best option.
   You may still give your best choice; the decider confirms or changes it.
6. **Legacy** (`legacy: true`, Visualforce, Aura): only to keep what the
   client already has, and then `needs_human_decision: true`.
7. **licenses** and **limits**: only those that matter for this choice,
   from the catalog entry.
8. **checks**: how Org Assessment will verify the org for this requirement,
   one to three. `how: code` only with a rule type it runs, with every
   parameter:

   | type | parameters |
   | --- | --- |
   | `objects_exist` | `objects: [Api_Name__c]` |
   | `picklist_values` | `object`, `field`, `values: [...]` (optional `match`, `compare`, `ordered`) |
   | `licenses_available` | `licenses: [...]`, `min_available: 10` |
   | `object_access` | `permission_sets: [...]`, `object`, `access: [read, create, edit, delete, view_all, modify_all]` |
   | `system_permissions_absent` | `permission_sets: [...]`, `permissions: [...]` |
   | `no_legacy_automation` | `object` |
   | `limit_usage_below` | `limit`, `max_percent` |

   Otherwise `how: judgement` with a clear `what` (the consultant checks it).
   Who holds a permission set, whether a flow or a dashboard exists and what
   a page shows have no rule: they are `judgement` checks.
   `area`: `licenses-users`, `permissions`, `objects-config`, `automations` or
   `limits`. API names you propose are proposals: say so in `notes`.
9. **Placeholders** stay exactly as written; never add one.
10. **decided_by** is always `architect`.

Before writing: one item per requirement; every option in the batch catalog;
conflicts and open questions flagged; no legacy choice without a person.
