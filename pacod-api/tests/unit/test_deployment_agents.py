"""A deployment's agents: the default agent from the environment, specs from files, and the chat
picker offering only the kinds this app serves."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.api import routes_chat
from app.core import db_models
from scripts import seed_profile, seed_reference_facts

SPEC = {
    "format": "pacod-profile/1",
    "profile_id": "condominium",
    "slug": "condominium",
    "name": "Condominium",
    "description": "Condominium and property law",
    "topic_name": "condominium_bg",
    "topic_description_bg": "Етажна собственост",
    "topic_description_en": "Condominium management",
    "legal_year": 2026,
    "prompt_overrides": {"synthesizer_en": "You advise on condominiums. {directives} {legal_year}"},
}


def test_default_profile_id_defaults_to_starter(monkeypatch):
    monkeypatch.delenv("DEFAULT_PROFILE_ID", raising=False)
    assert db_models._default_profile_id() == "starter"
    monkeypatch.setenv("DEFAULT_PROFILE_ID", "  ")
    assert db_models._default_profile_id() == "starter"


def test_default_profile_id_from_the_environment(monkeypatch):
    monkeypatch.setenv("DEFAULT_PROFILE_ID", "taxes")
    assert db_models._default_profile_id() == "taxes"


@pytest.mark.parametrize("bad", ["Taxes", "-taxes", "taxes-", "tax es", "a" * 64, "taxes;drop"])
def test_default_profile_id_must_be_an_agent_name(monkeypatch, bad):
    monkeypatch.setenv("DEFAULT_PROFILE_ID", bad)
    with pytest.raises(ValueError, match="DEFAULT_PROFILE_ID"):
        db_models._default_profile_id()


def test_spec_from_file(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(SPEC), encoding="utf-8")
    spec = seed_profile.spec_from_file(path)
    assert spec.profile_id == "condominium"
    assert spec.ui_kind == "chat"  # a default the file may leave out
    assert spec.prompt_overrides["synthesizer_en"].startswith("You advise")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"format": "other/1"}, "not a profile spec"),
        ({"colour": "teal"}, "unknown field"),
        ({"legal_year": None}, None),  # present, so not missing; the type is the seed's concern
    ],
)
def test_spec_from_file_refuses(tmp_path, change, message):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({**SPEC, **change}), encoding="utf-8")
    if message is None:
        seed_profile.spec_from_file(path)
        return
    with pytest.raises(ValueError, match=message):
        seed_profile.spec_from_file(path)


def test_spec_from_file_needs_every_required_field(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps({k: v for k, v in SPEC.items() if k != "topic_name"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="missing field.*topic_name"):
        seed_profile.spec_from_file(path)


def test_facts_from_a_deployment_directory(tmp_path):
    (tmp_path / "reference-facts-2026.json").write_text(
        json.dumps([{"fact_key": "fee", "value": "1"}]), encoding="utf-8"
    )
    (tmp_path / "other.json").write_text("[]", encoding="utf-8")
    assert seed_reference_facts.load_facts("condominium", tmp_path) == [
        {"fact_key": "fee", "value": "1"}
    ]


def _profile(pid: str, ui_kind: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=pid,
        slug=pid,
        name=pid,
        short_name_en=None,
        short_name_bg=None,
        short_name_de=None,
        short_name_ru=None,
        legal_year=2026,
        ui_kind=ui_kind,
        release_state="prod",
        dev_version_id=None,
        is_user_visible=True,
    )


@pytest.mark.parametrize("admin", [True, False])
async def test_the_picker_offers_only_served_kinds(monkeypatch, admin):
    from app.services import profiles as profiles_mod

    rows = [
        _profile("taxes", "chat"),
        _profile("garden", "reading"),
        _profile("condominium", "chat"),
        _profile("kiosk", "kiosk"),  # a kind no front end serves
    ]

    async def list_profiles(active_only=True):
        return rows

    async def get_user_profile_ids(user_id):
        return [r.id for r in rows]

    async def get_profiles(ids, redis):
        return rows

    monkeypatch.setattr(profiles_mod, "list_profiles", list_profiles)
    monkeypatch.setattr(profiles_mod, "get_user_profile_ids", get_user_profile_ids)
    monkeypatch.setattr(profiles_mod, "get_profiles", get_profiles)
    monkeypatch.setattr(routes_chat, "get_redis", lambda: None)

    class Auth:
        async def authenticate(self, authorization):
            return SimpleNamespace(user_id="u1", is_admin=lambda: admin)

    creds = SimpleNamespace(credentials="t")
    listed = await routes_chat.list_my_profiles(credentials=creds, auth=Auth())
    # Reading agents are listed too: the reading front ends pick them out by ui_kind
    # (the chat front end filters them away).
    assert [p.id for p in listed] == ["taxes", "garden", "condominium"]
