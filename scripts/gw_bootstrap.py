#!/usr/bin/env python3
"""Bootstrap the platform's gateway (pacod-gw) for pacod-ap.

    python3 -I scripts/gw_bootstrap.py [--env dev|live]          (make gw-bootstrap)
    python3 -I scripts/gw_bootstrap.py --env dev --author        (re-author the dev config)

Standard library only, so it runs on any host with Python 3.11+ and no virtualenv. Idempotent:
every step checks what is there first. It prints names and ids, never a secret.

Where it runs: development on this host, which reaches the development gateway on its published
ports and pacod-id's issuer on 127.0.0.1:8070. A server publishes neither the data plane nor the
management API, which listens on pacod-admin-net only, so `make gw-bootstrap GW_ENV=live` runs
this script in a one-shot container on pacod-net and pacod-admin-net, where the live defaults
below are the gateway's names.

What it does, in order:

1. An admin credential for the management API. GW_ADMIN_TOKEN from pacod-api/.env.gateway when
   it still works. Otherwise, with --env dev only, it signs in at pacod-id as the bootstrap
   admin (PID_BOOTSTRAP_ADMIN_* in deploy/secrets/id.env) through the development client
   gw-smoke, and makes a platform-admin token (a pacod-id service account, `pidt_…`) for the
   next runs. With --env live, create one in the console (Platform, Access, Admin tokens; role
   platform_admin) and store it: make secret-set FILE=pacod-api/.env.gateway NAME=GW_ADMIN_TOKEN
2. The configuration: deploy/pacod-gw/platform-config.<env>.json through
   POST /system/config-import, as a dry run first; nothing is applied if anything is refused.
   Objects keep their ids, so a second import updates in place and never deletes. Then Azure
   OpenAI, when deploy/secrets/providers.env names a resource (AZURE_OPENAI_ENDPOINT, or `mock`
   for gw-mock's emulation; AZURE_OPENAI_DEPLOYMENTS; AZURE_OPENAI_API_KEY): the provider azure
   from the gateway's preset, its key, and a model azure/<deployment> for each deployment,
   active and granted. A deployment the probe does not find, or without a price, stays a draft.
3. Provider credentials, which an export never holds: the mock's fixed development secret, or
   each provider's key from deploy/secrets/providers.env (OPENAI_API_KEY, ANTHROPIC_API_KEY,
   GEMINI_API_KEY, DEEPSEEK_API_KEY, GLM_API_KEY; AZURE_OPENAI_API_KEY for azure). A provider
   of another name takes its family's key only at that family's own address. A provider that
   already has a current credential keeps it unless --rotate-credentials.
4. The registered agents of AGENTS (runbook §21.3): the fallback agent pacod-ap, which every
   call of pacod-ap's services names (x-gw-agent-id) when it is no profile's own. A missing one
   is created; one that exists is never changed (an operator's kill switch and narrowing stay).
   A gateway without agents (before pacod-gw's tools and agents) skips this, and the keys stay
   unbound. admin-api registers the profiles as agents and binds them to the same keys
   (python -m admin_api.services.gateway_agent_sync once, which make gw-bootstrap runs next).
5. One gateway key (`pgw_…`) per service that calls the gateway, in the workspace pacod/pacod,
   checked with GET /v1/models (as its first agent of KEY_AGENTS, x-gw-agent-id) and issued
   again when it is refused (401; a 403 is an answer about the agent, not the key). Each is
   bound to its KEY_AGENTS and KEY_BUNDLES, added to what it has (a read, then a replace at the
   version read): nothing is ever unbound. A key issued again keeps the settings of the one it
   replaces, or a sibling's agents, so the profiles' bindings survive. The workers' keys get a
   daily spend cap (a workspace limit on the key). Written to pacod-api/.env.gateway.
6. admin-api's management tokens, admin tokens with one role on the platform workspace:
   GATEWAY_REPORT_TOKEN (viewer: usage reports) and GATEWAY_ADMIN_TOKEN (workspace_admin:
   per-user quota overrides, the profiles' agents); and the workspace's ids, GATEWAY_ORG_ID /
   GATEWAY_WORKSPACE_ID.

ROLLOUT ORDER: deploy pacod-ap's services from the same commit BEFORE running this. Once a key
is bound to [pacod-ap], a call that names another agent is refused (403), and an older
pacod-ap names its profile in the body (gateway.agent_id) with no header: every profile turn,
the loop's and the newsletter's included, would fail until the new services run.

--author converges the development gateway on the platform's objects through the API (one
mock provider per family, made from the family's preset; pacod's model ids with their live
capability presets and prices; organisation and workspace; grants; limits) and writes them to
platform-config.dev.json. --author-live makes platform-config.live.json from the same models
on the real providers. Both write only the platform's objects, never another organisation's or
gw-smoke's leftovers. That is how the two files were made.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.cookies
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATEWAY_ENV = ROOT / "pacod-api" / ".env.gateway"
ID_ENV = ROOT / "deploy" / "secrets" / "id.env"
PROVIDERS_ENV = ROOT / "deploy" / "secrets" / "providers.env"
CONFIG = ROOT / "deploy" / "pacod-gw" / "platform-config.{env}.json"

DEFAULTS = {
    # The management API, the data plane and the issuer as this host reaches them.
    "dev": {
        "admin_url": "http://127.0.0.1:18081",
        "data_url": "http://127.0.0.1:18080",
        "issuer": "http://127.0.0.1:8070",
    },
    # As a container on pacod-net and pacod-admin-net reaches them (make gw-bootstrap runs it in
    # one). Live never signs in: it uses the stored GW_ADMIN_TOKEN.
    "live": {
        "admin_url": "http://pacod-gw-admin:8081",
        "data_url": "http://pacod-gw:8080",
        "issuer": None,
    },
}

ORG = "pacod"
WORKSPACE = "pacod"
# What a call carries in gateway.tags (plan, Phase 4): the axes of the app's own analytics.
TAG_KEYS = ["purpose", "site", "profile", "variant"]

# The services that call the gateway, the variable each one's key is stored under, and a
# daily spend cap in USD for the unattended ones (None: no cap; the users' limits apply).
SERVICES = [
    ("pacod-api", "GATEWAY_KEY_API", None),
    ("pacod-admin-api", "GATEWAY_KEY_ADMIN_API", None),
    ("pacod-loop", "GATEWAY_KEY_LOOP", 20.0),
    ("pacod-newsletter", "GATEWAY_KEY_NEWSLETTER", 5.0),
]

# The registered agent pacod-ap's services speak for outside a profile, and for a profile that
# is no agent of its own (yet): GATEWAY_FALLBACK_AGENT in pacod-api's settings. The profiles'
# own agents are admin-api's (admin_api/services/gateway_agent_sync.py), never this script's.
FALLBACK_AGENT = "pacod-ap"
# The agents this script registers: (name, display name, description).
AGENTS = [
    (
        FALLBACK_AGENT,
        "pacod-ap",
        "pacod-ap's services: calls outside a profile, and profiles that are no agent of their "
        "own (gw_bootstrap.py)",
    ),
]
# Key name -> the registered agents it speaks for (added, never removed). A key with agents is
# probed as the first of them.
KEY_AGENTS: dict[str, list[str]] = {name: [FALLBACK_AGENT] for name, _var, _cap in SERVICES}
# Key name -> the workspace's tool bundles it may call on /mcp (added, never removed).
KEY_BUNDLES: dict[str, list[str]] = {}
# What a key issued again copies from the one it replaces. Not expires_at (a key that expired
# would be issued dead) nor status.
KEY_SETTINGS = (
    "allowed_modes",
    "allowed_models",
    "allowed_templates",
    "require_template",
    "usage_policy",
    "rate_class",
    "inspect",
    "max_concurrency",
    "tool_bundles",
    "agents",
    "user_token_audiences",
)
AGENT_HEADER = "x-gw-agent-id"

# Provider name -> where its credential comes from. The mock accepts any secret.
MOCK_SECRET = "mock-provider-development-secret"
PROVIDER_KEYS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "glm": "GLM_API_KEY",
}

# The id the development client gw-smoke signs in with (pacod-id.local.toml).
SMOKE_CLIENT = "gw-smoke"
SMOKE_REDIRECT = "http://127.0.0.1:13999/callback"


def say(msg: str) -> None:
    print(f"gw-bootstrap: {msg}", flush=True)


def fail(msg: str) -> None:
    print(f"gw-bootstrap: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


# ---- env files ---------------------------------------------------------------------------


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        out[name.strip()] = value.strip().strip('"').strip("'")
    return out


def write_env(path: Path, updates: dict[str, str]) -> None:
    """Replace or append NAME=value lines, keeping every other line; 0600."""
    old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines, done = [], set()
    for line in old:
        name = (
            line.split("=", 1)[0].strip()
            if "=" in line and not line.lstrip().startswith("#")
            else None
        )
        if name in updates:
            lines.append(f"{name}={updates[name]}")
            done.add(name)
        else:
            lines.append(line)
    if not old:
        lines.append(
            "# The platform's gateway credentials (scripts/gw_bootstrap.py). Never commit."
        )
    lines += [f"{n}={v}" for n, v in updates.items() if n not in done]
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


# ---- HTTP ---------------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def request(method: str, url: str, *, token: str | None = None, body=None, form=None, headers=None):
    """(status, parsed body or text, response headers). Never raises on an HTTP status."""
    data, hdrs = None, dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with _opener.open(req, timeout=60) as r:
            status, raw, rh = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        status, raw, rh = e.code, e.read(), e.headers
    except urllib.error.URLError as e:
        fail(f"{method} {url}: {e.reason}")
    text = raw.decode("utf-8", "replace")
    try:
        parsed = json.loads(text) if text else None
    except json.JSONDecodeError:
        parsed = text
    return status, parsed, rh


class Api:
    """The management API, /api/v1, as one principal."""

    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/") + "/api/v1"
        self.token = token

    def call(self, method: str, path: str, body=None, ok=(200, 201, 204)):
        status, data, _ = request(method, self.base + path, token=self.token, body=body)
        if status not in ok:
            fail(f"{method} {path} answered {status}: {short(data)}")
        return data

    def try_call(self, method: str, path: str, body=None):
        status, data, _ = request(method, self.base + path, token=self.token, body=body)
        return status, data

    def items(self, path: str) -> list[dict]:
        data = self.call("GET", path)
        if isinstance(data, dict):
            for key in ("items", "data", "results"):
                if isinstance(data.get(key), list):
                    return data[key]
        return data if isinstance(data, list) else []

    def find(self, path: str, name: str) -> dict | None:
        return next((o for o in self.items(path) if o.get("name") == name), None)

    def all(self, path: str) -> list[dict] | None:
        """Every object of a list, following its pages (`next_cursor`); None on a 404."""
        out: list[dict] = []
        cursor = None
        while True:
            sep = "&" if "?" in path else "?"
            page = f"{path}{sep}limit=500" + (
                f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""
            )
            status, data = self.try_call("GET", page)
            if status == 404:
                return None
            if status != 200:
                fail(f"GET {path} answered {status}: {short(data)}")
            out += data.get("items", []) if isinstance(data, dict) else (data or [])
            cursor = data.get("next_cursor") if isinstance(data, dict) else None
            if not cursor:
                return out


def probe(method: str, url: str, token: str, headers: dict | None = None) -> int:
    """The status a credential gets, waiting out the gateway's 503 (identity_unavailable: its copy
    of pacod-id's feed is stale, e.g. while pacod-id or its database restarts) for up to a minute.
    Only 401 and 403 mean the credential itself is refused (a gateway key: only 401, key_alive)."""
    import time

    for _ in range(30):
        status, _, _ = request(method, url, token=token, headers=headers)
        if status not in (502, 503, 504):
            return status
        time.sleep(2)
    fail(f"{url} keeps answering {status}: is the gateway (and pacod-id) up?")


def refused(status: int) -> bool:
    if status in (401, 403):
        return True
    if status != 200:
        fail(f"unexpected answer {status} while checking a stored credential; nothing changed")
    return False


def key_alive(status: int) -> bool:
    """A gateway key's probe: only 401 means the key is dead. 200 is an answer, and so is 403,
    which is about the agent the probe named (registered and not yet bound to the key, or
    disabled), not about the key. refused() stays for the management tokens."""
    if status == 401:
        return False
    if status not in (200, 403):
        fail(f"unexpected answer {status} while checking a stored key; nothing changed")
    return True


def short(data) -> str:
    text = data if isinstance(data, str) else json.dumps(data)
    return text[:300]


# ---- signing in ---------------------------------------------------------------------------


def oidc_sign_in(issuer: str, email: str, password: str) -> str:
    """An access token for the bootstrap admin: the code flow of the public development client
    gw-smoke walked without a browser, as pacod-gw's gw-smoke does (testkit/src/oidc.rs)."""
    issuer = issuer.rstrip("/")
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    state = secrets.token_hex(16)
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": SMOKE_CLIENT,
            "redirect_uri": SMOKE_REDIRECT,
            "scope": "openid email profile offline_access",
            "state": state,
            "nonce": secrets.token_hex(16),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    status, _, headers = request("GET", f"{issuer}/oidc/authorize?{query}")
    to = headers.get("Location", "")
    flow = urllib.parse.parse_qs(urllib.parse.urlparse(urllib.parse.urljoin(issuer, to)).query).get(
        "flow", [None]
    )[0]
    if not flow:
        fail(
            f"pacod-id at {issuer} did not start a sign-in ({status}); is the gw-smoke client configured?"
        )
    jar = http.cookies.SimpleCookie()
    for value in headers.get_all("Set-Cookie") or []:
        jar.load(value)
    cookie = "; ".join(f"{k}={m.value}" for k, m in jar.items())
    status, step, _ = request(
        "POST",
        f"{issuer}/ui-api/v1/flows/{flow}/password",
        body={"email": email, "password": password},
        # The pages' API answers its own origin only.
        headers={"Cookie": cookie, "Origin": issuer},
    )
    if not isinstance(step, dict) or step.get("next") != "redirect":
        message = step.get("error", {}).get("message") if isinstance(step, dict) else step
        fail(f"signing in as the bootstrap admin failed ({status}): {message}")
    back = urllib.parse.parse_qs(
        urllib.parse.urlparse(urllib.parse.urljoin(issuer, step["to"])).query
    )
    if back.get("state", [None])[0] != state:
        fail("pacod-id answered the sign-in with another state")
    code = back.get("code", [None])[0] or fail("pacod-id's redirect carries no code")
    status, tokens, _ = request(
        "POST",
        f"{issuer}/oidc/token",
        form={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": SMOKE_REDIRECT,
            "code_verifier": verifier,
            "client_id": SMOKE_CLIENT,
        },
    )
    if not isinstance(tokens, dict) or "access_token" not in tokens:
        fail(f"pacod-id's token endpoint answered {status}: {short(tokens)}")
    return tokens["access_token"]


