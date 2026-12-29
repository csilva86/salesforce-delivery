# Reading and anonymisation (M1)

The model only ever sees anonymised text (G2). The consultant reads the
document, reviews what is left, and approves it before extraction (M2) starts.

## The flow

```powershell
# the document goes in entrada/, the client's terms in privado/termos.txt
python scripts/ingest.py read acme
# review privado/revisao.md; fix termos.txt or ignorar.txt; read again until it is empty
python scripts/ingest.py approve acme --by "Carlos"
```

`read` stops unless `check-auth` passes (G3). It writes:

| File | Who can read it | What it holds |
| --- | --- | --- |
| `requisitos/chunks.json` | agents | Anonymised chunks with id, section, page or sheet and row; `anonymization.status: pending-review` |
| `privado/mapa.json` | scripts only | Placeholder → original, such as `[PESSOA_1]` → the person's name |
| `privado/revisao.md` | the consultant | Words that still look like names, with up to three contexts each |

`approve` refuses while any word from the review is open. Each one goes either
to `termos.txt` (it is the client's: `read` again) or to `ignorar.txt` (it is
safe). Only then does `chunks.json` turn `approved` and the run move to
`extract`. A second `read` after approval needs `--force` and clears it.

`python scripts/restore.py acme <file>` puts the real names back into a file
of `requisitos/` and writes it to `entrega/`, which agents cannot read.

`ingest.py` and `restore.py` are human-only: the hook blocks them for agents,
because they open the original document, the map and the real names.

## What is replaced

1. **Patterns**: URLs and bare domains (public ones such as salesforce.com
   stay), e-mails, CPF and CNPJ (any number of that shape, valid check digits
   or not) and Brazilian phone numbers.
2. **Client terms** from `privado/termos.txt`, one per line:

   ```
   pessoa: Ana Souza
   empresa: Editora Aurora
   produto: Projeto Fênix
   local: Ribeirão Preto
   outro: XPTO
   ```

   Matching ignores case and accents. A person's first and last names are
   also replaced on their own when written with a capital ("Ana aprova"),
   but not as ordinary words ("a cor rosa" stays for `pessoa: Rosa Lins`).

The same original always gets the same placeholder, in every chunk.

## Formats

| Format | Chunks | Where a chunk points |
| --- | --- | --- |
| docx | one per paragraph; one per table row (`Header: value; ...`) | the last heading (section); table row |
| pdf with text | one per paragraph | page; a short numbered line starts a section |
| pdf scanned (OCR) | one per OCR paragraph | page; confidence |
| xlsx | one per row, with the first row as headers | sheet and row |
| md | one per paragraph | the last `#` heading |

A chunk longer than 1,200 characters is split by sentence.

## Scanned pdfs (M1.1)

A pdf page with no text layer goes through OCR on this machine: Tesseract,
Portuguese and English ([setup.md](setup.md), step 7). The page is rendered at
300 dpi in memory and passed to Tesseract on stdin, so no image of the client's
document is written to disk. A document with scanned pages has format
`pdf-ocr`, and each chunk read by OCR carries its `ocr_confidence` (0 to 1).

OCR misreads characters, and a misread name escapes an exact match. On OCR
text the anonymiser also:

- catches e-mails whose `@` was read as `O` or `©`, and number-shaped tokens
  with letters in them (`123.456.78g-00`) as `[NUMERO_n]`;
- matches a person's first and last names in any case (`mariana.teixeira`);
- replaces a word one letter off a client term (two letters for words of nine
  or more): `Te1xeira`, `Rafaei`, `Pinheir0`.

Chunks below 80% confidence are listed in `revisao.md`. `approve` then needs
`--ocr-reviewed`: you compared each of them with the original. A page that
gives no text at all stops the reading.

## Known limits

- Names have no shape: the list and the review are the protection. A name
  written in lower case is not flagged by the review.
- A replaced first or last name restores to the full name in `entrega/`.
- docx headers, footers, comments and document properties are not read, so
  they never reach the model; neither does anything else outside the body.
- The review flags capitalised and all-caps words that are not common
  vocabulary, and long numbers. A common word used as a name (a company called
  "Aviso") is not flagged: put it in `termos.txt`.

The fictitious documents in `examples/documentos/` (built by
`build_examples.py`) are the gate: for docx, pdf, scanned pdf, xlsx and md, no name, e-mail,
phone, CPF or CNPJ reaches `chunks.json`, and `restore.py` brings back every
original (`tests/test_ingest.py`).
