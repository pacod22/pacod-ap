FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    build-essential \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

COPY requirements-ingestion.txt ./
RUN pip install -r requirements-ingestion.txt

RUN useradd --create-home --uid 10001 app

# marker-pdf downloads its ONNX models (~110 MB) and a font during the first conversion, so a
# page with a line of text is converted here. Without them, in a container that cannot reach the
# internet, every PDF silently gets the plain pypdf text instead (ingestion/parser.py). Before
# the code is copied: an edit to the code must not download them again. As root, since the font
# goes into marker's package, but with the home of the user who runs the service, whose the models are.
RUN HOME=/home/app python -X faulthandler -c "\
from PIL import Image, ImageDraw; \
from marker.converters.pdf import PdfConverter; \
from marker.models import create_model_dict; \
page = Image.new('RGB', (1240, 1754), 'white'); \
ImageDraw.Draw(page).text((150, 200), 'A page with text on it', 'black', font_size=48); \
page.save('/tmp/page.pdf', resolution=150); \
config = {'mode': 'fast', 'pdftext_workers': 1}; \
text = PdfConverter(artifact_dict=create_model_dict(), config=config)('/tmp/page.pdf').markdown; \
assert 'page with text' in text, text" \
 && rm /tmp/page.pdf \
 && chown -R app:app /home/app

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

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD curl -fsS http://localhost:8000/health || exit 1

EXPOSE 8000
CMD ["uvicorn", "ingestion_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