def admin_api(env: str, admin_url: str, issuer: str | None) -> Api:
    stored = read_env(GATEWAY_ENV).get("GW_ADMIN_TOKEN")
    if stored:
        status = probe("GET", f"{admin_url.rstrip('/')}/api/v1/system/status", stored)
        if not refused(status):
            say("admin: GW_ADMIN_TOKEN works")
            return Api(admin_url, stored)
        say(f"admin: GW_ADMIN_TOKEN is refused ({status}); making a new one")
    if env != "dev":
        fail(
            "no working GW_ADMIN_TOKEN. Create an admin token with the role platform_admin in the "
            "console (Platform, Access, Admin tokens) and store it: "
            "make secret-set FILE=pacod-api/.env.gateway NAME=GW_ADMIN_TOKEN"
        )
    ident = read_env(ID_ENV)
    email, password = (
        ident.get("PID_BOOTSTRAP_ADMIN_EMAIL"),
        ident.get("PID_BOOTSTRAP_ADMIN_PASSWORD"),
    )
    if not (email and password):
        fail(
            f"PID_BOOTSTRAP_ADMIN_EMAIL/_PASSWORD are not in {ID_ENV.relative_to(ROOT)}: run make secrets-init"
        )
    session = Api(admin_url, oidc_sign_in(issuer, email, password))
    # The core takes a fresh session once its copy of pacod-id's feed has it.
    for _ in range(30):
        status, _ = session.try_call("GET", "/system/status")
        if status == 200:
            break
        import time

        time.sleep(1)
    else:
        fail(
            f"the core does not take the bootstrap admin's session ({status}); is it a platform admin?"
        )
    token = make_admin_token(session, "pacod-ap-bootstrap", "platform_admin", {"type": "platform"})
    write_env(GATEWAY_ENV, {"GW_ADMIN_TOKEN": token})
    say("admin: made a platform-admin token, stored as GW_ADMIN_TOKEN")
    return Api(admin_url, token)


