FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# Slim runtime deps only (openai client, sqlalchemy+asyncpg, redis,
# structlog, httpx, tenacity, pydantic, beautifulsoup4/lxml/feedparser, aiosmtplib).
# requirements-base.txt has no marker-pdf: the worker does HTML/feed parsing + LLM
# classify + SMTP and never touches the PDF pipeline.
COPY requirements-base.txt .
RUN pip install -r requirements-base.txt

RUN useradd --create-home --uid 10001 app

# The worker imports app.core.* / app.services.* as a library — never app.main.
COPY app ./app
COPY newsletter_worker ./newsletter_worker

# The service's own user, one id in every image that shares a volume (compose's ap-volumes gives
# them to it). The code stays root's, and readable whatever modes the checkout had; a new volume
# takes the owner of the directory it is mounted on.
RUN chmod -R a+rX /srv \
 && mkdir -p /srv/readings /srv/logs \
 && chown -R app:app /srv/readings /srv/logs
USER app

# A worker container, not a server: no EXPOSE / HEALTHCHECK. Run via
#   docker compose up -d newsletter-worker   (command: worker)
ENTRYPOINT ["python", "-m", "newsletter_worker"]
CMD ["worker"]
