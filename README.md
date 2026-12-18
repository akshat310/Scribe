# Scribe — handwritten document intelligence

Upload a photo, scan or PDF of a page of handwritten records (a register, a
ledger, a form). Scribe cleans the image, finds the table on its own — no
templates — reads every cell with a two-tier OCR cascade, lets you check and
correct the result in the browser, and downloads it as **CSV, Excel or PDF**.

```
upload ──► preprocess ──► find table ──► PaddleOCR (whole page)
                                            │
                                            ▼
                     cells Paddle was unsure about ──► TrOCR (fine-tuned, ONNX)
                                            │
                                            ▼
                              review & edit in browser ──► CSV / XLSX / PDF
```

## Models (already trained — nothing to train)

| Tier | Model | Role |
|---|---|---|
| 1 | **PaddleOCR** PP-OCRv6 (downloaded automatically on first run) | Text detection over the whole page + fast first reading of every box |
| 2 | **TrOCR** fine-tuned on register handwriting, exported to ONNX (`models/onnx/`) | Re-reads any cell Paddle scored below 80 % or missed entirely although it has ink |

The ONNX export means torch is **not** needed at runtime; ONNX Runtime uses
CUDA if it is available and falls back to CPU.

`models/onnx/` must contain `encoder_model.onnx`, `decoder_model.onnx` (+ their
`.data` files) and the tokenizer/processor JSON. On this machine it is a
directory junction to the export in the original training project; on another
machine copy the folder or point `SCRIBE_TROCR_ONNX_DIR` at it.

## Run it

```powershell
# backend (Python 3.11)
cd backend
python -m venv .venv ; .\.venv\Scripts\activate
pip install -r requirements.txt

# frontend (builds into frontend/dist, which the API serves)
cd ..\frontend
npm install
npm run build

# start — one process serves API + UI
cd ..
.\run.ps1            # or: sh run.sh
```

Open <http://localhost:8000>. Both models load in the background at start-up
(~30–60 s the first time); the `/api/health` endpoint shows when they are ready.

For frontend development with hot reload run `npm run dev` in `frontend/`
(port 5173, proxies `/api` to 8000).

## Deploy on Render

The repo has a `Dockerfile` and a `render.yaml` blueprint. One container
serves the API and the built UI.

1. **Put the TrOCR model on the Hugging Face Hub.** At 1.3 GB it can't go in
   git. Upload the contents of `models/onnx/` to a model repo (private is
   fine), for example:
   ```powershell
   huggingface-cli upload <hf-user>/scribe-trocr-onnx models/onnx . --repo-type model --private
   ```
2. **Push this repo to GitHub**, then in Render choose **New → Blueprint** and
   select it.
3. When asked, set `SCRIBE_TROCR_HF_REPO` to `<hf-user>/scribe-trocr-onnx`,
   and `HF_TOKEN` to a read token if the repo is private.

On the first boot the model downloads to the persistent disk at `/var/data`
(a few minutes). It stays there for later deploys. Until it has downloaded,
uploads are read by PaddleOCR alone. `/api/health` shows when
`trocr.loaded` is true. The PaddleOCR models are built into the image.

Notes:
- **Plan.** Memory peaks at about 3.3 GB while a page is read (measured), so the blueprint
  asks for the `pro` plan (4 GB). Smaller instances run out of memory on the first
  upload. The persistent disk also needs a paid plan.
- **Without a disk**, uploaded documents and the model are lost on every
  deploy or restart.
- **Single instance.** The job queue is in-process, so don't scale it to
  more than one instance.

## How the auto-detection works

1. **Preprocess** (`pipeline/preprocess.py`) — perspective correction for
   photographed pages (guarded so flatbed scans are left alone), deskew by
   Hough-line angle, noise-adaptive denoising, CLAHE contrast.
2. **Layout** (`pipeline/layout.py`) — morphological opening pulls out the
   printed rules; their projection peaks are the row and column separators.
   If no usable grid is found, the detector's text boxes are clustered into
   rows by vertical overlap and into columns by the gaps in their x-coverage.
3. **Recognition** (`pipeline/ocr.py`, `pipeline/extract.py`) — Paddle runs
   once over the page; each hit is assigned to the cell containing it (a box
   that straddles two cells is discarded so each cell is read separately).
   Blank cells are skipped by an ink test. Low-confidence or missing cells go
   to TrOCR on the cell crop; the higher-confidence reading wins and the other
   is kept as an alternative for the review screen.
4. **Header** — the first row is treated as the header if it is mostly
   high-confidence, non-numeric text; otherwise columns are `Column 1..n`
   and can be renamed in the UI.

## API

| Method | Path | |
|---|---|---|
| `POST` | `/api/documents` | upload (multipart `file`); returns 202, processing runs in the background |
| `GET` | `/api/documents` | list |
| `GET` | `/api/documents/{id}` | full record incl. `table` once `status == "done"` |
| `PUT` | `/api/documents/{id}/table` | save corrections `{columns, rows}` |
| `POST` | `/api/documents/{id}/reprocess` | run extraction again |
| `GET` | `/api/documents/{id}/image?page=0` | cleaned page image |
| `GET` | `/api/documents/{id}/export?format=csv\|xlsx\|pdf` | download |
| `DELETE` | `/api/documents/{id}` | |
| `GET` | `/api/health` | engine availability |

Documents live in `storage/docs/<id>/` as the original upload, the processed
page PNG(s) and a `document.json` — no database.

## Tests

```powershell
cd backend
python -m pytest -q
```

The suite uploads a real sample register and runs the actual models, so it
takes about a minute on CPU.

## Layout

```
backend/app/
  main.py            FastAPI app, CORS, serves frontend/dist
  api.py             routes + background processing
  store.py           per-document folder store
  config.py          SCRIBE_* settings
  pipeline/
    preprocess.py    image clean-up
    layout.py        table detection (grid / text clustering)
    ocr.py           PaddleOCR + TrOCR-ONNX engines
    extract.py       orchestration, header detection
    export.py        CSV / XLSX / PDF writers
frontend/src/
  pages/HomePage.tsx        upload + document list
  pages/DocumentPage.tsx    review: page image ↔ editable table, downloads
  components/               ImageViewer, TableEditor, StatusPill
```