def make_admin_token(api: Api, name: str, role: str, scope: dict) -> str:
    """A new admin token (a pacod-id service account) with one role binding; returns its
    secret. An existing token of the same name is deleted first: its secret is unknown."""
    old = api.find("/admin-tokens", name)
    if old:
        api.call("DELETE", f"/admin-tokens/{old['id']}")
    made = api.call("POST", "/admin-tokens", {"name": name})
    api.call("POST", "/role-bindings", {"principal": made["id"], "role": role, "scope": scope})
    return made["secret"]


# ---- the platform's configuration ---------------------------------------------------------

# pacod's model ids (the names the app sends; unchanged from the LiteLLM era), the provider
# they belong to, the provider's own id, the gateway's capability preset and the price in USD
# per million input/output tokens (pacod's former price seed, app/services/model_pricing.py).
MODELS = [
    (
        "anthropic/claude-sonnet-5-5",
        "anthropic",
        "claude-sonnet-5-5",
        "anthropic-sonnet-5-5",
        2.0,
        10.0,
    ),
    ("anthropic/claude-opus-5", "anthropic", "claude-opus-5", "anthropic-adaptive", 5.0, 25.0),
    ("anthropic/claude-haiku-4-5", "anthropic", "claude-haiku-4-5", "anthropic-budget", 1.0, 5.0),
    ("anthropic/claude-haiku-5-5", "anthropic", "claude-haiku-5-5", "anthropic-adaptive", 0.1, 0.5),
    ("openai/gpt-5.6-sol", "openai", "gpt-5.6-sol", "openai-gpt-5-6", 4.0, 20.0),
    ("openai/gpt-5.6-luna", "openai", "gpt-5.6-luna", "openai-gpt-5-6", 0.2, 1.2),
    ("gemini-3.1-pro-preview", "gemini", "gemini-3.1-pro-preview", "gemini-3-pro", 2.0, 12.0),
    ("gemini-3.8-flash", "gemini", "gemini-3.8-flash", "gemini-3-flash", 0.75, 3.75),
    ("gemini-3.5-flash-lite", "gemini", "gemini-3.5-flash-lite", "gemini-3-flash-lite", 0.3, 2.5),
    ("deepseek/deepseek-flash", "deepseek", "deepseek-flash", "deepseek-vision", 0.3, 1.2),
    ("deepseek/deepseek-v4-pro", "deepseek", "deepseek-v4-pro", "deepseek", 1.32, 3.96),
    ("glm/glm-5.3", "glm", "glm-5.3", "glm-5", 1.4, 4.4),
    ("glm/glm-4.7", "glm", "glm-4.7", "glm-4", 0.6, 2.2),
    ("glm/glm-4.5-air", "glm", "glm-4.5-air", "glm-4", 0.2, 1.1),
    # The models of 2026-12, as their vendors' documentation gives them on 2026-12-26.
    (
        "anthropic/claude-opus-5-6",
        "anthropic",
        "claude-opus-5-6",
        "anthropic-always-thinking",
        4.0,
        20.0,
    ),
    (
        "anthropic/claude-sonnet-5-6",
        "anthropic",
        "claude-sonnet-5-6",
        "anthropic-always-thinking",
        2.0,
        10.0,
    ),
    (
        "anthropic/claude-fable-5-2",
        "anthropic",
        "claude-fable-5-2",
        "anthropic-always-thinking",
        8.0,
        40.0,
    ),
    ("openai/gpt-6.3-astra", "openai", "gpt-6.3-astra", "openai-responses-tools", 8.0, 40.0),
    ("openai/gpt-6.2-sol", "openai", "gpt-6.2-sol", "openai-responses-tools", 2.0, 10.0),
    ("openai/gpt-6.1-terra", "openai", "gpt-6.1-terra", "openai-gpt-5-6", 1.0, 5.0),
    ("openai/gpt-6-luna", "openai", "gpt-6-luna", "openai-gpt-5-6", 0.1, 0.5),
    ("gemini-4-carbon", "gemini", "gemini-4-carbon", "gemini-3-flash", 4.0, 20.0),
    ("gemini-4-neon", "gemini", "gemini-4-neon", "gemini-4", 3.0, 15.0),
    ("gemini-4-hydrogen", "gemini", "gemini-4-hydrogen", "gemini-4", 1.5, 7.5),
    ("gemini-helium", "gemini", "gemini-helium", "gemini-helium", 1.5, 7.5),
    ("glm/glm-5.4", "glm", "glm-5.4", "glm-5-vision", 1.4, 4.4),
    ("glm/glm-5.3-flash", "glm", "glm-5.3-flash", "glm-5-vision", 0.15, 0.5),
]
# The models whose provider charges more for a long prompt: above this many input tokens (the
# cached ones included) the whole call takes the second input/output price, and the cache rates
# follow it. Claude Haiku 5.5: up to 100K tokens $0.10/$0.50, above them $0.50/$2.50. GPT-6:
# above 272K tokens twice the input and cache rates and one and a half times the output.
LONG_PROMPT_PRICES = {
    "anthropic/claude-haiku-5-5": (100_000, 0.5, 2.5),
    "openai/gpt-6.3-astra": (272_000, 16.0, 60.0),
    "openai/gpt-6.2-sol": (272_000, 4.0, 15.0),
    "openai/gpt-6.1-terra": (272_000, 2.0, 7.5),
    "openai/gpt-6-luna": (272_000, 0.2, 0.75),
}
# The models whose cache reads cost another share of the input price than a tenth. Claude Sonnet
# 5.5: $0.10 per million tokens, half Claude Sonnet 5's; Claude Opus 5.6 and Sonnet 5.6 a
# twentieth, Claude Fable 5.2 a fortieth ($0.20 on $8); GPT-6 Astra, Sol and Terra a twentieth.
CACHE_READ_SHARE = {
    "anthropic/claude-sonnet-5-5": 0.05,
    "anthropic/claude-opus-5-6": 0.05,
    "anthropic/claude-sonnet-5-6": 0.05,
    "anthropic/claude-fable-5-2": 0.025,
    "openai/gpt-6.3-astra": 0.05,
    "openai/gpt-6.2-sol": 0.05,
    "openai/gpt-6.1-terra": 0.05,
}
# The scripted provider of pacod-gw's development stack (gw-mock), one face per family: the
# Anthropic and OpenAI APIs and its emulations of Gemini, DeepSeek and GLM. Each mock provider
# is made from the family's own preset, and every model keeps its live capability preset, so
# the gateway filters and translates the app's requests in development exactly as in
# production; only the base URLs (and, for Anthropic and OpenAI, the mock's model names) differ.
MOCK_BASE = "http://gw-mock:9000"
MOCK_PROVIDERS = {
    "mock-anthropic": ("anthropic", ""),
    "mock-openai": ("openai", "/v1"),
    "mock-gemini": ("gemini", "/emulate/gemini/v1beta"),
    "mock-deepseek": ("deepseek", "/emulate/deepseek"),
    "mock-glm": ("glm", "/emulate/glm/api/paas/v4"),
}
# The mock's own model names are in no price list, so the gateway's sync of model data can never
# confirm these models' prices, and after 30 days each would raise an alert ("last checked ...").
# They are pinned instead, in the development configuration only.
MOCK_UPSTREAM = {"anthropic": "claude-mock", "openai": "gpt-mock"}
# No call may be cut by the gateway before the app gives up on it (LLM_TIMEOUT_SECONDS 180,
# LOOP_LLM_TIMEOUT_SECONDS 600): the app is the one that decides, and never retries a timeout.
PROVIDER_TIMEOUT_SECONDS = 600
# The users' daily token budget (the app's AGENT_PER_USER_DAILY_TOKEN_LIMIT), advisory: the app
# reads it with GET /gw/v1/quota and answers 429 itself. Workers send no end user, so it counts
# only people's calls.
USER_DAILY_TOKENS = 100_000
# The workspace's monthly spend, advisory, with alerts at 50 %, 80 % and 100 %.
MONTHLY_SPEND_USD = 500.0


