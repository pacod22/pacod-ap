"""The gateway configurations in deploy/pacod-gw: which prices are pinned, what an import keeps, and
how scripts/gw_bootstrap.py writes them (--author, --author-live).

The gateway reports a price nobody confirmed for 30 days, and its sync of model data confirms only
models that a price list knows. The mock's own model names are in none, so those prices are pinned.
A real provider's price must not be: the sync would then never update it.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONFIGS = ROOT / "deploy" / "pacod-gw"
MOCK_MODELS = {"claude-mock", "gpt-mock"}


def _prices_in_effect(env: str) -> dict[str, tuple[str, bool]]:
    """Each model's name with the id it has at its provider, and whether its price is pinned."""
    path = CONFIGS / f"platform-config.{env}.json"
    if not path.exists():
        pytest.skip("deploy/ is not in the image: runs from the checkout (CI)")
    objects = json.loads(path.read_text(encoding="utf-8"))["objects"]
    models = {o["id"]: o["doc"] for o in objects if o["kind"] == "model"}
    return {
        models[o["parent"]]["name"]: (
            models[o["parent"]]["upstream_id"],
            o["doc"].get("pinned", False),
        )
        for o in objects
        if o["kind"] == "price" and o["doc"]["status"] == "active"
    }


def test_dev_pins_exactly_the_prices_no_list_can_confirm():
    prices = _prices_in_effect("dev")
    assert {name for name, (_, pinned) in prices.items() if pinned} == {
        name for name, (upstream, _) in prices.items() if upstream in MOCK_MODELS
    }
    assert any(pinned for _, pinned in prices.values())


def test_live_pins_no_price():
    prices = _prices_in_effect("live")
    assert prices
    assert not [name for name, (_, pinned) in prices.items() if pinned]


class _Gateway:
    """The management API's export, and the configuration an import sends."""

    def __init__(self, status: int, objects: list[dict]):
        self.status, self.objects, self.sent = status, objects, []

    def try_call(self, method, path, body=None):
        assert (method, path) == ("GET", "/system/config-export")
        return self.status, {"objects": self.objects} if self.status == 200 else "refused"

    def call(self, method, path, body=None):
        assert method == "POST" and path.startswith("/system/config-import")
        self.sent.append(body)
        return {"created": [], "updated": ["p1"], "refused": []}


