"""Deleting an account must take its readings (rows AND photo/audio files) with it.

``readings.user_id`` has no foreign key, so nothing cascades: these tests pin the
explicit purge in account deletion and the reaper's orphan sweeps behind it.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.db_models import Base, Reading, ReadingPhoto, User
from app.readings import purge, reaper, storage

_TABLES = [m.__table__ for m in (User, Reading, ReadingPhoto)]


@pytest.fixture
def readings_root(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "reading_storage_dir", str(tmp_path))
    return tmp_path


@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=_TABLES))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def scope(maker, monkeypatch):
    """Point the reaper's ``session_scope`` at the in-memory database."""

    @asynccontextmanager
    async def _scope():
        async with maker() as db:
            yield db
            await db.commit()

    monkeypatch.setattr(reaper, "session_scope", _scope)
    return _scope


_photo_ids = iter(range(1, 10_000))


def _reading(db, user_id: str, reading_id: str, profile_id: str = "garden") -> None:
    """One reading with a photo row AND a photo file on disk."""
    db.add(Reading(id=reading_id, profile_id=profile_id, user_id=user_id, kind="leaf"))
    path = storage.photo_path(profile_id, reading_id, 0)
    storage.write_bytes(path, b"jpeg")
    db.add(
        ReadingPhoto(
            id=next(_photo_ids),
            reading_id=reading_id,
            profile_id=profile_id,
            slot=0,
            path=str(path),
        )
    )


async def _reading_ids(db) -> set[str]:
    return set((await db.execute(select(Reading.id))).scalars().all())


async def _photo_count(db) -> int:
    return len((await db.execute(select(ReadingPhoto.id))).scalars().all())


class TestDeleteUserReadings:
    async def test_removes_only_that_users_rows_and_files(self, maker, readings_root):
        async with maker() as db:
            db.add_all(
                [
                    User(id="u1", email="a@x", display_name="A"),
                    User(id="u2", email="b@x", display_name="B"),
                ]
            )
            _reading(db, "u1", "r1")
            _reading(db, "u1", "r2", profile_id="other")
            _reading(db, "u2", "r3")
            await db.commit()

            keys = await purge.delete_user_readings(db, "u1")
            await db.commit()
            purge.delete_files(keys)

            assert sorted(keys) == [("garden", "r1"), ("other", "r2")]
            assert await _reading_ids(db) == {"r3"}
            assert await _photo_count(db) == 1
        assert not storage.reading_dir("garden", "r1").exists()
        assert not storage.reading_dir("other", "r2").exists()
        assert storage.reading_dir("garden", "r3").exists()

    async def test_does_not_commit_so_a_rollback_keeps_everything(self, maker, readings_root):
        async with maker() as db:
            db.add(User(id="u1", email="a@x", display_name="A"))
            _reading(db, "u1", "r1")
            await db.commit()

            await purge.delete_user_readings(db, "u1")
            await db.rollback()

            assert await _reading_ids(db) == {"r1"}
        # Files are only removed by delete_files, after the caller commits.
        assert storage.reading_dir("garden", "r1").exists()

    async def test_user_without_readings_is_a_no_op(self, maker, readings_root):
        async with maker() as db:
            assert await purge.delete_user_readings(db, "nobody") == []


class TestAdminDeleteUser:
    async def test_account_deletion_takes_the_readings_with_it(
        self, maker, readings_root, monkeypatch
    ):
        from admin_api.routes import users as users_routes
        from admin_api.services import identity_admin

        deleted_at_pacod_id: list[str] = []

        async def fake_delete_account(caller, account_id):
            deleted_at_pacod_id.append(account_id)

        # The account itself is pacod-id's; the readings are this app's to delete.
        monkeypatch.setattr(identity_admin, "delete_account", fake_delete_account)

        async with maker() as db:
            db.add(User(id="u1", email="a@x", display_name="A"))
            _reading(db, "u1", "r1")
            await db.commit()

            class Caller:
                user_id = "admin"

                def is_superuser(self) -> bool:
                    return False

            await users_routes.delete_user("u1", caller=Caller(), session=db)

            assert deleted_at_pacod_id == ["u1"]
            assert await db.get(User, "u1") is None
            assert await _reading_ids(db) == set()
            assert await _photo_count(db) == 0
        assert not storage.reading_dir("garden", "r1").exists()


class TestReaperOrphanSweeps:
    async def test_orphaned_owner_readings_are_deleted(self, maker, scope, readings_root):
        async with maker() as db:
            db.add(User(id="alive", email="a@x", display_name="A"))
            _reading(db, "alive", "keep")
            _reading(db, "gone", "orphan")  # user row already deleted
            await db.commit()

        assert await reaper.sweep_orphaned_owners() == 1

        async with maker() as db:
            assert await _reading_ids(db) == {"keep"}
        assert not storage.reading_dir("garden", "orphan").exists()
        assert storage.reading_dir("garden", "keep").exists()

    async def test_old_directories_without_a_row_are_removed(self, maker, scope, readings_root):
        async with maker() as db:
            db.add(User(id="u1", email="a@x", display_name="A"))
            _reading(db, "u1", "has-row")
            await db.commit()
        storage.write_bytes(storage.photo_path("garden", "no-row", 0), b"jpeg")
        old = (datetime.now(UTC) - timedelta(days=2)).timestamp()
        for rid in ("has-row", "no-row"):
            os.utime(storage.reading_dir("garden", rid), (old, old))

        assert await reaper.sweep_orphaned_dirs(now=datetime.now(UTC)) == 1
        assert not storage.reading_dir("garden", "no-row").exists()
        assert storage.reading_dir("garden", "has-row").exists()

    async def test_a_fresh_upload_is_never_treated_as_an_orphan(self, maker, scope, readings_root):
        # Uploads write their files BEFORE inserting the row.
        storage.write_bytes(storage.photo_path("garden", "uploading", 0), b"jpeg")

        assert await reaper.sweep_orphaned_dirs(now=datetime.now(UTC)) == 0
        assert storage.reading_dir("garden", "uploading").exists()

    async def test_missing_storage_root_is_fine(self, scope, monkeypatch, tmp_path):
        monkeypatch.setattr(get_settings(), "reading_storage_dir", str(tmp_path / "absent"))
        assert await reaper.sweep_orphaned_dirs(now=datetime.now(UTC)) == 0
