"""Readings on the admin Conversations page: listed next to the chat turns, with the
question and text joined from ``readings`` and never written to ``audit_log``."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.routes import conversations as routes
from admin_api.schemas import RatingUpdate, ReviewStatusUpdate
from app.core.db_models import AuditLog, Base, Reading, ResponseFeedback, User

_TABLES = [t.__table__ for t in (User, AuditLog, Reading, ResponseFeedback)]
_ADMIN = SimpleNamespace(user_id="admin")
_START = datetime(2026, 1, 1, tzinfo=UTC)

CHAT, ASKED, SILENT, REFUSED, ACCEPTED = 1, 2, 3, 4, 5


def _audit(row_id: int, event_type: str, turn_id: str, **kw) -> AuditLog:
    return AuditLog(
        **{
            "id": row_id,
            "occurred_at": _START + timedelta(minutes=row_id),
            "profile_id": "garden",
            "user_id": "u1",
            "session_id": turn_id,
            "event_type": event_type,
            "detail": json.dumps({"kind": "leaf", "photos": 1, "model": "m"}),
            "turn_id": turn_id,
            **kw,
        }
    )


def _reading(reading_id: str, **kw) -> Reading:
    return Reading(id=reading_id, profile_id="garden", user_id="u1", kind="leaf", **kw)


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add_all(
            [
                User(id="u1", email="a@x", display_name="A"),
                _audit(
                    CHAT,
                    "request_completed",
                    "t1",
                    profile_id="helper",
                    detail="{}",
                    user_message="How much?",
                    response="Ten.",
                ),
                _audit(ASKED, "reading_completed", "r1", response="A long road"),
                _audit(SILENT, "reading_completed", "r2", response="A short path"),
                _audit(
                    REFUSED,
                    "reading_refused",
                    "r3",
                    detail=json.dumps({"kind": "leaf", "reason": "too_dark"}),
                    response="a black picture",
                ),
                _audit(ACCEPTED, "request_accepted", "t1", detail="{}", user_message="How much?"),
                _reading(
                    "r1", question="Will I travel?", narrative="A long road\n\nIt goes north."
                ),
                _reading("r2", narrative="A short path\n\nIt ends at home."),
                _reading("r3", question="Is it ripe?", status="failed"),
            ]
        )
        await session.commit()
        yield session
    await engine.dispose()


async def _list(db, **kw):
    params = {
        "user_id": None,
        "session_id": None,
        "profile_id": None,
        "q": None,
        "event_type": None,
        "rating": None,
        "review_status": None,
        "limit": 50,
        "offset": 0,
        **kw,
    }
    return await routes.list_conversations(**params, _=_ADMIN, db=db)


async def _by_id(db, **kw):
    return {row.id: row for row in await _list(db, **kw)}


class TestList:
    async def test_readings_stand_next_to_chat_turns_newest_first(self, db):
        assert [r.id for r in await _list(db)] == [REFUSED, SILENT, ASKED, CHAT]

    async def test_a_reading_shows_its_question_and_whole_text(self, db):
        rows = await _by_id(db)
        assert rows[ASKED].user_message == "Reading · leaf — Will I travel?"
        assert rows[ASKED].response == "A long road\n\nIt goes north."
        assert rows[ASKED].user_email == "a@x"
        assert rows[SILENT].user_message == "Reading · leaf"

    async def test_a_refusal_says_why(self, db):
        row = (await _by_id(db))[REFUSED]
        assert row.user_message == "Reading · leaf — Is it ripe?"
        assert row.response == "photo_refused: too_dark (a black picture)"

    async def test_a_chat_turn_is_unchanged(self, db):
        row = (await _by_id(db))[CHAT]
        assert (row.user_message, row.response) == ("How much?", "Ten.")

    async def test_a_deleted_reading_leaves_only_its_kind_and_title(self, db):
        await db.execute(delete(Reading).where(Reading.id == "r1"))
        row = (await _by_id(db))[ASKED]
        assert (row.user_message, row.response) == ("Reading · leaf", "A long road")

    async def test_filters(self, db):
        assert [r.id for r in await _list(db, profile_id="garden")] == [REFUSED, SILENT, ASKED]
        assert [r.id for r in await _list(db, profile_id="helper")] == [CHAT]
        assert [r.id for r in await _list(db, event_type="reading_refused")] == [REFUSED]
        assert [r.id for r in await _list(db, event_type="request_completed")] == [CHAT]
        assert len(await _list(db, event_type="all")) == 5

    async def test_search_finds_the_question_and_the_text(self, db):
        assert [r.id for r in await _list(db, q="travel")] == [ASKED]
        assert [r.id for r in await _list(db, q="ends at home")] == [SILENT]
        assert [r.id for r in await _list(db, q="how much")] == [CHAT]

    async def test_an_unreadable_detail_does_not_break_the_page(self, db):
        db.add(_audit(6, "reading_completed", "gone", detail="[1", response="T"))
        await db.commit()
        row = (await _by_id(db))[6]
        assert (row.user_message, row.response) == ("Reading · reading", "T")


class TestNothingIsCopied:
    async def test_the_audit_log_keeps_neither_question_nor_text(self, db):
        await _list(db)
        reviewed = await routes.set_review_status(
            ASKED, ReviewStatusUpdate(status="processed"), caller=_ADMIN, db=db
        )
        rated = await routes.set_rating(ASKED, RatingUpdate(rating=None), caller=_ADMIN, db=db)
        # The row the page gets back still reads like the one in the list.
        for row in (reviewed, rated):
            assert row.user_message == "Reading · leaf — Will I travel?"
            assert row.response == "A long road\n\nIt goes north."
        await db.commit()

        stored = (
            await db.execute(
                select(AuditLog.user_message, AuditLog.response, AuditLog.review_status).where(
                    AuditLog.id == ASKED
                )
            )
        ).one()
        assert tuple(stored) == (None, "A long road", "processed")
