"""Runtime settings. Everything can be overridden with SCRIBE_* environment
variables or a .env file next to the backend."""
from __future__ import annotations

import os

from pydantic_settings import BaseSettings, SettingsConfigDict

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCRIBE_", env_file=".env", extra="ignore")

    storage_root: str = os.path.join(_ROOT, "storage")
    max_upload_mb: int = 25
    allowed_ext: tuple[str, ...] = (".jpg", ".jpeg", ".png", ".webp", ".bmp",
                                    ".tif", ".tiff", ".pdf")
    pdf_dpi: int = 200

    # --- models ------------------------------------------------------------
    # Tier 1: PaddleOCR (detection + fast recognition) runs once over the page.
    # Tier 2: the fine-tuned TrOCR handwriting model (ONNX export) re-reads
    # every cell Paddle was unsure about.
    paddle_lang: str = "en"
    trocr_onnx_dir: str = os.path.join(_ROOT, "models", "onnx")
    trocr_enabled: bool = True
    # When trocr_onnx_dir is empty (e.g. a fresh cloud deploy) the export is
    # fetched from this Hugging Face repo at start-up. A private repo needs
    # HF_TOKEN in the environment.
    trocr_hf_repo: str = ""
    trocr_hf_revision: str | None = None
    trocr_max_tokens: int = 48
    # Below this Paddle confidence a cell is handed to TrOCR.
    rescore_threshold: float = 0.80
    # Cells with less ink than this fraction are treated as blank and skipped.
    min_ink_ratio: float = 0.004

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]


settings = Settings()
os.makedirs(os.path.join(settings.storage_root, "docs"), exist_ok=True)
