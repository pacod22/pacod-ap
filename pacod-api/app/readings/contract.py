"""Look first, then read: the part of a vision call that is the engine's, not the agent's.

A reading kind's prompt is the agent's. What the engine has to be able to rely on is
appended here, after the prompt, from the kind's spec: which things lie where
(``layout``), when to turn the photo down (``refusals``), and which of the library's
entries a thing is (``library``). A kind with none of these gets nothing appended and
is answered for as before.

One call does it all. The model writes what it sees *before* it decides, then either a
refusal or the reading: a second call to check the photo would double the wait and the
cost of every good photo to save half the cost of a bad one.

``judge`` is the engine's own look at the answer. The model's verdict is not taken on
trust where it can be checked: a reading whose ``seen`` does not have each position of
the layout exactly once is a refusal, whatever the model decided. Everything else that
is merely odd is logged and let through, as ``interpret.normalise_result`` does: the
call is paid for by then.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from app.core.logging import get_logger
from app.readings.library import EntryHead
from app.readings.spec import LAYOUT_REFUSAL, KindSpec

log = get_logger(__name__)

# The code of the ``error`` event and what ``ReadingOut.error`` says of a refused reading.
REFUSED_CODE = "photo_refused"
# A position the model may name for a thing that lies at none of the layout's.
EXTRA = "extra"
_ERROR_PREFIX = "refused:"
_MAX_DETAIL = 240


@dataclass(frozen=True)
class Refusal:
    """``reason`` is one of the kind's refusal keys, or "" when the model named none."""

    reason: str
    detail: str = ""


@dataclass(frozen=True)
class Seen:
    position: str
    entry: str | None = None
    reversed: bool | None = None


@dataclass(frozen=True)
class Verdict:
    refusal: Refusal | None = None
    # By position; empty when the answer had none (or the kind asks for none).
    seen: dict[str, Seen] = field(default_factory=dict)


def applies(kind: KindSpec) -> bool:
    return bool(kind.refusals or kind.layout or kind.library)


def contract_block(kind: KindSpec, entries: list[EntryHead], language: str) -> str:
    """What the engine appends to the kind's prompt; "" when it asks for nothing.
    ``language`` is the name the prompt uses ("German")."""
    if not applies(kind):
        return ""
    seen_keys = ['"position"'] if kind.layout else []
    example = [f'"position": "{kind.layout.positions[0].id}"'] if kind.layout else []
    if entries:
        seen_keys += ['"entry"', '"reversed"']
        example += [f'"entry": "{entries[0].id}"', '"reversed": false']
    if not seen_keys:
        example = ['"thing": "one or two words"']

    out = [
        "",
        "LOOK FIRST — this comes before the reading, and adds to the shape above",
        '  Begin the JSON object with "seen", written before every other key: one item for',
        "  each thing that was laid out to be read. Leave out whatever else is in the picture.",
        "",
        f'  "seen": [{{{", ".join(example)}}}]',
        "",
    ]
    if kind.layout:
        ids = ", ".join(f'"{p.id}"' for p in kind.layout.positions)
        out.append("  The places, as fractions of the picture (x, y is the top-left corner):")
        for p in kind.layout.positions:
            label = p.label.get("en") or next(iter(p.label.values()), p.id)
            out.append(f"    {p.id} — {label}: x {p.x:g}, y {p.y:g}, w {p.w:g}, h {p.h:g}")
        out += [
            f'  "position" is one of {ids},',
            "  by where the thing lies in relation to the others: the whole pattern may be smaller,",
            f'  shifted or slightly turned. Use "{EXTRA}" for one that lies at none of them.',
        ]
    if entries:
        out += [
            '  "entry" is its id from THE LIST, or "unknown" when you cannot tell which one it is.',
            '  "reversed" is true when it lies upside down in the picture.',
        ]
    out += ["  Look at each one by itself; never fill a gap with a guess.", ""]

    if kind.refusals:
        keys = ", ".join(f'"{r.key}"' for r in kind.refusals)
        out += [
            '  Then decide. If one of these is true, do not read. Reply with "seen" and "refused" only:',
            '    "refused": {"reason": "<key>", "detail": "one short sentence: what you see that is wrong"}',
            *(f"    {r.key} — {r.when}" for r in kind.refusals),
            f'  "reason" is one of {keys}.',
            f'  "detail" is written in {language}, for the person who took the picture.',
            "  Do not refuse for anything else: a slightly crooked, dim or soft picture in which",
            "  everything can still be told is good enough.",
            "",
            "  Otherwise go on with the shape above.",
        ]
    if seen_keys:
        keys = (
            " and ".join([", ".join(seen_keys[:-1]), seen_keys[-1]])
            if seen_keys[1:]
            else seen_keys[0]
        )
        each = (
            "one item for each place, in their order" if kind.layout else "one item for each thing"
        )
        out += [
            f'  "symbols" then has {each}, and each',
            f'  item also has {keys}, the same as in "seen".',
        ]
    if entries:
        out += ["", "  THE LIST (id — name — what it speaks of)"]
        out += [
            f"    {e.id} — {e.label('en')}" + (f" — {e.brief}" if e.brief else "") for e in entries
        ]
    return "\n".join(out) + "\n"


