from __future__ import annotations

import logging
import os
import threading
from typing import Any

import cv2
from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app import store
from app.config import settings
from app.pipeline import export, extract, ocr

log = logging.getLogger("scribe.api")
router = APIRouter(prefix="/api")

# One extraction at a time: the models are not thread-safe and a second
# concurrent page would only compete for the same CPU/GPU anyway.
_work = threading.Semaphore(1)


# ---------------------------------------------------------------------------
class CellIn(BaseModel):
    text: str = ""
    confidence: float = 1.0
    engine: str = ""
    bbox: list[int] = Field(default_factory=lambda: [0, 0, 0, 0])
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    edited: bool = False


class RowIn(BaseModel):
    page: int = 0
    cells: list[CellIn]


class TableIn(BaseModel):
    columns: list[str]
    rows: list[RowIn]


# ---------------------------------------------------------------------------
def _process(doc_id: str) -> None:
    with _work:
        # Read the record only once we hold the worker: while queued it may
        # have been deleted, or edited/re-queued, and a copy read earlier
        # would be stale.
        doc = store.get(doc_id)
        if doc is None or doc["status"] != "queued":
            return
        doc["status"] = "processing"
        store.save(doc)
        try:
            with open(store.original_path(doc), "rb") as fh:
                data = fh.read()
            result = extract.extract(data, doc["ext"])
            # Persist the cleaned page images for the review screen and PDF,
            # then drop the arrays from the JSON payload.
            for p in result["pages"]:
                img = p.pop("_image", None)
                if img is not None:
                    cv2.imwrite(store.page_image_path(doc_id, p["index"]), img,
                                [cv2.IMWRITE_PNG_COMPRESSION, 3])
            doc["table"] = result
            doc["status"] = "done"
            doc["error"] = None
        except Exception as exc:
            log.exception("extraction failed for %s", doc_id)
            doc["status"] = "failed"
            doc["error"] = str(exc) or exc.__class__.__name__
        if store.exists(doc_id):  # deleted mid-run: nothing to write back
            store.save(doc)


def _get_or_404(doc_id: str) -> dict[str, Any]:
    doc = store.get(doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


# ---------------------------------------------------------------------------
@router.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "engines": ocr.engines_status()}


@router.post("/documents", status_code=status.HTTP_202_ACCEPTED)
async def upload(background: BackgroundTasks, file: UploadFile = File(...)) -> dict[str, Any]:
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in settings.allowed_ext:
        raise HTTPException(415, f"Unsupported file type '{ext}'. "
                                 f"Allowed: {', '.join(settings.allowed_ext)}")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Uploaded file is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds the {settings.max_upload_mb} MB limit")
    try:
        extract.validate(data, ext)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    doc = store.create(file.filename or f"upload{ext}", ext, data)
    background.add_task(_process, doc["id"])
    return store.summary(doc)


@router.get("/documents")
def list_documents() -> list[dict[str, Any]]:
    return store.list_all()


@router.get("/documents/{doc_id}")
def get_document(doc_id: str) -> dict[str, Any]:
    return _get_or_404(doc_id)


@router.put("/documents/{doc_id}/table")
def update_table(doc_id: str, table: TableIn) -> dict[str, Any]:
    """Save the user's corrections. The stats block is recomputed so the
    exports and the list reflect the reviewed state."""
    doc = _get_or_404(doc_id)
    if doc["status"] != "done" or not doc["table"]:
        raise HTTPException(409, "Document has not finished processing")
    n_cols = len(table.columns)
    rows = []
    for r in table.rows:
        cells = [c.model_dump() for c in r.cells][:n_cols]
        while len(cells) < n_cols:
            cells.append(CellIn().model_dump())
        rows.append({"page": r.page, "cells": cells})
    t = doc["table"]
    t["columns"] = table.columns
    t["rows"] = rows
    scored = [c["confidence"] for r in rows for c in r["cells"] if c["text"]]
    t["stats"].update({
        "rows": len(rows), "columns": n_cols, "cells_with_text": len(scored),
        "avg_confidence": round(sum(scored) / len(scored), 4) if scored else None,
        "low_confidence_cells": sum(1 for r in rows for c in r["cells"]
                                    if c["text"] and c["confidence"] < 0.6 and not c["edited"]),
        "edited_cells": sum(1 for r in rows for c in r["cells"] if c["edited"]),
    })
    store.save(doc)
    return doc


@router.post("/documents/{doc_id}/reprocess", status_code=status.HTTP_202_ACCEPTED)
def reprocess(doc_id: str, background: BackgroundTasks) -> dict[str, Any]:
    doc = _get_or_404(doc_id)
    if doc["status"] in ("queued", "processing"):
        raise HTTPException(409, "Already queued or processing")
    doc["status"] = "queued"
    doc["error"] = None
    store.save(doc)
    background.add_task(_process, doc_id)
    return store.summary(doc)


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(doc_id: str) -> Response:
    if not store.delete(doc_id):
        raise HTTPException(404, "Document not found")
    return Response(status_code=204)


@router.get("/documents/{doc_id}/image")
def page_image(doc_id: str, page: int = Query(0, ge=0)) -> FileResponse:
    doc = _get_or_404(doc_id)
    path = store.page_image_path(doc_id, page)
    if not os.path.isfile(path):
        # Not processed yet (or PDF page missing): fall back to the original.
        path = store.original_path(doc)
        if doc["ext"] == ".pdf" or not os.path.isfile(path):
            raise HTTPException(404, "Image not available yet")
    return FileResponse(path)


@router.get("/documents/{doc_id}/export")
def export_document(doc_id: str, format: str = Query("csv")) -> Response:
    doc = _get_or_404(doc_id)
    if doc["status"] != "done" or not doc["table"]:
        raise HTTPException(409, "Document has not finished processing")
    fmt = format.lower()
    if fmt not in export.FORMATS:
        raise HTTPException(400, f"format must be one of {', '.join(export.FORMATS)}")
    media, suffix = export.FORMATS[fmt]
    if fmt == "csv":
        body = export.to_csv(doc)
    elif fmt == "xlsx":
        body = export.to_xlsx(doc)
    else:
        images = [store.page_image_path(doc_id, p["index"]) for p in doc["table"]["pages"]]
        body = export.to_pdf(doc, images)
    stem = os.path.splitext(doc["filename"])[0] or "records"
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{stem}{suffix}"'})