def provider_body(presets: dict, family: str, name: str, base_url: str | None = None) -> dict:
    pre = presets[family]
    body = {
        k: pre[k]
        for k in ("family", "base_url", "quirks", "auth", "managed_api", "platform")
        if k in pre
    }
    body.update(
        name=name,
        display_name=pre.get("display_name", name),
        default_timeout_seconds=PROVIDER_TIMEOUT_SECONDS,
    )
    if base_url:
        body["base_url"] = base_url
    return body


def rates(family: str, inp: float, out: float, cache_read_share: float = 0.1) -> dict:
    """A model's rates in USD per million tokens: input and output, and the cache's as the
    family charges them (reads a tenth of the input unless the model's share is another,
    Anthropic's five-minute writes 1.25 times)."""
    r = {"input": inp, "output": out}
    if family in ("anthropic", "openai"):
        r["cache_read"] = round(inp * cache_read_share, 4)
    if family == "anthropic":
        r["cache_write_5m"] = round(inp * 1.25, 4)
    return r


def price_in_effect(api: Api, model_id: str) -> dict:
    """The model's price as it applies now, one of the versions the gateway keeps; {} without one."""
    prices = api.call("GET", f"/models/{model_id}/prices")
    return next((p for p in prices if p.get("in_effect")), {})


def pin_price(api: Api, model_id: str, pinned: bool) -> None:
    """Pin or unpin the model's price in effect, unless it is so already. A pinned price is left
    alone by the gateway's sync of model data and never counts as stale."""
    if bool(price_in_effect(api, model_id).get("pinned")) != pinned:
        api.call("POST", f"/models/{model_id}/price/pin", {"pinned": pinned})


def converge_models(api: Api, org_id: str, provider_ids: dict[str, str], upstream_for) -> None:
    """Every model of MODELS on its family's provider, with its price and live preset, active
    and granted to the organisation. Existing models are changed in place (same id)."""
    by_name = {m["name"]: m for m in api.items("/models")}
    granted = {g.get("model_id") for g in api.items(f"/orgs/{org_id}/grants")}
    for name, family, upstream, preset, inp, out in MODELS:
        want = {
            "name": name,
            "provider_id": provider_ids[family],
            "upstream_id": upstream_for(family, upstream),
            "capability_preset": preset,
        }
        model = by_name.get(name)
        if model is None:
            model = api.call("POST", "/models", want)
        else:
            # A replace keeps the id; the preset is applied again (it is not echoed back).
            model = api.call("PUT", f"/models/{model['id']}", {**want, "version": model["version"]})
        share = CACHE_READ_SHARE.get(name, 0.1)
        price = {"currency": "USD", **rates(family, inp, out, share)}
        if name in LONG_PROMPT_PRICES:
            above, long_inp, long_out = LONG_PROMPT_PRICES[name]
            price["tiers"] = [
                {"above_input_tokens": above, **rates(family, long_inp, long_out, share)}
            ]
        now = price_in_effect(api, model["id"])
        # A tier comes back with every rate the gateway knows, null where it has none.
        now["tiers"] = [
            {k: v for k, v in tier.items() if v is not None} for tier in now.get("tiers") or []
        ]
        if any(now.get(k) != v for k, v in price.items()):
            api.call("PUT", f"/models/{model['id']}/price", price)
        pin_price(api, model["id"], want["upstream_id"] in MOCK_UPSTREAM.values())
        if api.call("GET", f"/models/{model['id']}").get("state") != "active":
            api.call("POST", f"/models/{model['id']}/transition", {"to": "active"})
        if model["id"] not in granted:
            api.call("POST", f"/orgs/{org_id}/grants", {"model_id": model["id"]})
        say(f"models: {name} -> {family} ({want['upstream_id']}, {preset})")