def judge(kind: KindSpec, data: dict) -> Verdict:
    """Whether the answer is a refusal, and what it says lies where. Never raises."""
    seen = _seen(data.get("seen"))
    by_position = {s.position: s for s in seen or []}
    if not kind.refusals:
        return Verdict(seen=by_position)

    refused = data.get("refused")
    if refused:
        reason, detail = "", ""
        if isinstance(refused, dict):
            reason = str(refused.get("reason") or "").strip().lower()
            detail = _detail(refused.get("detail"))
        elif isinstance(refused, str):
            reason = refused.strip().lower()
        if kind.refusal(reason) is None:
            log.warning("reading_refusal_unknown_reason", kind=kind.id, reason=reason[:64])
            reason = ""
        return Verdict(Refusal(reason, detail), by_position)

    if kind.layout is not None:
        if seen is None:
            # E.g. a prompt override that talks the model out of it: the reading stands.
            log.warning("reading_seen_missing", kind=kind.id)
        else:
            laid = [s.position for s in seen if s.position in kind.layout.position_ids]
            if sorted(laid) != sorted(kind.layout.position_ids):
                log.info("reading_layout_incomplete", kind=kind.id, seen=laid)
                return Verdict(Refusal(LAYOUT_REFUSAL), by_position)
    return Verdict(seen=by_position)


def _seen(value) -> list[Seen] | None:
    """The answer's ``seen``, or None when it is missing or not of this shape."""
    if not isinstance(value, list):
        return None
    out = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("position"), str):
            continue
        entry = item.get("entry")
        turned = item.get("reversed")
        out.append(
            Seen(
                position=item["position"].strip().lower(),
                entry=entry.strip() if isinstance(entry, str) else None,
                reversed=turned if isinstance(turned, bool) else None,
            )
        )
    return out or (None if value else [])


def _detail(value) -> str:
    return " ".join(value.split())[:_MAX_DETAIL].strip() if isinstance(value, str) else ""


# --------------------------------------------------------------------------- #
# A refusal in ``readings.error``: the row is ``failed``, and this says why
# --------------------------------------------------------------------------- #
def encode_refusal(refusal: Refusal) -> str:
    payload = {"reason": refusal.reason, "detail": refusal.detail}
    return _ERROR_PREFIX + json.dumps(payload, ensure_ascii=False)


def decode_refusal(error: str | None) -> Refusal | None:
    """The refusal a row's ``error`` holds, None for any other error."""
    if not error or not error.startswith(_ERROR_PREFIX):
        return None
    try:
        data = json.loads(error[len(_ERROR_PREFIX) :])
        return Refusal(str(data["reason"]), str(data.get("detail") or ""))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def error_text(error: str | None) -> str | None:
    """A row's ``error`` for a person: a refusal as ``photo_refused: <reason>``."""
    refusal = decode_refusal(error)
    if refusal is None:
        return error
    text = f"{REFUSED_CODE}: {refusal.reason or 'other'}"
    return f"{text} ({refusal.detail})" if refusal.detail else text
