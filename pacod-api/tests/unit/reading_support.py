"""Shared helpers for the reading-agent tests: a neutral example spec and photos."""

from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

from app.readings.library import EntryHead, parse_library
from app.readings.spec import ReadingSpec, parse_spec

SPEC_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "reading" / "spec.json"


def spec_data() -> dict:
    """A fresh copy of the example spec (a "leaf" kind with slots top/underside and a
    one-photo "stone" kind; themes calm, growth, rest)."""
    return json.loads(SPEC_PATH.read_text())


def example_spec() -> ReadingSpec:
    return parse_spec(spec_data())


def pebbles_data() -> dict:
    """The example spec with a third kind, "pebbles": three things laid in a pattern
    (left, middle, right), refusals (not_pebbles, layout), the library "shapes" and a
    draw from it."""
    data = spec_data()
    extra = json.loads((SPEC_PATH.parent / "pebbles.json").read_text())
    data["kinds"].append(extra["kind"])
    data["libraries"] = [extra["library"]]
    return data


def pebbles_spec() -> ReadingSpec:
    return parse_spec(pebbles_data())


def library_data() -> dict:
    """The entries of the library "shapes": ring, egg, wedge."""
    return json.loads((SPEC_PATH.parent / "library.json").read_text())


def library_heads() -> list[EntryHead]:
    """The same entries as ``library.load_heads`` gives them."""
    return [
        EntryHead(e.id, e.group, e.name, e.brief, e.image, e.keywords)
        for e in parse_library(library_data()).entries
    ]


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