def converge_provider(
    api: Api, presets: dict, family: str, name: str, base_url: str | None = None
) -> dict:
    """The provider ``name`` as its family's preset describes it, made or changed in place."""
    body = provider_body(presets, family, name, base_url)
    found = api.find("/providers", name)
    if found is None:
        return api.call("POST", "/providers", body)
    api.call("PUT", f"/providers/{found['id']}", {**body, "version": found["version"]})
    return found


def author_dev(api: Api, path: Path) -> None:
    """Converge the development gateway on the platform's objects, then export them. Safe to run
    again: what exists is changed in place, ids are kept."""
    presets = {p["name"]: p for p in api.items("/provider-presets")}
    providers = {}
    for name, (family, path_) in MOCK_PROVIDERS.items():
        found = converge_provider(api, presets, family, name, MOCK_BASE + path_)
        creds = api.items(f"/providers/{found['id']}/credentials")
        if not creds:
            api.call(
                "POST",
                f"/providers/{found['id']}/credentials",
                {"label": "development", "secret": MOCK_SECRET},
            )
        providers[family] = found["id"]
        say(f"author: provider {name} ({family}, {MOCK_BASE}{path_})")
    org = api.find("/orgs", ORG) or api.call(
        "POST", "/orgs", {"name": ORG, "display_name": "PACOD platform"}
    )
    ws_body = {
        "name": WORKSPACE,
        "display_name": "PACOD agents",
        "tag_keys": TAG_KEYS,
        # Anthropic's native web search, which the agents' synthesis may use.
        "settings": {"provider_tools": ["web_search"]},
    }
    ws = api.find(f"/orgs/{org['id']}/workspaces", WORKSPACE) or api.call(
        "POST", f"/orgs/{org['id']}/workspaces", ws_body
    )
    say(f"author: organisation {ORG}, workspace {WORKSPACE} (tag keys {', '.join(TAG_KEYS)})")
    converge_models(
        api, org["id"], providers, lambda family, upstream: MOCK_UPSTREAM.get(family, upstream)
    )
    limits = f"/orgs/{org['id']}/workspaces/{ws['id']}/limits"
    have = {lim["name"] for lim in api.items(limits)}
    for spec in PLATFORM_LIMITS:
        if spec["name"] not in have:
            api.call("POST", limits, spec)
    say("author: limits " + ", ".join(spec["name"] for spec in PLATFORM_LIMITS))
    # Mock providers no model uses any more (an earlier layout) are left out of the export.
    export(api, path)


PLATFORM_LIMITS = [
    {
        "name": "user-daily-tokens",
        "description": "Each person's daily token budget; the app enforces it.",
        "subject": "end_user",
        "metric": "tokens",
        "window": "day",
        "amount": USER_DAILY_TOKENS,
        "enforcement": "advisory",
    },
    {
        "name": "workspace-monthly-spend",
        "description": "The platform's monthly LLM spend.",
        "subject": "workspace",
        "metric": "spend",
        "window": "month",
        "amount": MONTHLY_SPEND_USD,
        "enforcement": "advisory",
        "alert_thresholds": [50, 80, 100],
    },
]


# The live providers, as pacod-gw's presets describe them (GET /provider-presets).
LIVE_PROVIDERS = ["anthropic", "openai", "gemini", "deepseek", "glm"]


def restore_live_providers(api: Api, live_path: Path) -> None:
    """The live file's providers, put on the gateway with the ids they have there. Made anew they
    would get others, and a gateway that runs on the file would take them as five more providers,
    without its keys. Refused on a gateway that uses real providers: author_live deletes them at
    the end, with their keys. Those an interrupted run left have no key, and are used again."""
    doc = json.loads(live_path.read_text(encoding="utf-8")) if live_path.exists() else {}
    doc["objects"] = [o for o in doc.get("objects", []) if o["kind"] == "provider"]
    ids = {o["name"]: o["id"] for o in doc["objects"]}
    for p in api.items("/providers"):
        if p["name"] in LIVE_PROVIDERS and (
            p["id"] != ids.get(p["name"], p["id"]) or api.items(f"/providers/{p['id']}/credentials")
        ):
            fail(
                f"author-live: this gateway has a provider {p['name']} of its own; "
                "run it on a development gateway without real providers"
            )
    if not doc["objects"]:
        return
    result = api.call("POST", "/system/config-import", doc)
    if result.get("refused"):
        fail(f"author-live: the live providers are refused: {short(result['refused'])}")


def author_live(api: Api, dev_path: Path, live_path: Path) -> None:
    """The live configuration, made on the development gateway and then undone there: the same
    models (same ids) moved onto the real providers, exported, and the development file imported
    again. The real providers get no credential here and are deleted afterwards."""
    restore_live_providers(api, live_path)  # first: it refuses a gateway with real providers
    import_config(api, dev_path)
    presets = {p["name"]: p for p in api.items("/provider-presets")}
    providers = {
        family: converge_provider(api, presets, family, family)["id"] for family in LIVE_PROVIDERS
    }
    org, _ws = platform_ids(api)
    # Activation probes the provider, which has no credential here: activate without the probe.
    for name, family, upstream, preset, _inp, _out in MODELS:
        model = api.find("/models", name) or fail(
            f"model {name} is missing: import the dev configuration first"
        )
        api.call(
            "PUT",
            f"/models/{model['id']}",
            {
                "name": name,
                "provider_id": providers[family],
                "upstream_id": upstream,
                "capability_preset": preset,
                "version": model["version"],
            },
        )
        if api.call("GET", f"/models/{model['id']}").get("state") != "active":
            api.call(
                "POST", f"/models/{model['id']}/transition", {"to": "active", "skip_probe": True}
            )
        # A real provider's price is the sync's to keep: no pin of the mock's goes along.
        pin_price(api, model["id"], False)
        say(f"author-live: {name} -> {family} ({upstream}, {preset})")
    export(api, live_path, keep_providers=set(LIVE_PROVIDERS))
    # Back to the development configuration.
    api.call("POST", "/system/config-import", json.loads(dev_path.read_text(encoding="utf-8")))
    for pid in providers.values():
        api.call("DELETE", f"/providers/{pid}")
    say("author-live: the development gateway is back on the mock providers")


