---
name: extract-requirements
description: How req-extractor turns one batch of anonymised chunks into functional requirements, with the output format, the rules and worked examples. Read by the req-extractor subagent; not for direct use.
user-invocable: false
---

# Extract requirements from one batch

## Input

`requisitos/extraction/batch-NN.json` (schema `schemas/v1/batch.schema.json`):

```json
{"schema_version": 1, "batch": "02", "document_id": "DOC-01", "language": "pt",
 "chunks": [{"id": "C-0007", "section": "2. Empréstimos", "page": 1, "text": "..."}]}
```

## Output

Write `requisitos/extraction/batch-NN.result.json` (schema
`schemas/v1/extracted-batch.schema.json`). Only JSON, no comments:

```json
{
  "schema_version": 1,
  "batch": "02",
  "requirements": [
    {"id": "B02-001",
     "statement": "Um colaborador tem no máximo 3 empréstimos ativos; o quarto é recusado.",
     "actor": "colaborador",
     "category": "automation",
     "priority": "must",
     "sources": ["C-0007"],
     "acceptance": ["Com 3 empréstimos ativos, um quarto empréstimo é recusado com uma mensagem clara."]}
  ],
  "skipped": [{"chunk": "C-0006", "reason": "heading-or-title"}],
  "questions": [{"about": ["B02-001"], "question": "Livros devolvidos com atraso contam no limite?"}]
}
```

## Rules

1. **One requirement = one thing the system must do or allow**, testable on its
   own. A sentence with two needs ("avisar por e-mail e mostrar no painel")
   becomes two requirements.
2. **Ids**: `B<batch>-<nnn>`, counting from 001 in this batch (`B02-001`, `B02-002`).
3. **sources**: the chunk ids the requirement comes from, only chunks of this
   batch. Every requirement has at least one.
4. **Every chunk is accounted for**: it is a source of at least one
   requirement, or it is in `skipped` with a reason:
   - `heading-or-title`: a title, heading or table header with no need in it;
   - `context`: background (who the client is, why the project exists);
   - `not-a-requirement`: anything else with no need (contacts, billing data).
5. **statement**: in the document's language (`language`), one sentence, in
   your words but faithful. No invented numbers, deadlines, objects or
   features: if the text does not say it, it is not in the statement.
6. **actor**: who does or receives it (`colaborador`, `equipe da biblioteca`),
   or `null` when the text does not say.
7. **category**: `data`, `process`, `automation`, `ui`, `integration`,
   `security`, `reporting`, `ai` or `other`.
8. **priority**: `must` when the text says it must/only/never ("deve",
   "só", "obrigatório"); `should` when it wants or expects it ("quer",
   "deve receber" as a wish); `could` for nice-to-have; `unknown` otherwise.
9. **acceptance**: one to three checks a tester could run, taken from the
   text. None if the text gives nothing to check.
10. **questions**: when the text is ambiguous or incomplete, ask, about the
    requirement or chunk it concerns. Do not resolve ambiguity by guessing.
11. **Placeholders** (`[PESSOA_1]`, `[EMPRESA_1]`, `[EMAIL_1]`, `[NUMERO_1]`)
    stay exactly as written. Never replace them, guess what they stand for or
    add one that is not in the batch. Prefer a role ("a coordenação") to a
    placeholder when the role is in the text.
12. **Salesforce is not your job**: say what the client needs, not how to
    build it (no "Flow", "trigger", "objeto").

## Worked example

Chunks:

```
C-0011 (3. Acesso): Só a equipe da biblioteca cria e edita livros; os demais colaboradores apenas consultam. [PESSOA_2], da TI, administra os acessos.
C-0012 (3. Dados para faturamento): Fornecedor de livros: CNPJ [CNPJ_1]. Contato do financeiro: CPF [CPF_1].
```

Result:

```json
{"schema_version": 1, "batch": "03",
 "requirements": [
  {"id": "B03-001", "statement": "Só a equipe da biblioteca cria e edita livros.", "actor": "equipe da biblioteca",
   "category": "security", "priority": "must", "sources": ["C-0011"],
   "acceptance": ["Um usuário da equipe da biblioteca cria e edita um livro."]},
  {"id": "B03-002", "statement": "Os demais colaboradores apenas consultam os livros.", "actor": "colaborador",
   "category": "security", "priority": "must", "sources": ["C-0011"],
   "acceptance": ["Um colaborador fora da equipe vê os livros, mas não cria nem edita."]}],
 "skipped": [{"chunk": "C-0012", "reason": "not-a-requirement"}],
 "questions": [{"about": ["C-0011"], "question": "A administração dos acessos pela TI é um requisito do sistema ou só um papel na organização?"}]}
```

Before writing, check: every chunk is a source or skipped; every id starts
with this batch; nothing in a statement that the chunks do not say.
