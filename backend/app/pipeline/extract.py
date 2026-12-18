"""End-to-end extraction: bytes in, table out.

    image/PDF --> preprocess --> layout (grid or text clusters)
              --> PaddleOCR once over the page  --> hits assigned to cells
              --> TrOCR on every cell Paddle was unsure about
              --> header row detection --> {columns, rows}
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

import cv2
import numpy as np

from app.config import settings
from app.pipeline import layout as L
from app.pipeline import ocr, preprocess

log = logging.getLogger("scribe.extract")


# ---------------------------------------------------------------------------
# Input decoding
# ---------------------------------------------------------------------------
def decode_pages(data: bytes, ext: str) -> list[np.ndarray]:
    """Return one BGR image per page. PDFs are rasterised with PyMuPDF."""
    if ext == ".pdf":
        import fitz  # PyMuPDF

        pages: list[np.ndarray] = []
        with fitz.open(stream=data, filetype="pdf") as pdf:
            for page in pdf:
                pix = page.get_pixmap(dpi=settings.pdf_dpi, colorspace=fitz.csRGB, alpha=False)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                pages.append(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        return pages
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode the image. Is the file a real image?")
    return [img]


def validate(data: bytes, ext: str) -> None:
    """Cheap upload-time check that the file can be read at all, so a
    broken upload is rejected immediately instead of failing later in the
    background."""
    if ext != ".pdf":
        decode_pages(data, ext)
        return
    import fitz

    try:
        with fitz.open(stream=data, filetype="pdf") as pdf:
            n = pdf.page_count
    except Exception as exc:
        raise ValueError("Could not open the PDF. Is the file a real PDF?") from exc
    if n == 0:
        raise ValueError("The PDF has no pages")


# ---------------------------------------------------------------------------
# Per-cell recognition
# ---------------------------------------------------------------------------
def _read_cell(page: np.ndarray, box: L.Box, hits: list[tuple[str, float]]) -> dict[str, Any]:
    x, y, w, h = box
    crop = page[max(0, y):y + h, max(0, x):x + w]
    text = " ".join(t for t, _ in hits).strip()
    conf = float(np.mean([c for _, c in hits])) if hits else 0.0
    engine = "paddleocr" if hits else ""
    alternatives: list[dict[str, Any]] = []

    ink = preprocess.ink_ratio(crop) if crop.size else 0.0
    blank = ink < settings.min_ink_ratio
    if blank and not hits:
        return {"text": "", "confidence": 1.0, "engine": "blank", "bbox": list(box),
                "alternatives": []}

    if ocr.trocr.available() and (not hits or conf < settings.rescore_threshold) and not blank:
        try:
            r = ocr.trocr.read_crop(crop)
        except Exception as exc:  # pragma: no cover
            log.warning("TrOCR failed on cell: %s", exc)
            r = None
        if r is not None and r.text:
            # Keep both readings; the better one becomes the cell text and
            # the other is offered as an alternative in the review UI.
            candidates = [(r.text, r.confidence, r.engine)]
            if hits:
                candidates.append((text, conf, "paddleocr"))
            candidates.sort(key=lambda c: c[1], reverse=True)
            text, conf, engine = candidates[0]
            alternatives = [{"text": t, "confidence": round(c, 4), "engine": e}
                            for t, c, e in candidates[1:]]
    return {"text": text, "confidence": round(conf, 4), "engine": engine,
            "bbox": list(box), "alternatives": alternatives}


# ---------------------------------------------------------------------------
# Header detection
# ---------------------------------------------------------------------------
_NUMERIC = re.compile(r"^[\d\s./:\-]+$")


def _looks_like_header(cells: list[dict[str, Any]]) -> bool:
    texts = [c["text"] for c in cells if c["text"]]
    if len(texts) < max(2, len(cells) // 2):
        return False
    # Headers are printed labels: high confidence, words, no bare numbers.
    numeric = sum(1 for t in texts if _NUMERIC.match(t))
    avg_conf = float(np.mean([c["confidence"] for c in cells if c["text"]]))
    return numeric <= len(texts) // 4 and avg_conf >= 0.85


def _clean_header(text: str, idx: int) -> str:
    t = re.sub(r"\s+", " ", text).strip(" .:-_")
    return t or f"Column {idx + 1}"


# ---------------------------------------------------------------------------
def extract(data: bytes, ext: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    raw_pages = decode_pages(data, ext)
    pages_out: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    columns: list[str] = []
    header_found = False
    n_cols = 0

    for pi, raw in enumerate(raw_pages):
        page, pre = preprocess.run(raw)
        gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
        hits = ocr.paddle.read_page(page) if ocr.paddle.available() else []

        lay = L.grid_layout(gray)
        if lay is None:
            lay = L.text_layout([b for b, _, _ in hits], page.shape[1], page.shape[0])
        if lay is None:
            pages_out.append({"index": pi, "width": page.shape[1], "height": page.shape[0],
                              "strategy": "none", "preprocess": pre, "rows": 0,
                              "_image": page})
            continue

        assigned = L.assign_to_cells(lay, hits)
        page_rows: list[list[dict[str, Any]]] = []
        for ri, row_boxes in enumerate(lay.rows):
            page_rows.append([_read_cell(page, b, assigned[ri][ci])
                              for ci, b in enumerate(row_boxes)])

        # Column count is fixed by the first page that yields a table; later
        # pages of the same register are padded/truncated to match.
        if n_cols == 0:
            n_cols = lay.n_cols
        if not header_found and page_rows and _looks_like_header(page_rows[0]):
            columns = [_clean_header(c["text"], i) for i, c in enumerate(page_rows[0])]
            header_found = True
            page_rows = page_rows[1:]
        elif header_found and page_rows and _looks_like_header(page_rows[0]):
            # Repeated header on a continuation page.
            page_rows = page_rows[1:]

        for cells in page_rows:
            cells = cells[:n_cols]
            while len(cells) < n_cols:
                cells.append({"text": "", "confidence": 1.0, "engine": "blank",
                              "bbox": [0, 0, 0, 0], "alternatives": []})
            # Skip rows that are completely blank -- unused register lines.
            if all(not c["text"] for c in cells):
                continue
            all_rows.append({"page": pi, "cells": cells})

        pages_out.append({"index": pi, "width": page.shape[1], "height": page.shape[0],
                          "strategy": lay.strategy, "preprocess": pre,
                          "rows": len(page_rows), "_image": page})

    if not columns:
        columns = [f"Column {i + 1}" for i in range(n_cols)]
    columns = (columns + [f"Column {i + 1}" for i in range(len(columns), n_cols)])[:n_cols]

    scored = [c["confidence"] for r in all_rows for c in r["cells"] if c["text"]]
    return {
        "columns": columns,
        "header_detected": header_found,
        "rows": all_rows,
        "pages": pages_out,
        "stats": {
            "pages": len(raw_pages),
            "rows": len(all_rows),
            "columns": n_cols,
            "cells_with_text": len(scored),
            "avg_confidence": round(float(np.mean(scored)), 4) if scored else None,
            "low_confidence_cells": sum(1 for c in scored if c < 0.6),
            "processing_ms": round((time.perf_counter() - t0) * 1000),
            "engines": ocr.engines_status(),
        },
    }