def export(api: Api, path: Path, keep_providers: set[str] | None = None) -> None:
    """Write the platform's objects of the gateway's configuration export to ``path``: the
    organisation and everything under it, the models of MODELS with their prices, and the
    providers those models use. Whatever else the gateway holds (gw-smoke's leftovers, other
    organisations) stays out."""
    doc = api.call("GET", "/system/config-export")
    objs = doc["objects"]
    org_ids = {o["id"] for o in objs if o["kind"] == "organisation" and o.get("name") == ORG}
    model_names = {m[0] for m in MODELS}
    models = {o["id"]: o for o in objs if o["kind"] == "model" and o.get("name") in model_names}
    provider_ids = {o["doc"].get("provider_id") for o in models.values()}
    keep = set(org_ids) | set(models) | provider_ids
    changed = True
    while changed:  # children of kept objects: workspaces, grants, limits, prices
        changed = False
        for o in objs:
            if o["id"] not in keep and o.get("parent") in keep:
                keep.add(o["id"])
                changed = True
    # The workers' spend caps name this installation's key ids, and the agents (the fallback,
    # admin-api's profile agents) and tool bundles are the installation's too: gw-bootstrap,
    # admin-api and pacod-stack make them.
    out = [
        o
        for o in objs
        if o["id"] in keep
        and not (o["kind"] == "limit" and str(o.get("name", "")).startswith("cap-"))
        and o["kind"] not in ("agent", "tool_bundle")
    ]
    if keep_providers is not None:
        out = [o for o in out if o["kind"] != "provider" or o.get("name") in keep_providers]
    for o in out:
        if o["kind"] == "price":
            # When this gateway's sync last confirmed a price is the installation's own, too; and
            # a pin says something of the price in effect alone.
            o["doc"].pop("confirmed_at", None)
            if o["doc"].get("status") != "active":
                o["doc"].pop("pinned", None)
    if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("objects") == out:
        say(f"{path.relative_to(ROOT)} is up to date ({len(out)} objects)")
        return
    doc["objects"] = out
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    say(
        f"wrote {path.relative_to(ROOT)} ({len(out)} objects, config version {doc['config_version']})"
    )


def keep_confirmations(api: Api, doc: dict) -> None:
    """Put the gateway's own confirmations of its prices into the configuration to import. The
    file knows none, and an import replaces the whole object: without this, every bootstrap would
    make a price the sync has confirmed look unchecked since the file's date, until the next sync.
    A price's version never changes its figures, so the same id is the same price."""
    status, held = api.try_call("GET", "/system/config-export")
    if status != 200 or not isinstance(held, dict):
        return
    confirmed = {
        o["id"]: o["doc"]["confirmed_at"]
        for o in held.get("objects", [])
        if o["kind"] == "price" and o["doc"].get("confirmed_at")
    }
    for o in doc["objects"]:
        if o["kind"] == "price" and o["id"] in confirmed:
            o["doc"]["confirmed_at"] = confirmed[o["id"]]


def import_config(api: Api, path: Path) -> None:
    if not path.exists():
        fail(f"{path.relative_to(ROOT)} is missing")
    doc = json.loads(path.read_text(encoding="utf-8"))
    keep_confirmations(api, doc)
    dry = api.call("POST", "/system/config-import?dry_run=true", doc)
    counts = (
        {k: len(v) for k, v in dry.items() if isinstance(v, list)} if isinstance(dry, dict) else {}
    )
    say(f"config: dry run {counts}")
    refused = dry.get("refused") if isinstance(dry, dict) else None
    if refused:
        fail(f"config: the import would be refused: {short(refused)}")
    if isinstance(dry, dict) and not any(dry.get(k) for k in ("created", "updated")):
        say("config: already in place")
        return
    api.call("POST", "/system/config-import", doc)
    say(f"config: imported {path.relative_to(ROOT)}")


def _host(url: str | None) -> str | None:
    return urllib.parse.urlsplit(url or "").hostname


def family_key(provider: dict, presets: dict) -> str | None:
    """The variable of the provider's family's key, for a provider at that family's own address
    only: OpenAI's key is not sent to another service that speaks OpenAI's API (Azure OpenAI)."""
    family = provider.get("family", "")
    at = _host((presets.get(family) or {}).get("base_url"))
    return PROVIDER_KEYS.get(family) if at and _host(provider.get("base_url")) == at else None


def ensure_credentials(api: Api, rotate: bool) -> None:
    keys = read_env(PROVIDERS_ENV)
    presets = {p["name"]: p for p in api.items("/provider-presets")}
    for provider in api.items("/providers"):
        name, pid = provider["name"], provider["id"]
        have = [c for c in api.items(f"/providers/{pid}/credentials") if c.get("current", True)]
        if have and not rotate:
            say(f"credentials: {name} has one")
            continue
        if name in MOCK_PROVIDERS:
            secret = MOCK_SECRET
        elif name == AZURE_PROVIDER:
            var = "AZURE_OPENAI_API_KEY"
            mock = keys.get("AZURE_OPENAI_ENDPOINT", "").strip() == "mock"
            secret = MOCK_SECRET if mock else keys.get(var)
            if not secret:
                say(
                    f"credentials: {name} has none and {var} is not in providers.env; its calls fail until it has one"
                )
                continue
        else:
            var = PROVIDER_KEYS.get(name) or family_key(provider, presets)
            secret = keys.get(var or "")
            if not secret:
                say(
                    f"credentials: {name} has none and {var or '(no variable)'} is not in providers.env; its calls fail until it has one"
                )
                continue
        api.call(
            "POST",
            f"/providers/{pid}/credentials",
            {"label": "pacod-ap", "secret": secret, "make_current": True},
        )
        say(f"credentials: {name} set")


# Azure OpenAI, opt-in: a resource of the operator's, named in providers.env by
# AZURE_OPENAI_ENDPOINT (or `mock`, gw-mock's emulation of one), its deployments by
# AZURE_OPENAI_DEPLOYMENTS (comma-separated) and one of its two keys by AZURE_OPENAI_API_KEY. Each
# deployment is the model azure/<deployment>. Nothing here switches the mock and live
# configurations: Azure is added to whichever was imported.
AZURE_PROVIDER = "azure"
AZURE_MOCK_PATH = "/emulate/azure/openai/v1"
AZURE_MOCK_DEPLOYMENT = "gpt-5.6-luna"


def azure_base_url(endpoint: str) -> str:
    """The v1 API's address of a resource given by its endpoint as the Azure portal shows it
    (https://<resource>.openai.azure.com/) or by that address itself; `mock` is gw-mock's."""
    if endpoint == "mock":
        return MOCK_BASE + AZURE_MOCK_PATH
    u = urllib.parse.urlsplit(endpoint)
    if u.scheme != "https" or not u.hostname:
        fail(f"AZURE_OPENAI_ENDPOINT: {endpoint!r} is not https://<resource>.openai.azure.com")
    if u.query or u.fragment or "/deployments" in u.path:
        fail(
            "AZURE_OPENAI_ENDPOINT: give the resource's address, https://<resource>.openai.azure.com, "
            "without a deployment or an api-version (the gateway speaks Azure's v1 API, which takes neither)"
        )
    path = u.path.rstrip("/")
    if not path.endswith("/openai/v1"):
        path = path.removesuffix("/openai") + "/openai/v1"
    return f"https://{u.netloc}{path}"


