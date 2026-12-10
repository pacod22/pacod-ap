"""Normalise an uploaded photo and score how usable it is.

Two jobs, both done before anything is stored:

*Normalise* — phone cameras produce 12 MP JPEGs with an EXIF orientation flag and
a GPS tag. We re-encode to a bounded, upright, metadata-free JPEG. Stripping EXIF
is a privacy requirement (a shared reading must not carry the coordinates of the
kitchen it was taken in), auto-orienting is a correctness one (the model reads a
sideways photo sideways, and the bounding boxes it returns would be rotated with
it), and the size bound is a cost one — beyond ~1568 px the vision model gains no
detail but the caller pays for the tokens.

*Score* — the "two are clear, one is not" retake screen needs a reason, not a
verdict. ``score_quality`` returns sharpness and exposure as plain numbers plus a
short human-readable hint; the caller decides what to do about it. Deliberately
cheap and heuristic: this is guidance for a retake, not a gate.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageFilter, ImageOps

from app.core.logging import get_logger

log = get_logger(__name__)

# Below this the image reads as motion-blurred or out of focus. Calibrated on
# down-scaled (≤1568 px) JPEGs — the metric is resolution-sensitive, so it must be
# measured after normalisation, not before.
BLUR_THRESHOLD = 12.0
DARK_THRESHOLD = 55.0
BRIGHT_THRESHOLD = 205.0


class UnreadableImageError(ValueError):
    """The upload is not an image we can decode."""


@dataclass(frozen=True)
class NormalisedImage:
    data: bytes
    width: int
    height: int
    sha256: str
    mime: str = "image/jpeg"


@dataclass(frozen=True)
class Quality:
    sharpness: float
    brightness: float
    ok: bool
    hint: str = ""

    def as_dict(self) -> dict:
        return {
            "sharpness": round(self.sharpness, 2),
            "brightness": round(self.brightness, 1),
            "ok": self.ok,
            "hint": self.hint,
        }


def normalise(raw: bytes, *, max_px: int, quality: int) -> NormalisedImage:
    """Decode → auto-orient → bound the longest edge → re-encode as bare JPEG.

    The output carries no EXIF at all: ``Image.save`` writes only what we hand it,
    and we hand it a freshly converted RGB image.
    """
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)  # honour the orientation flag, then drop it
            img = img.convert("RGB")
            img.thumbnail((max_px, max_px), Image.LANCZOS)  # no-op if already smaller
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=quality, optimize=True)
            data = out.getvalue()
            return NormalisedImage(
                data=data,
                width=img.width,
                height=img.height,
                sha256=hashlib.sha256(data).hexdigest(),
            )
    except UnreadableImageError:
        raise
    except Exception as e:
        raise UnreadableImageError(f"could not read image: {e}") from e


def score_quality(data: bytes) -> Quality:
    """Sharpness + exposure for the retake screen.

    Sharpness is the standard deviation of an edge-detected greyscale copy — the
    Laplacian-variance trick, expressed with Pillow's built-in FIND_EDGES so the
    api image needs no numpy. Never raises: a scoring fault degrades to "looks
    fine" rather than blocking an upload the user can perfectly well use.
    """
    try:
        with Image.open(io.BytesIO(data)) as img:
            grey = img.convert("L")
            brightness = _mean(grey)
            sharpness = _stddev(grey.filter(ImageFilter.FIND_EDGES))
    except Exception as e:  # pragma: no cover - defensive
        log.warning("reading_quality_score_failed", error=str(e))
        return Quality(sharpness=0.0, brightness=0.0, ok=True)

    if sharpness < BLUR_THRESHOLD:
        return Quality(sharpness, brightness, False, "blurred")
    if brightness < DARK_THRESHOLD:
        return Quality(sharpness, brightness, False, "too_dark")
    if brightness > BRIGHT_THRESHOLD:
        return Quality(sharpness, brightness, False, "too_bright")
    return Quality(sharpness, brightness, True)


def _mean(img: Image.Image) -> float:
    hist = img.histogram()
    total = sum(hist) or 1
    return sum(i * n for i, n in enumerate(hist)) / total


def _stddev(img: Image.Image) -> float:
    hist = img.histogram()
    total = sum(hist) or 1
    mean = sum(i * n for i, n in enumerate(hist)) / total
    var = sum(((i - mean) ** 2) * n for i, n in enumerate(hist)) / total
    return var**0.5
