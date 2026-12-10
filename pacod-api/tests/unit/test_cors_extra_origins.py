"""CORS_EXTRA_ORIGINS: a deployment's other sites, allowed beside the public origin."""

from __future__ import annotations

from app.core.config import Settings


def test_extra_origins_are_a_list_of_origins():
    s = Settings(cors_extra_origins=" https://example.org/, ,https://www.example.net ")
    assert s.cors_extra_origin_list() == ["https://example.org", "https://www.example.net"]
    assert Settings(cors_extra_origins="").cors_extra_origin_list() == []
