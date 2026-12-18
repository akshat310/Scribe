"""The two recognisers, loaded lazily and kept as singletons.

* PaddleOCR -- text detection plus a fast printed/handwritten recogniser.
  Run once over the whole page; gives every text box with a first reading.
* TrOCR (fine-tuned on register handwriting, served through ONNX Runtime)
  -- slower but much better on cursive; used per cell wherever Paddle was
  unsure or found nothing on a cell that clearly has ink in it.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from app.config import settings
from app.pipeline.preprocess import prepare_crop

log = logging.getLogger("scribe.ocr")
Box = tuple[int, int, int, int]


@dataclass
class Reading:
    text: str
    confidence: float
    engine: str
    ms: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
class PaddleEngine:
    name = "paddleocr"

    def __init__(self) -> None:
        self._ocr = None
        self._lock = threading.Lock()

    def available(self) -> bool:
        try:
            import paddleocr  # noqa: F401
            return True
        except Exception:
            return False

    def _load(self):
        with self._lock:
            if self._ocr is None:
                from paddleocr import PaddleOCR
                kwargs = dict(lang=settings.paddle_lang, use_doc_orientation_classify=False,
                              use_doc_unwarping=False, use_textline_orientation=False)
                try:
                    # oneDNN is broken for PP-OCRv6 on Windows CPU builds of
                    # Paddle 3.x ("ConvertPirAttribute2RuntimeAttribute").
                    self._ocr = PaddleOCR(enable_mkldnn=False, **kwargs)
                except TypeError:  # older PaddleOCR without the flag
                    self._ocr = PaddleOCR(**kwargs)
        return self._ocr

    def read_page(self, bgr: np.ndarray) -> list[tuple[Box, str, float]]:
        """Detect + recognise every text region on the page."""
        ocr = self._load()
        try:
            raw = ocr.predict(bgr)
        except Exception as exc:  # pragma: no cover - runtime specific
            log.warning("PaddleOCR page read failed: %s", exc)
            return []
        return _flatten(raw)

    def read_crop(self, crop_bgr: np.ndarray) -> Reading:
        t0 = time.perf_counter()
        hits = self.read_page(prepare_crop(crop_bgr))
        hits.sort(key=lambda h: h[0][0])
        text = " ".join(t for _, t, _ in hits).strip()
        conf = float(np.mean([c for _, _, c in hits])) if hits else 0.0
        return Reading(text, round(conf, 4), self.name, round((time.perf_counter() - t0) * 1000, 1))


def _flatten(raw: Any) -> list[tuple[Box, str, float]]:
    """PaddleOCR has changed its result shape across versions; accept them all."""
    out: list[tuple[Box, str, float]] = []
    if raw is None:
        return out
    pages = raw if isinstance(raw, list) else [raw]
    for page in pages:
        if page is None:
            continue
        res = page
        # 3.x result objects are dict-like, some wrap the payload under "res".
        if hasattr(page, "json"):
            j = page.json
            res = j.get("res", j) if isinstance(j, dict) else page
        if isinstance(res, dict) or hasattr(res, "get"):
            texts = list(res.get("rec_texts", []) or [])
            scores = [float(s) for s in (res.get("rec_scores", []) or [])]
            polys = res.get("rec_polys", None)
            if polys is None:
                polys = res.get("dt_polys", [])
            for i, (t, s) in enumerate(zip(texts, scores)):
                if i < len(polys):
                    out.append((_poly_to_box(polys[i]), str(t), s))
            continue
        # 2.x: list of [poly, (text, score)]
        for line in res:
            try:
                poly, (text, score) = line[0], line[1]
                out.append((_poly_to_box(poly), str(text), float(score)))
            except Exception:
                continue
    return out


def _poly_to_box(poly: Any) -> Box:
    pts = np.asarray(poly, dtype=np.float32).reshape(-1, 2)
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    return int(x0), int(y0), int(max(1, x1 - x0)), int(max(1, y1 - y0))


# ---------------------------------------------------------------------------
class TrOCREngine:
    """Fine-tuned TrOCR served by ONNX Runtime (CUDA if present, else CPU)."""

    name = "trocr"

    def __init__(self, onnx_dir: str | None = None) -> None:
        self.onnx_dir = onnx_dir or settings.trocr_onnx_dir
        self._enc = self._dec = self._proc = self._tok = None
        self._lock = threading.Lock()
        self.providers: list[str] = []

    def available(self) -> bool:
        if not settings.trocr_enabled:
            return False
        try:
            import onnxruntime  # noqa: F401
        except Exception:
            return False
        return os.path.isfile(os.path.join(self.onnx_dir, "encoder_model.onnx"))

    def _load(self) -> None:
        with self._lock:
            if self._enc is not None:
                return
            import onnxruntime as ort
            from transformers import TrOCRProcessor

            have = set(ort.get_available_providers())
            self.providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
                              if p in have] or ["CPUExecutionProvider"]
            so = ort.SessionOptions()
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._enc = ort.InferenceSession(os.path.join(self.onnx_dir, "encoder_model.onnx"),
                                             so, providers=self.providers)
            self._dec = ort.InferenceSession(os.path.join(self.onnx_dir, "decoder_model.onnx"),
                                             so, providers=self.providers)
            self._proc = TrOCRProcessor.from_pretrained(self.onnx_dir)
            self._tok = self._proc.tokenizer
            self._enc_name = self._enc.get_inputs()[0].name
            dec_inputs = {i.name for i in self._dec.get_inputs()}
            self._enc_key = next((c for c in ("encoder_hidden_states", "encoder_outputs",
                                              "last_hidden_state") if c in dec_inputs),
                                 "encoder_hidden_states")
            log.info("TrOCR ONNX loaded from %s on %s", self.onnx_dir, self.providers)

    def read_crop(self, crop_bgr: np.ndarray) -> Reading:
        t0 = time.perf_counter()
        self._load()
        img = prepare_crop(crop_bgr)
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        pixel_values = self._proc(images=rgb, return_tensors="np").pixel_values.astype(np.float32)
        enc_out = self._enc.run(None, {self._enc_name: pixel_values})[0]

        tok = self._tok
        bos = tok.cls_token_id if tok.cls_token_id is not None else tok.bos_token_id
        eos = tok.sep_token_id if tok.sep_token_id is not None else tok.eos_token_id
        ids = [bos]
        probs: list[float] = []
        for _ in range(settings.trocr_max_tokens):
            feed = {"input_ids": np.array([ids], dtype=np.int64), self._enc_key: enc_out}
            logits = self._dec.run(None, feed)[0][0, -1]
            e = np.exp(logits - logits.max())
            p = e / e.sum()
            nxt = int(p.argmax())
            probs.append(float(p[nxt]))
            if nxt == eos:
                break
            ids.append(nxt)
        text = tok.decode(ids[1:], skip_special_tokens=True).strip()
        conf = float(np.exp(np.mean(np.log([x for x in probs if x > 0])))) if probs else 0.0
        return Reading(text, round(conf, 4), self.name,
                       round((time.perf_counter() - t0) * 1000, 1),
                       {"providers": self.providers})


# ---------------------------------------------------------------------------
paddle = PaddleEngine()
trocr = TrOCREngine()


def engines_status() -> dict[str, Any]:
    return {
        "paddleocr": {"available": paddle.available(), "loaded": paddle._ocr is not None},
        "trocr": {"available": trocr.available(), "loaded": trocr._enc is not None,
                  "onnx_dir": trocr.onnx_dir, "providers": trocr.providers},
    }


_REQUIRED = ("encoder_model.onnx", "decoder_model.onnx", "preprocessor_config.json")


def ensure_trocr_files() -> None:
    """Download the TrOCR export from the Hugging Face Hub if it is not on
    disk yet. Files land in a temp folder and are moved into place only when
    complete, so `available()` never sees a half-downloaded model."""
    target = trocr.onnx_dir
    if not settings.trocr_enabled or not settings.trocr_hf_repo:
        return
    if all(os.path.isfile(os.path.join(target, f)) for f in _REQUIRED):
        return
    import shutil

    from huggingface_hub import snapshot_download

    tmp = target.rstrip("/\\") + ".download"
    log.info("TrOCR model not found in %s; downloading %s ...", target, settings.trocr_hf_repo)
    t0 = time.perf_counter()
    snapshot_download(settings.trocr_hf_repo, revision=settings.trocr_hf_revision,
                      local_dir=tmp, allow_patterns=["*.onnx", "*.onnx.data", "*.json", "*.txt"])
    shutil.rmtree(os.path.join(tmp, ".cache"), ignore_errors=True)
    missing = [f for f in _REQUIRED if not os.path.isfile(os.path.join(tmp, f))]
    if missing:
        raise RuntimeError(f"{settings.trocr_hf_repo} is missing {', '.join(missing)}")
    if os.path.isdir(target):
        shutil.rmtree(target)
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    os.replace(tmp, target)
    log.info("TrOCR model downloaded in %.0f s", time.perf_counter() - t0)


def warm_up() -> None:
    """Load both models at start-up so the first upload is not slow."""
    try:
        ensure_trocr_files()
    except Exception as exc:  # keep serving with PaddleOCR alone
        log.warning("could not fetch the TrOCR model: %s", exc)
    for eng in (paddle, trocr):
        if eng.available():
            try:
                eng._load()
            except Exception as exc:  # pragma: no cover
                log.warning("could not preload %s: %s", eng.name, exc)
