"""The gateway configurations in deploy/pacod-gw: which prices are pinned, and what an import keeps.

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


def _imported_prices(tmp_path, gateway: _Gateway) -> dict[str, dict]:
    script = ROOT / "scripts" / "gw_bootstrap.py"
    if not script.exists():
        pytest.skip("scripts/ is not in the image: runs from the checkout (CI)")
    spec = importlib.util.spec_from_file_location("gw_bootstrap_under_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = tmp_path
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
