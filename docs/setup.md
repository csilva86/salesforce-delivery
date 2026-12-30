# Setup: workspace and a client

Client data lives in a workspace folder **outside every repository**, one
folder per client. These steps are the consultant's; the hook blocks agents
from running `init`, `new` and `use` (G3).

## 1. Install

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## 2. Choose the workspace (once)

Create a folder that is not inside any git repository **and not inside a
folder synced to the cloud** (OneDrive, Google Drive, Dropbox): a synced
folder sends the client's documents to that provider. On Windows, the
Desktop and Documents are often synced by OneDrive; a folder such as
`C:\Users\<you>\Clientes` is not. `init` refuses a git repository but cannot
tell whether a folder is synced, so this choice is yours. Then:

```powershell
python scripts/client.py init "C:\Users\<you>\Clientes"
```

`init` refuses a folder inside a git repository or inside this one. The path
is saved in `delivery.local.json`, which git ignores.

## 3. Create a client

Use a code name, never the company's name:

```powershell
python scripts/client.py new acme
```

It creates:

```
acme/
  autorizacao.md      G3: filled in by the consultant
  entrada/            the original document (sealed for agents)
  privado/            the anonymisation map (sealed for agents)
  requisitos/         chunks, requirements, design, requirements.yaml (agents work here)
  avaliacao/          Org Assessment snapshots, reports and gaps.json
  construcao/         the client's private repository for the pipeline (M4)
  entrega/            the final report with real names restored (sealed for agents)
  run-state.json      stage, decisions and cost of the run
```

## 4. Authorise (G3)

Open `acme/autorizacao.md` and fill in every field: the contract allows AI
processing, the clause, who authorised it, the date, the API plan, and that
its data-retention terms were recorded. Then:

```powershell
python scripts/client.py check-auth acme
```

It prints what is still missing, and exits 1 until everything is filled in.

## 5. Make it the active client

```powershell
python scripts/client.py use acme
python scripts/client.py status
```

Only the active client's folder is reachable by agents (G4). Switching
clients is a new `use`.

## 6. Read and anonymise the document

Put the document in `acme/entrada/` and the client's names in
`acme/privado/termos.txt`, then follow [anonymisation.md](anonymisation.md):

```powershell
python scripts/ingest.py read acme
python scripts/ingest.py approve acme --by "<your name>"
```

## 7. OCR for scanned pdfs (once, only if a client sends one)

A pdf page without a text layer is read by Tesseract on this machine. Install
it and the Portuguese language data, in a PowerShell **run as administrator**:

```powershell
winget install -e --id UB-Mannheim.TesseractOCR
Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_fast/raw/main/por.traineddata" `
  -OutFile "C:\Program Files\Tesseract-OCR\tessdata\por.traineddata"
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

The last command must list `eng` and `por`. The product finds Tesseract in
`C:\Program Files\Tesseract-OCR`, on PATH, or wherever `DELIVERY_TESSERACT`
points. Without it, a scanned pdf is refused with this same instruction, and
the OCR tests are skipped.
