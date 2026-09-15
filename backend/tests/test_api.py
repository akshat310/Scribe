"""End-to-end: upload a sample register, wait for extraction, edit, export.
Runs the real models, so it takes a minute or two on CPU."""
from __future__ import annotations

import os
import time

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SCRIBE_STORAGE_ROOT", os.path.join(os.path.dirname(__file__), "_storage"))

from app.main import app  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(__file__), "samples")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def processed(client):
    with open(os.path.join(SAMPLES, "visitor_register_001.jpg"), "rb") as fh:
        r = client.post("/api/documents", files={"file": ("visitor.jpg", fh.read(), "image/jpeg")})
    assert r.status_code == 202, r.text
    doc_id = r.json()["id"]
    deadline = time.time() + 600
    while time.time() < deadline:
        d = client.get(f"/api/documents/{doc_id}").json()
        if d["status"] in ("done", "failed"):
            break
        time.sleep(2)
    assert d["status"] == "done", d.get("error")
    return d


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["engines"]["paddleocr"]["available"]


def test_rejects_bad_uploads(client):
    assert client.post("/api/documents", files={"file": ("x.txt", b"hi", "text/plain")}).status_code == 415
    assert client.post("/api/documents", files={"file": ("x.jpg", b"", "image/jpeg")}).status_code == 400
    assert client.post("/api/documents", files={"file": ("x.jpg", b"GIF89a", "image/jpeg")}).status_code == 400


def test_extraction_finds_the_register(processed):
    t = processed["table"]
    assert t["header_detected"]
    assert t["columns"][:3] == ["S.No", "Visitor Name", "Mobile Number"]
    assert len(t["rows"]) == 8
    names = [r["cells"][1]["text"] for r in t["rows"]]
    assert names[0] == "Priya Sharma"
    assert t["stats"]["avg_confidence"] > 0.9


def test_list_and_image(client, processed):
    assert any(d["id"] == processed["id"] for d in client.get("/api/documents").json())
    r = client.get(f"/api/documents/{processed['id']}/image")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_edit_then_export(client, processed):
    doc_id = processed["id"]
    table = {"columns": processed["table"]["columns"], "rows": processed["table"]["rows"]}
    table["rows"][0]["cells"][1]["text"] = "Priya S."
    table["rows"][0]["cells"][1]["edited"] = True
    r = client.put(f"/api/documents/{doc_id}/table", json=table)
    assert r.status_code == 200
    assert r.json()["table"]["stats"]["edited_cells"] == 1

    csv = client.get(f"/api/documents/{doc_id}/export?format=csv")
    assert csv.status_code == 200
    assert "Priya S." in csv.text and csv.text.startswith("﻿S.No,Visitor Name")

    xlsx = client.get(f"/api/documents/{doc_id}/export?format=xlsx")
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"

    pdf = client.get(f"/api/documents/{doc_id}/export?format=pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    assert client.get(f"/api/documents/{doc_id}/export?format=docx").status_code == 400


def test_delete(client, processed):
    assert client.delete(f"/api/documents/{processed['id']}").status_code == 204
    assert client.get(f"/api/documents/{processed['id']}").status_code == 404