def ensure_azure(api: Api) -> None:
    """The provider azure from the gateway's preset, its key, and a model for each deployment,
    active and granted to the organisation, when providers.env names a resource. Safe to run
    again. Nothing is deleted: a deployment dropped from the list keeps its model."""
    env = read_env(PROVIDERS_ENV)
    endpoint = env.get("AZURE_OPENAI_ENDPOINT", "").strip()
    found = api.find("/providers", AZURE_PROVIDER)
    if not endpoint:
        if found:
            say("azure: AZURE_OPENAI_ENDPOINT is not set; the provider azure is left as it is")
        return
    mock = endpoint == "mock"
    deployments = [
        d.strip() for d in env.get("AZURE_OPENAI_DEPLOYMENTS", "").split(",") if d.strip()
    ]
    if mock and not deployments:
        deployments = [AZURE_MOCK_DEPLOYMENT]
    if not deployments:
        fail(
            "azure: AZURE_OPENAI_DEPLOYMENTS names no deployment (comma-separated, e.g. gpt-5.6-luna)"
        )
    secret = MOCK_SECRET if mock else env.get("AZURE_OPENAI_API_KEY", "").strip()
    if not secret:
        fail("azure: AZURE_OPENAI_API_KEY is not in providers.env")
    presets = {p["name"]: p for p in api.items("/provider-presets")}
    if "azure" not in presets:
        fail(
            "azure: the gateway has no Azure OpenAI preset; it is older than the release that brought it"
        )
    body = provider_body(presets, "azure", AZURE_PROVIDER, azure_base_url(endpoint))
    if found is None:
        found = api.call("POST", "/providers", body)
        say(f"azure: provider at {body['base_url']}")
    elif found.get("base_url") != body["base_url"]:
        found = api.call("PUT", f"/providers/{found['id']}", {**body, "version": found["version"]})
        say(f"azure: provider moved to {body['base_url']}")
    pid = found["id"]
    # The key before any model: activation probes each deployment with it.
    if not [c for c in api.items(f"/providers/{pid}/credentials") if c.get("current", True)]:
        api.call(
            "POST",
            f"/providers/{pid}/credentials",
            {"label": "pacod-ap", "secret": secret, "make_current": True},
        )
        say("azure: credential set")
    org_id, _ = platform_ids(api)
    by_name = {m["name"]: m for m in api.items("/models")}
    granted = {g.get("model_id") for g in api.items(f"/orgs/{org_id}/grants")}
    for deployment in deployments:
        name = f"{AZURE_PROVIDER}/{deployment}"
        model = by_name.get(name)
        if model is None:
            # No capability preset: the gateway suggests one from the deployment's name.
            want = {"name": name, "provider_id": pid, "upstream_id": deployment}
            model = api.call("POST", "/models", {**want, "free": True} if mock else want)
        model = api.call("GET", f"/models/{model['id']}")
        if model.get("free") and not mock:
            # Only a run with the mock makes these models free: a real resource's calls cost money,
            # and a free model's are never counted against a budget.
            model = api.call("PUT", f"/models/{model['id']}", {**model, "free": False})
            say(
                f"azure: {name} is no longer free (a run with the mock made it so); without a "
                "catalogue price, price it in the console"
            )
        state = model.get("state")
        if state == "draft":
            status, data = api.try_call(
                "POST", f"/models/{model['id']}/transition", {"to": "active"}
            )
            if status != 200:
                say(
                    f"azure: {name} stays a draft ({status}: {short(data)}). A deployment the resource "
                    "lacks fails the probe; one without a catalogue price needs one in the console. "
                    "Then run the bootstrap again"
                )
                continue
        elif state != "active":
            # Only a draft's activation probes the deployment and needs a price: a retired or
            # disabled model taken back here would skip both. That, like retiring it, is the
            # console's.
            say(
                f"azure: {name} is {state} and stays so: the bootstrap activates drafts only "
                "(the console takes a model back)"
            )
            continue
        if model["id"] not in granted:
            api.call("POST", f"/orgs/{org_id}/grants", {"model_id": model["id"]})
        say(f"models: {name} -> azure ({deployment})")


def platform_ids(api: Api) -> tuple[str, str]:
    org = api.find("/orgs", ORG) or fail(
        f"no organisation {ORG!r}: the configuration is not imported"
    )
    ws = api.find(f"/orgs/{org['id']}/workspaces", WORKSPACE) or fail(f"no workspace {WORKSPACE!r}")
    return org["id"], ws["id"]


def agent_names(api: Api, base: str) -> set[str] | None:
    """The workspace's registered agents; None for a gateway without agents (404)."""
    agents = api.all(f"{base}/agents")
    return None if agents is None else {str(a.get("name")) for a in agents}


def ensure_agents(api: Api) -> bool:
    """Register the agents of AGENTS that are missing; never change one that exists. False when
    the gateway has no agents (an older pacod-gw)."""
    org, ws = platform_ids(api)
    base = f"/orgs/{org}/workspaces/{ws}"
    have = agent_names(api, base)
    if have is None:
        say("agents: this gateway has no registered agents (an older pacod-gw); keys stay unbound")
        return False
    for name, display, description in AGENTS:
        if name in have:
            say(f"agents: {name} is registered")
            continue
        api.call(
            "POST",
            f"{base}/agents",
            {"name": name, "display_name": display, "description": description, "status": "active"},
        )
        say(f"agents: {name} registered")
    return True


def _union(have: list | None, add: list[str]) -> list[str]:
    have = list(have or [])
    return have + [x for x in add if x not in have]


def _merge_key(api: Api, base: str, key_id: str, name: str, agents: list[str], bundles: list[str]):
    """Add agents and tool bundles to a key: read it, replace it at the version read (gw's item
    is flat: the settings and `version` at the top level; the rest is ignored on input), and
    read it again on a conflict (409)."""
    for _ in range(3):
        item = api.call("GET", f"{base}/keys/{key_id}")
        want_a = _union(item.get("agents"), agents)
        want_b = _union(item.get("tool_bundles"), bundles)
        if want_a == list(item.get("agents") or []) and want_b == list(
            item.get("tool_bundles") or []
        ):
            return
        status, data = api.try_call(
            "PUT", f"{base}/keys/{key_id}", {**item, "agents": want_a, "tool_bundles": want_b}
        )
        if status == 409:
            continue
        if status not in (200, 201):
            fail(f"PUT key {name} answered {status}: {short(data)}")
        say(
            f"keys: {name} speaks for {', '.join(want_a) or 'no agent'}"
            + (f", bundles {', '.join(want_b)}" if want_b else "")
        )
        return
    fail(f"keys: {name} kept changing while it was bound (409 three times)")


def _reissue_body(
    api: Api,
    base: str,
    name: str,
    old: dict | None,
    keys: dict,
    agents: list[str],
    bundles: list[str],
) -> dict:
    """The new key's settings: the old key's (read before it is deleted), or, for a key of
    pacod-ap's own, a sibling's agents, so the profiles bound by admin-api survive; then
    KEY_AGENTS and KEY_BUNDLES on top."""
    body: dict = {}
    if old is not None:
        item = api.call("GET", f"{base}/keys/{old['id']}")
        body = {k: item[k] for k in KEY_SETTINGS if item.get(k) is not None}
    elif FALLBACK_AGENT in agents:
        sibling = next(
            (
                k
                for n, k in sorted(keys.items())
                if n != name and FALLBACK_AGENT in (k.get("agents") or [])
            ),
            None,
        )
        if sibling is not None:
            body["agents"] = list(sibling["agents"])
    for field, add in (("agents", agents), ("tool_bundles", bundles)):
        merged = _union(body.get(field), add)
        if merged:
            body[field] = merged
        else:
            body.pop(field, None)
    return body


