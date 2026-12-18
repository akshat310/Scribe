"""Scribe -- handwritten document intelligence.

Upload a scanned/photographed page of handwritten records; the page is
cleaned up, its table found, every cell read by a two-tier OCR cascade, and
the result reviewed in the browser and downloaded as CSV, Excel or PDF.
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import store
from app.api import router
from app.config import settings
from app.pipeline import ocr

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s")
log = logging.getLogger("scribe")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the models in the background so the API answers immediately and
    # the first upload does not pay the full start-up cost.
    n = store.recover_interrupted()
    if n:
        log.warning("%d document(s) were interrupted by the last shutdown; marked failed", n)
    threading.Thread(target=ocr.warm_up, name="model-warmup", daemon=True).start()
    log.info("Scribe ready. Storage: %s", settings.storage_root)
    yield


app = FastAPI(title="Scribe", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(router)

# Serve the built frontend when it exists, so one process runs the whole app.
_dist = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))
if os.path.isdir(_dist):
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
