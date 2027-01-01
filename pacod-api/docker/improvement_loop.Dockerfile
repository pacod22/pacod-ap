FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# Reuses the main app's runtime deps (openai client, qdrant-client,
# sqlalchemy+asyncpg, redis, structlog, httpx, tenacity, pydantic).
# Slim deps: the loop never runs the PDF pipeline in-process (it reaches ingestion
# over HTTP), so it needs no marker-pdf.
COPY requirements-base.txt .
RUN pip install -r requirements-base.txt

RUN useradd --create-home --uid 10001 app

# The loop imports app.core.* / app.services.* as a library — never app.main.
COPY app ./app
COPY improvement_loop ./improvement_loop

# The service's own user, one id in every image that shares a volume (compose's ap-volumes gives
# them to it). The code stays root's, and readable whatever modes the checkout had; a new volume
# takes the owner of the directory it is mounted on.
RUN chmod -R a+rX /srv \
 && mkdir -p /srv/logs \
 && chown -R app:app /srv/logs
USER app

# A job container, not a server: no EXPOSE / HEALTHCHECK. Run via
#   docker compose run --rm improvement-loop run [--date YYYY-MM-DD] [--dry-run]
ENTRYPOINT ["python", "-m", "improvement_loop"]
CMD ["run"]
