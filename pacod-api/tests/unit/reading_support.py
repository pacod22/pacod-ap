"""Shared helpers for the reading-agent tests: a neutral example spec and photos."""

from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

from app.readings.spec import ReadingSpec, parse_spec

SPEC_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "reading" / "spec.json"


def spec_data() -> dict:
    """A fresh copy of the example spec (a "leaf" kind with slots top/underside and a
    one-photo "stone" kind; themes calm, growth, rest)."""
    return json.loads(SPEC_PATH.read_text())


def example_spec() -> ReadingSpec:
    return parse_spec(spec_data())


def jpeg(width=800, height=600, colour=(120, 90, 60), *, exif: bytes | None = None) -> bytes:
    img = Image.new("RGB", (width, height), colour)
    # A little structure so the sharpness metric is not measuring a flat field.
    for x in range(0, width, 17):
        for y in range(0, height, 13):
            img.putpixel((x, y), (255, 255, 255))
    buf = io.BytesIO()
    if exif is not None:
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()
