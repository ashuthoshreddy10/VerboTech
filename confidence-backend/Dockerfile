# syntax=docker/dockerfile:1

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libsndfile is required by soundfile/librosa; ffmpeg lets librosa read
# container formats if a future ingest path needs them.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libsndfile1 \
      ffmpeg \
      curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies are copied first so the layer is cached across code changes.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Bake the Whisper weights into the image so the first request does not pay for
# a model download (and so the container works with no outbound network).
ARG WHISPER_MODEL=base.en
ENV WHISPER_DOWNLOAD_ROOT=/app/models
RUN mkdir -p /app/models  && python -c "from faster_whisper import WhisperModel; WhisperModel('${WHISPER_MODEL}', device='cpu', compute_type='int8', download_root='/app/models')"

COPY . .

# Run as an unprivileged user; the writable volume for SQLite is /app/data.
RUN useradd --create-home --uid 10001 verbotech \
 && mkdir -p /app/data \
 && chown -R verbotech:verbotech /app
USER verbotech

# The weights are baked in above, but huggingface_hub still pings the Hub for
# a revision check when the model loads, which makes container startup depend
# on huggingface.co being reachable. Offline mode uses the local cache only.
ENV HF_HUB_OFFLINE=1

ENV DATABASE_URL=sqlite:////app/data/confidence.db \
    SILERO_VAD_MODEL_PATH=/app/silero_vad.onnx \
    WHISPER_MODEL=${WHISPER_MODEL} \
    LOG_FORMAT=json \
    HOST=0.0.0.0 \
    PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

# main.py installs the root log handler on import, which overrides uvicorn's
# default formatters; passing --log-config here is neither needed nor valid.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-ping-interval", "20", "--ws-ping-timeout", "20"]