def _script(root: Path):
    """scripts/gw_bootstrap.py, its messages' paths relative to ``root``."""
    script = ROOT / "scripts" / "gw_bootstrap.py"
    if not script.exists():
        pytest.skip("scripts/ is not in the image: runs from the checkout (CI)")
    spec = importlib.util.spec_from_file_location("gw_bootstrap_under_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = root
    return module


def _imported_prices(tmp_path, gateway: _Gateway) -> dict[str, dict]:
    module = _script(tmp_path)
    path = tmp_path / "config.json"
    objects = [{"id": i, "kind": "price", "doc": {"input": 1.0}} for i in ("p1", "p2")]
    path.write_text(json.dumps({"objects": objects}), encoding="utf-8")
    module.import_config(gateway, path)
    dry, real = gateway.sent
    assert dry == real
    return {o["id"]: o["doc"] for o in real["objects"]}


def test_an_import_keeps_the_gateways_confirmations(tmp_path):
    held = [
        {
            "id": "p1",
            "kind": "price",
            "doc": {"input": 1.0, "confirmed_at": "2027-01-02T03:00:00Z"},
        },
        {"id": "p2", "kind": "price", "doc": {"input": 1.0}},
        {"id": "m1", "kind": "model", "doc": {}},
    ]
    assert _imported_prices(tmp_path, _Gateway(200, held)) == {
        "p1": {"input": 1.0, "confirmed_at": "2027-01-02T03:00:00Z"},
        "p2": {"input": 1.0},
    }


def test_an_import_without_an_export_goes_on(tmp_path):
    assert _imported_prices(tmp_path, _Gateway(403, [])) == {
        "p1": {"input": 1.0},
        "p2": {"input": 1.0},
    }


MODEL = ("anthropic/claude-sonnet-5-5", "anthropic", "claude-sonnet-5-5", "preset", 2.0, 10.0)


class _Authoring:
    """A development gateway with one model, whose price changed once: newest version first."""

    def __init__(self, current: dict):
        self.prices = [
            {"version": 2, "in_effect": True, "currency": "USD", "pinned": True, **current},
            {"version": 1, "in_effect": False, "currency": "USD", "input": 9.0, "output": 9.0},
        ]
        self.calls: list[tuple] = []

    def items(self, path):
        return [{"id": "m1", "name": MODEL[0], "version": 1}] if path == "/models" else []

    def call(self, method, path, body=None):
        self.calls.append((method, path))
        if path == "/models/m1/prices":
            return self.prices
        return {"id": "m1", "state": "active"}


@pytest.mark.parametrize(("cache_read", "writes"), [(0.1, False), (0.2, True)])
def test_authoring_compares_with_the_price_in_effect(tmp_path, cache_read, writes):
    module = _script(tmp_path)
    module.MODELS = [MODEL]
    rates = {"input": 2.0, "output": 10.0, "cache_read": cache_read, "cache_write_5m": 2.5}
    gateway = _Authoring(rates)
    module.converge_models(
        gateway, "org", {"anthropic": "p1"}, lambda family, upstream: "claude-mock"
    )
    assert (("PUT", "/models/m1/price") in gateway.calls) is writes
    assert ("POST", "/models/m1/price/pin") not in gateway.calls


class _Exporting:
    def __init__(self, exported_at: str):
        self.exported_at = exported_at

    def call(self, method, path, body=None):
        assert (method, path) == ("GET", "/system/config-export")
        active = {"status": "active", "pinned": True, "confirmed_at": self.exported_at}
        past = {"status": "superseded", "pinned": True}
        return {
            "exported_at": self.exported_at,
            "config_version": 1,
            "objects": [
                {"id": "m1", "kind": "model", "name": MODEL[0], "doc": {"provider_id": "p1"}},
                {"id": "c1", "kind": "price", "parent": "m1", "doc": active},
                {"id": "c2", "kind": "price", "parent": "m1", "doc": past},
            ],
        }


def test_an_export_without_news_leaves_the_file(tmp_path):
    module = _script(tmp_path)
    path = tmp_path / "config.json"
    module.export(_Exporting("2027-01-01T00:00:00Z"), path)
    written = path.read_text(encoding="utf-8")
    prices = [o["doc"] for o in json.loads(written)["objects"] if o["kind"] == "price"]
    assert prices == [{"status": "active", "pinned": True}, {"status": "superseded"}]
    module.export(_Exporting("2027-01-02T00:00:00Z"), path)
    assert path.read_text(encoding="utf-8") == written


class _Providers:
    def __init__(self, held: list[dict], keys: list[dict]):
        self.held, self.keys, self.sent = held, keys, []

    def items(self, path):
        return self.held if path == "/providers" else self.keys

    def call(self, method, path, body=None):
        assert (method, path) == ("POST", "/system/config-import")
        self.sent.append(body)
        return {"created": [], "updated": [], "refused": []}


def test_the_live_providers_keep_their_ids(tmp_path):
    module = _script(tmp_path)
    path = tmp_path / "live.json"
    provider = {"id": "p1", "kind": "provider", "name": "anthropic", "doc": {}}
    path.write_text(json.dumps({"objects": [provider, {"id": "m1", "kind": "model"}]}))
    mock = {"id": "x", "name": "mock-anthropic"}
    left = {"id": "p1", "name": "anthropic"}  # by a run that was interrupted
    for held, keys in (([mock], [{"id": "k"}]), ([mock, left], [])):
        gateway = _Providers(held, keys)
        module.restore_live_providers(gateway, path)
        assert [sent["objects"] for sent in gateway.sent] == [[provider]]


@pytest.mark.parametrize(("held_id", "keys"), [("other", []), ("p1", [{"id": "k"}])])
def test_a_gateway_with_real_providers_is_left_alone(tmp_path, held_id, keys):
    """Authoring deletes the live providers at the end, and their keys with them."""
    module = _script(tmp_path)
    path = tmp_path / "live.json"
    provider = {"id": "p1", "kind": "provider", "name": "anthropic", "doc": {}}
    path.write_text(json.dumps({"objects": [provider]}))
    gateway = _Providers([{"id": held_id, "name": "anthropic"}], keys)
    with pytest.raises(SystemExit):
        module.restore_live_providers(gateway, path)
    assert not gateway.sent