def ensure_keys(
    api: Api,
    data_url: str,
    agents_ok: bool = True,
    services: list[tuple[str, str, float | None]] | None = None,
) -> None:
    """The keys of SERVICES (or only `services`): probed, bound, issued again when dead.
    `agents_ok` False (ensure_agents found no agents) binds no agent; with it True only agents
    the gateway has are bound, so a caller that did not run ensure_agents still works."""
    org, ws = platform_ids(api)
    base = f"/orgs/{org}/workspaces/{ws}"
    stored = read_env(GATEWAY_ENV)
    registered = agent_names(api, base) if agents_ok else None
    keys = {str(k.get("name")): k for k in api.all(f"{base}/keys") or []}
    updates = {}
    for name, var, cap in SERVICES if services is None else services:
        wanted = list(KEY_AGENTS.get(name) or [])
        agents = [a for a in wanted if registered is not None and a in registered]
        if registered is not None and len(agents) < len(wanted):
            missing = ", ".join(a for a in wanted if a not in agents)
            say(f"keys: {name}: {missing} not registered (ensure_agents first); not bound")
        bundles = list(KEY_BUNDLES.get(name) or [])
        old = keys.get(name)
        secret = stored.get(var)
        if secret:
            headers = {AGENT_HEADER: wanted[0]} if wanted else None
            status = probe("GET", f"{data_url.rstrip('/')}/v1/models", secret, headers=headers)
            if key_alive(status):
                say(f"keys: {name} works ({var})")
                if old:
                    if agents or bundles:
                        _merge_key(api, base, old["id"], name, agents, bundles)
                    if cap is not None:
                        ensure_cap(api, base, name, old["id"], cap)
                continue
            say(f"keys: {name} is refused ({status}); issuing a new one")
        body = {"name": name, **_reissue_body(api, base, name, old, keys, agents, bundles)}
        if old:
            api.call("DELETE", f"{base}/keys/{old['id']}")
        made = api.call("POST", f"{base}/keys", body)
        keys[name] = made
        updates[var] = made["secret"]
        bound = f", speaks for {', '.join(body['agents'])}" if body.get("agents") else ""
        say(f"keys: {name} issued ({var}{bound})")
        if cap is not None:
            ensure_cap(api, base, name, made["id"], cap)
    if updates:
        write_env(GATEWAY_ENV, updates)


def ensure_cap(api: Api, base: str, key_name: str, key_id: str, usd: float) -> None:
    name = f"cap-{key_name}"
    spec = {
        "name": name,
        "description": f"Daily spend cap of the {key_name} key.",
        "subject": "key",
        "metric": "spend",
        "window": "day",
        "amount": usd,
        "enforcement": "request",
        "filter": {"keys": [key_id]},
    }
    old = api.find(f"{base}/limits", name)
    if old and old.get("filter", {}).get("keys") == [key_id] and old.get("amount") == usd:
        return
    if old:
        api.call("DELETE", f"{base}/limits/{old['id']}")
    api.call("POST", f"{base}/limits", spec)
    say(f"keys: {key_name} capped at {usd:g} USD a day")


# admin-api's two management tokens: read-only for its usage reports, and one that may change
# the workspace's limits (per-user quota overrides and resets). Each is an admin token (a
# pacod-id service account) with one role on the platform workspace only.
ADMIN_API_TOKENS = [
    ("GATEWAY_REPORT_TOKEN", "pacod-ap-reports", "viewer"),
    ("GATEWAY_ADMIN_TOKEN", "pacod-ap-admin-api", "workspace_admin"),
]


def ensure_admin_api_tokens(api: Api) -> None:
    org, ws = platform_ids(api)
    stored = read_env(GATEWAY_ENV)
    updates = {}
    if stored.get("GATEWAY_ORG_ID") != org or stored.get("GATEWAY_WORKSPACE_ID") != ws:
        updates.update(GATEWAY_ORG_ID=org, GATEWAY_WORKSPACE_ID=ws)
    for var, name, role in ADMIN_API_TOKENS:
        token = stored.get(var)
        if token:
            status = probe("GET", f"{api.base}/orgs/{org}/workspaces/{ws}", token)
            if not refused(status):
                say(f"admin-api: {var} works")
                continue
            say(f"admin-api: {var} is refused ({status}); making a new one")
        updates[var] = make_admin_token(api, name, role, {"type": "workspace", "id": ws})
        say(f"admin-api: made {var} ({role} of the workspace)")
    if updates:
        write_env(GATEWAY_ENV, updates)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="gw_bootstrap.py", description=__doc__.split("\n\n")[0])
    p.add_argument("--env", choices=("dev", "live"), default="dev")
    p.add_argument(
        "--admin-url",
        help="the management API (dev: http://127.0.0.1:18081, live: http://pacod-gw-admin:8081)",
    )
    p.add_argument(
        "--data-url",
        help="the data plane (dev: http://127.0.0.1:18080, live: http://pacod-gw:8080)",
    )
    p.add_argument(
        "--issuer", help="pacod-id's issuer, for signing in (dev: http://127.0.0.1:8070)"
    )
    p.add_argument(
        "--author",
        action="store_true",
        help="converge the dev gateway on the platform objects and export them",
    )
    p.add_argument(
        "--author-live",
        action="store_true",
        help="make platform-config.live.json on the development gateway (then undo it there)",
    )
    p.add_argument(
        "--export",
        action="store_true",
        help="only write the gateway's current configuration to the file",
    )
    p.add_argument(
        "--rotate-credentials",
        action="store_true",
        help="set provider credentials even where one exists",
    )
    a = p.parse_args(argv)
    d = DEFAULTS[a.env]
    admin_url = a.admin_url or os.environ.get("GW_ADMIN_URL") or d["admin_url"]
    data_url = a.data_url or os.environ.get("GW_DATA_URL") or d["data_url"]
    path = Path(str(CONFIG).format(env=a.env))
    api = admin_api(a.env, admin_url, a.issuer or d["issuer"])
    if a.author:
        if a.env != "dev":
            fail("--author builds the development configuration only")
        author_dev(api, path)
        return
    if a.author_live:
        if a.env != "dev":
            fail("--author-live runs against the development gateway (--env dev)")
        author_live(api, path, Path(str(CONFIG).format(env="live")))
        return
    if a.export:
        export(api, path)
        return
    import_config(api, path)
    ensure_azure(api)
    ensure_credentials(api, a.rotate_credentials)
    agents_ok = ensure_agents(api)
    ensure_keys(api, data_url, agents_ok)
    ensure_admin_api_tokens(api)
    say(f"done; the services' credentials are in {GATEWAY_ENV.relative_to(ROOT)} (0600)")


if __name__ == "__main__":
    main()
