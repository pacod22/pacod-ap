"""Drawn instead of photographed: a reading whose things were laid out on the screen.

A kind with a ``draw`` (its spec) can be read without a photo. The front end shuffles the
kind's library, the person draws one entry for each place of the kind's layout, and what
arrives here is that draw:

    [{"position": "left", "entry": "ring", "reversed": false}, …]

It is data, so nothing has to be recognised: the model gets the names as text and no
picture, there is nothing it could refuse, and what lies where is taken from the draw,
never from the answer. The picture that comes with a draw is the front end's own drawing
of it. It is kept where a photo would be, so that the archive, a shared link and every
client that shows a reading's photo have something to show; the model never gets it.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from app.readings.contract import Seen
from app.readings.library import EntryHead
from app.readings.spec import KindSpec, LayoutSpec, PositionSpec

_DEFAULT_PLAN = "  No photo this time: what was drawn is listed below."


class BadDrawError(ValueError):
    """The draw does not fit the kind: a place missing or filled twice, an unknown entry."""


@dataclass(frozen=True)
class DrawnThing:
    position: str
    entry: str
    reversed: bool = False


def parse(raw: Any, kind: KindSpec, entries: list[EntryHead]) -> list[DrawnThing]:
    """The draw in the order of the kind's places. ``raw`` is a JSON text or the decoded
    list. Raises BadDrawError: nothing is guessed, since nothing had to be recognised."""
    if kind.draw is None or kind.layout is None:
        raise BadDrawError(f"kind {kind.id!r} is not drawn")
    if isinstance(raw, str | bytes):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise BadDrawError("not JSON") from None
    if not isinstance(raw, list):
        raise BadDrawError("not a list")
    known = {e.id for e in entries}
    by_position: dict[str, DrawnThing] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise BadDrawError("not a list of objects")
        position, entry = item.get("position"), item.get("entry")
        turned = item.get("reversed", False)
        if position not in kind.layout.position_ids or position in by_position:
            raise BadDrawError("a place is unknown or filled twice")
        if not isinstance(entry, str) or entry not in known:
            raise BadDrawError("an unknown entry")
        if not isinstance(turned, bool):
            raise BadDrawError('"reversed" is true or false')
        by_position[position] = DrawnThing(position, entry, turned)
    if len(by_position) != len(kind.layout.positions):
        raise BadDrawError("a place is empty")
    if len({t.entry for t in by_position.values()}) != len(by_position):
        raise BadDrawError("an entry was drawn twice")
    return [by_position[p] for p in kind.layout.position_ids]


def encode(things: list[DrawnThing]) -> str:
    return json.dumps([asdict(t) for t in things])


def stored(raw: str | None) -> list[dict] | None:
    """``readings.drawn_json`` as its owner gets it; None for a photographed reading."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:  # pragma: no cover - written by us, always valid
        return None


def frame(position: PositionSpec, layout: LayoutSpec, aspect: float) -> dict:
    """Where a thing of ``aspect`` lies in its place: as large as fits, centred. The front
    end draws the picture by the same rule (``frameOf`` in pacod-ui's draw.ts)."""
    h = min(position.h, position.w * layout.aspect / aspect)
    w = h * aspect / layout.aspect
    return {
        "x": position.x + (position.w - w) / 2,
        "y": position.y + (position.h - h) / 2,
        "w": w,
        "h": h,
    }


def photo_plan(kind: KindSpec, prompt_language: str | None = None) -> str:
    """What the kind's prompt says instead of its photo plan, in the language the prompt
    is written in where the spec has it."""
    if kind.draw is None:
        return _DEFAULT_PLAN
    return kind.draw.plans.get(prompt_language or "") or kind.draw.plan or _DEFAULT_PLAN


def drawn_block(kind: KindSpec, things: list[DrawnThing], entries: list[EntryHead]) -> str:
    """What the engine appends to the kind's prompt in place of ``contract.contract_block``:
    there is nothing to look at, to check or to refuse."""
    by_id = {e.id: e for e in entries}
    labels = {p.id: p.label.get("en") or next(iter(p.label.values()), p.id) for p in _places(kind)}
    out = [
        "",
        "WHAT LIES THERE — this comes before the shape above, and changes it a little",
        "  There is no picture this time. Everything was drawn face down and turned over one by",
        "  one. What lies where is certain (place — its meaning: what lies there — what it",
        "  speaks of):",
        "",
    ]
    for t in things:
        e = by_id[t.entry]
        way = "upside down" if t.reversed else "the right way up"
        brief = f" — {e.brief}" if e.brief else ""
        out.append(f"    {t.position} — {labels[t.position]}: {e.label('en')}, {way}{brief}")
    out += [
        "",
        "  Read these and nothing else, each the way it lies. You know what is painted on them:",
        "  speak of it only where you are sure of it. Never mention a picture, a photo or a",
        "  list, and never say that you cannot see them.",
        '  "symbols" has one item for each of them, in this order, and each item begins with',
        f'  "position", e.g. "position": "{things[0].position}". Leave out "photo_index" and "box".',
    ]
    return "\n".join(out) + "\n"


def seen(things: list[DrawnThing]) -> dict[str, Seen]:
    """The draw as ``contract.judge`` would have read it off a photo."""
    return {t.position: Seen(t.position, t.entry, t.reversed) for t in things}


def symbols(
    kind: KindSpec, things: list[DrawnThing], entries: list[EntryHead], answered: Any
) -> list[dict]:
    """The answer's ``symbols`` rebuilt from the draw, for ``interpret.normalise_result``:
    every thing drawn, in its place and in order. Of the model's own list only what it says
    of each is kept."""
    by_id = {e.id: e for e in entries}
    items = [s for s in answered if isinstance(s, dict)] if isinstance(answered, list) else []
    said = {str(s["position"]).strip().lower(): s for s in items if s.get("position")}
    if not said and len(items) == len(things):
        # No places named: the order was asked for, too.
        said = {t.position: s for t, s in zip(things, items, strict=True)}
    places = {p.id: p for p in _places(kind)}
    return [
        {
            "name": by_id[t.entry].label("en"),
            "meaning": said.get(t.position, {}).get("meaning"),
            "photo_index": 0,
            "box": frame(places[t.position], kind.layout, kind.draw.aspect),
            "position": t.position,
        }
        for t in things
    ]


def _places(kind: KindSpec) -> list[PositionSpec]:
    return kind.layout.positions if kind.layout else []
