"""On-disk document store: one folder per document holding the original
upload, the processed page image(s) and a JSON record. No database needed --
a document is a self-contained folder, and listing is a directory scan."""
from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import settings

_lock = threading.Lock()


def _root() -> str:
    return os.path.join(settings.storage_root, "docs")


def _dir(doc_id: str) -> str:
    if not doc_id or any(ch in doc_id for ch in "/\\.."):
        raise KeyError(doc_id)
    return os.path.join(_root(), doc_id)


def _json_path(doc_id: str) -> str:
    return os.path.join(_dir(doc_id), "document.json")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create(filename: str, ext: str, data: bytes) -> dict[str, Any]:
    doc_id = uuid.uuid4().hex[:12]
    d = _dir(doc_id)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"original{ext}"), "wb") as fh:
        fh.write(data)
    doc = {
        "id": doc_id,
        "filename": filename,
        "ext": ext,
        "size_bytes": len(data),
        "status": "queued",       # queued | processing | done | failed
        "error": None,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "table": None,            # {columns, rows, stats, pages, header_detected}
    }
    save(doc)
    return doc


def save(doc: dict[str, Any]) -> None:
    doc["updated_at"] = now_iso()
    path = _json_path(doc["id"])
    tmp = path + ".tmp"
    with _lock:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, path)


def exists(doc_id: str) -> bool:
    try:
        return os.path.isdir(_dir(doc_id))
    except KeyError:
        return False


def recover_interrupted() -> int:
    """Documents left queued/processing by a previous run will never be
    picked up again (the work queue lives in memory). Mark them failed so
    the UI stops waiting and offers a re-run."""
    n = 0
    root = _root()
    for name in os.listdir(root) if os.path.isdir(root) else []:
        doc = get(name)
        if doc and doc.get("status") in ("queued", "processing"):
            doc["status"] = "failed"
            doc["error"] = "Interrupted by a server restart. Re-run extraction."
            save(doc)
            n += 1
    return n


def get(doc_id: str) -> dict[str, Any] | None:
    try:
        with open(_json_path(doc_id), encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, NotADirectoryError, KeyError, json.JSONDecodeError):
        return None


def list_all() -> list[dict[str, Any]]:
    docs = []
    root = _root()
    for name in os.listdir(root) if os.path.isdir(root) else []:
        doc = get(name)
        if doc:
            docs.append(summary(doc))
    docs.sort(key=lambda d: d["created_at"], reverse=True)
    return docs


def summary(doc: dict[str, Any]) -> dict[str, Any]:
    stats = (doc.get("table") or {}).get("stats") or {}
    return {k: doc[k] for k in ("id", "filename", "status", "error", "created_at", "updated_at",
                                "size_bytes")} | {
        "rows": stats.get("rows"), "columns": stats.get("columns"),
        "avg_confidence": stats.get("avg_confidence"), "pages": stats.get("pages"),
    }


def delete(doc_id: str) -> bool:
    if not exists(doc_id):
        return False
    d = _dir(doc_id)
    shutil.rmtree(d, ignore_errors=True)
    return True


def original_path(doc: dict[str, Any]) -> str:
    return os.path.join(_dir(doc["id"]), f"original{doc['ext']}")


def page_image_path(doc_id: str, page: int) -> str:
    return os.path.join(_dir(doc_id), f"page_{page}.png")
