FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Name the render group, whose members may open /dev/dri/renderD* (group_add in compose makes the
# service's user one).
# GID 109 is the Debian/Ubuntu default when the amdgpu driver is installed.
# If the host uses a different GID, pass RENDER_GID in .env and align group_add
# in docker-compose accordingly.
RUN groupadd -g 109 render 2>/dev/null || true

WORKDIR /srv

# ROCm-enabled PyTorch for AMD GPUs.
# The wheel bundles the HIP runtime (libamdhip64, ROCBlas, MIOpen, etc.)
# so no separate OS-level ROCm installation is needed inside the container.
# The host must have the amdgpu kernel module loaded and expose /dev/kfd + /dev/dri.
# TORCH_INDEX_URL: the local overlay (docker-compose.local.yml) passes the CPU
# index — the ROCm index has no arm64 wheel, so an Apple-Silicon build fails.
# torch is pinned to a version both indexes have (rocm7.2 stops at 2.14.1). When raising it,
# check that the new build still has kernels for gfx1030, the GPU docker-compose.gpu.yml names:
#   python -c "import torch; print(torch.cuda.get_arch_list())"   (on the GPU host)
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/rocm7.2
RUN pip install torch==2.14.1 --index-url ${TORCH_INDEX_URL}

# FastAPI runtime + transformers (bge-m3 embedder + bge-reranker-v2-m3, app/core/bge.py).
# Models are downloaded from HuggingFace on first start (~4.6GB, then cached).
# Set EMBEDDINGS_BACKEND=hash to skip model loading in CI / lightweight dev.
# transformers is pinned like the rest: it decides the vectors, and stored ones must stay
# comparable. ingestion_cpu.Dockerfile embeds the chunks these vectors are compared with, so
# torch and transformers have the same versions there.
# onnxruntime runs the optional ONNX reranker (RERANKER_BACKEND=onnx_int8, CPU path only) and is
# not imported otherwise.
# pip and setuptools replace versions with known vulnerabilities: the first comes with the base
# image, the second is required by torch and comes from its index.
RUN pip install \
    pip==26.3.1 \
    setuptools==84.2.1 \
    fastapi==0.139.0 \
    uvicorn[standard]==0.32.0 \
    pydantic==2.13.4 \
    prometheus-client==0.21.0 \
    transformers==5.27.1 \
    onnxruntime==1.32.0

# The embeddings service is otherwise isolated from the `app` package; pull in
# only the shared Prometheus metrics module, the standard-library logging format
# and the model code (and their empty package inits) so `from app.core.metrics import
# setup_metrics`, `from app.core.log_schema import configure_from_env` and
# `from app.core.bge import BGEEmbedder` resolve without dragging in the rest of
# app/core (config/db/services, structlog).
COPY app/__init__.py ./app/__init__.py
COPY app/core/__init__.py ./app/core/__init__.py
COPY app/core/metrics.py ./app/core/metrics.py
COPY app/core/log_schema.py ./app/core/log_schema.py
COPY app/core/bge.py ./app/core/bge.py

COPY embeddings_service ./embeddings_service

# The service's own user, the id of pacod-ap's other images and of pacod-kb's pipeline, which shares
# this cache in the full stack (compose's ap-volumes gives it to them). The code stays root's, and
# readable whatever modes the checkout had. Root could open a GPU's device files whatever their
# group; this user needs the right one (RENDER_GID, docker-compose.gpu.yml).
ENV HF_HOME=/model-cache
RUN useradd --create-home --uid 10001 app \
 && chmod -R a+rX /srv \
 && mkdir -p /model-cache \
 && chown app:app /model-cache
USER app

# start-period covers the one-time model load from HuggingFace cache (~60s).
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=5 \
    CMD curl -fsS http://localhost:8080/health || exit 1

EXPOSE 8080
# The log level is APP_LOG_LEVEL (embeddings_service/server.py routes uvicorn's loggers).
CMD ["uvicorn", "embeddings_service.server:app", "--host", "0.0.0.0", "--port", "8080"]
