# Extraction and consolidation (M2)

`/extract` turns the approved, anonymised `chunks.json` of the active client
into `functional-requirements.json`: every requirement with the sentences it
comes from, the conflicts between them and the questions for the consultant.

```
chunks.json ──plan──▶ batch-01.json … batch-NN.json
                         │ req-extractor (Haiku), one per batch, in parallel
                         ▼
                      batch-01.result.json … ──check──▶ req-consolidator (Sonnet), once
                                                            ▼
                                     functional-requirements.json ──finalize──▶ stage: design
```

## Who does what

| Step | Done by | Model | Why this model |
| --- | --- | --- | --- |
| `extract.py plan` | script | none | splitting into batches has an exact answer |
| Extract one batch | `req-extractor` | Haiku | short, repetitive reading, many in parallel |
| `extract.py check` | script | none | schema, ids, sources, coverage, placeholders |
| Consolidate | `req-consolidator` | Sonnet | sees the whole document: duplicates, conflicts, questions |
| `extract.py finalize` | script | none | every extractor item accounted for, sources kept |
| Conduct | the main session (`/extract` skill) | the consultant's | reads only script output and one-line answers |

Each extractor gets one batch and nothing else (minimal context). Batches
are consecutive chunks, at most 12 chunks or 6,000 characters, and a new one
starts at a section change once a batch is half full. M5 measures the batch
size against cost.

## What the scripts refuse

`plan` refuses until the anonymisation is approved (G2) and the client is
authorised (G3). It works only on the active client (G4): no argument names a
client, so an agent cannot point it elsewhere.

`check`, per batch:

- the result follows `extracted-batch.schema.json` and its ids start with the batch (`B02-…`);
- every source is a chunk of that batch;
- **every chunk is either a source or skipped with a reason** (heading or
  title, context, not a requirement): nothing is dropped silently;
- no placeholder appears that the batch does not contain (no invented names).

A failing batch goes back to a new extractor once, with the findings; if it
fails again, the run stops for the consultant.

`finalize`:

- `functional-requirements.json` follows its schema and the chain to `chunks.json`;
- **every extractor requirement is merged into exactly one requirement or dropped with a reason**;
- a merged requirement keeps all the sources of what it merged;
- no placeholder that is not in the document.

Then the run moves to `design`. The consultant answers the questions and
resolves the conflicts in the file before M3.

## The gate: the evaluation set

`examples/avaliacao/extracao-esperada.json` lists the requirements a correct
extraction finds in the fictitious documents of `examples/documentos`, each
with the sentence it comes from. `extract.py score` counts one as found when
a requirement cites that sentence's chunk and says what is expected. M5 grows
this set and uses it to choose each agent's model.

To run the gate on your machine:

```powershell
python scripts/client.py new exemplo
# fill exemplo/autorizacao.md; copy examples/documentos/requisitos.docx to exemplo/entrada/
# and examples/documentos/termos.txt to exemplo/privado/
python scripts/ingest.py read exemplo
python scripts/ingest.py approve exemplo --by "<your name>"
python scripts/client.py use exemplo
claude          # in this repository, then: /extract
python scripts/extract.py score --expected examples/avaliacao/extracao-esperada.json
```

The automated tests (`tests/test_extract.py`) run the same path with
stand-in agents: a correct one passes, and each kind of faulty output (a
foreign source, a dropped chunk, an invented placeholder, a lost source, an
unaccounted item) is caught.

## Answers and reconsolidation (M3.1)

The questions in `functional-requirements.json` are the consultant's. They
answer them in the `answer` field, in their own editor, writing names as the
placeholders of the text (`[PESSOA_1]`) or as roles. Then `/extract` again:

1. `extract.py status` sees answered questions not applied yet;
2. `extract.py reconsolidate` refuses an answer that contains a client name
   (from `privado/termos.txt`), an e-mail, a document number or a phone (G2;
   it prints only the question id), keeps a copy of the current file and hands
   over to `req-consolidator` in reconsolidation mode;
3. the consolidator applies the answers: it refines requirements in place,
   adds requirements born of an answer (`from_answers`, sources = what the
   question was about) and marks each answer `applied_to`;
4. `finalize` checks that every requirement id survived, no answer was
   changed, every answer was applied and every new requirement points at its
   answer and its sources.

A design written before the reconsolidation does not block it: the
extraction's `finalize` checks the chain only up to the requirements, and the
old design is replaced by the next `/design`, which `approve` requires.

Until the answers are applied, `/design` does not start (`design.py plan`
runs `finalize`). The design then receives the answers as facts
(`answered_questions` in each batch).

The conductor never reads the requirements or offers to write one: a new or
changed requirement comes only through an answer and the consolidator.
