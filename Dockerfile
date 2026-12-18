# Scribe: one container serves the API and the built frontend.

# ---- 1. frontend -----------------------------------------------------------
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. runtime ------------------------------------------------------------
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # PaddleOCR models live inside the image (downloaded below at build time)
    PADDLE_PDX_CACHE_HOME=/opt/paddlex \
    # skip PaddleX's network check for model hosters at every start
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
    OMP_NUM_THREADS=2

# libgomp: Paddle's OpenMP runtime. libglib/libgl: pulled in by opencv-python,
# which paddlex depends on alongside the headless build.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

# Bake the PaddleOCR detection/recognition models into the image.
RUN python -c "from paddleocr import PaddleOCR; PaddleOCR(lang='en', use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, enable_mkldnn=False)"

COPY backend/app ./app
COPY --from=web /web/dist /app/frontend/dist

# Documents and the TrOCR model go on a persistent disk mounted at /var/data
# (see render.yaml). Without a disk they live in the container and are lost
# on every deploy.
ENV SCRIBE_STORAGE_ROOT=/var/data/storage \
    SCRIBE_TROCR_ONNX_DIR=/var/data/models/onnx

EXPOSE 10000
# One worker on purpose: the job queue and models are in-process.
CMD ["sh", "-c", "mkdir -p /var/data && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
