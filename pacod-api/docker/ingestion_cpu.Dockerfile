FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    build-essential \
    ca-certificates \
    libgomp1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# CPU-only PyTorch — excludes CUDA/ROCm kernels, ~1.5 GB smaller than the GPU wheel.
# torch and transformers have the versions of embeddings.Dockerfile, which embeds the questions
# that are compared with the chunks embedded here.
RUN pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu

# transformers for bge-m3 inline embedding (app/core/bge.py) + application runtime deps.
# marker-pdf is intentionally omitted — PDFs are extracted with pypdf
# (text-only) in the CPU pipeline.
# pip and setuptools replace versions with known vulnerabilities: the first comes with the base
# image, the second is required by torch and comes from its index.
RUN pip install \
    pip==26.3.1 \
    setuptools==84.2.1 \
    fastapi==0.139.0 \
    uvicorn[standard]==0.32.0 \
    pydantic==2.13.4 \
    pydantic-settings==2.14.2 \
    python-multipart==0.0.32 \
    transformers==5.27.1 \
    qdrant-client==1.12.1 \
    "sqlalchemy[asyncio]==2.0.36" \
    asyncpg==0.30.0 \
    redis[hiredis]==5.1.1 \
    structlog==24.4.0 \
    httpx==0.27.2 \
    tenacity==9.0.0 \
    pypdf==7.4.2 \
    python-docx==1.1.2 \
    beautifulsoup4==4.13.5 \
    lxml==6.1.3 \
    markdown==3.11 \
    lingua-language-detector==2.2.0 \
    prometheus-client==0.21.0

RUN useradd --create-home --uid 10001 app

# Pre-download bge-m3 during image build so the first container start does
# not silently block for 3-10 minutes on a 2.3 GB HuggingFace download.
# It sits BEFORE the code is copied: a layer after a COPY is rebuilt whenever that code
# changes, which re-downloaded the model (and wrote another 2.3 GB layer) on every edit.
# So it cannot use app/core/bge.py, whose model_dir() skips the same ONNX export (2.3 GB).
# Downloaded by the user who runs the service, into their home: a chown afterwards would store
# the model twice.
USER app
RUN python -c "\
from huggingface_hub import snapshot_download; \
snapshot_download('BAAI/bge-m3', ignore_patterns=['onnx/*']); \
print('bge-m3 pre-download OK')"
USER root

COPY app ./app
COPY ingestion ./ingestion
COPY ingestion_api ./ingestion_api
COPY scripts ./scripts
COPY data ./data

# The service's own user, one id in every image that shares a volume (compose's ap-volumes gives
# them to it). The code stays root's, and readable whatever modes the checkout had; a new volume
# takes the owner of the directory it is mounted on.
RUN chmod -R a+rX /srv \
 && mkdir -p /srv/documents /srv/logs \
 && chown -R app:app /srv/documents /srv/logs
USER app

# EMBEDDINGS_BACKEND=inline_cpu: use in-process CpuEmbedder instead of the
# HTTP embeddings service.  INGEST_DOC_CONCURRENCY=1: sequential processing
# to keep memory predictable on constrained hosts.
ENV EMBEDDINGS_BACKEND=inline_cpu \
    INGEST_DOC_CONCURRENCY=1

# start-period covers model load from the pre-baked HuggingFace cache (~90 s
# on a 2-core CPU); shorter than the GPU pipeline's 120 s because there is
# no reranker to load.
HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=5 \
    CMD curl -fsS http://localhost:8000/health || exit 1

EXPOSE 8000
CMD ["uvicorn", "ingestion_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
