# The LLM gateway (pacod-gw)

Every LLM call of the platform — chat turns, the topic guard, suggestions, conversation
summaries, the improvement loop, the newsletter, the agent editor's assistant — goes to
**pacod-gw** over its OpenAI-compatible API. The gateway owns what used to be the app's: the
providers and their keys, the model catalogue and prices, the token limits, the record of every
call (tokens, cost, latency, errors) and its metrics and alerts. The app keeps what only it knows:
which turn, which person, which agent, and its own request parameters (LLM templates, per-role
settings, the agent editor's overlay).

| Concern | Where |
|---|---|
| Transport, attribution, retries, cost | `pacod-api/app/services/llm_client.py` |
| The model list the admin pickers offer | `pacod-api/app/services/gateway_models.py` (`GET /v1/models`, cached 60 s: the granted models, then the gateway's `@` templates; `[]` while the gateway is away) |
| The users' token budget | `pacod-api/app/services/gateway_quota.py` (read), `admin_api/services/gateway_admin.py` (the admin quota pages write) |
| The agent a call speaks for (`x-gw-agent-id`) | `pacod-api/app/services/gateway_agents.py` (every process), `admin_api/services/gateway_agent_sync.py` (admin-api registers the profiles as agents), `GET /api/v1/gateway/agents` (the profiles page's badges) |
| Usage, cost and analytics pages | `admin_api/services/gateway_reports.py` (the reports facade) |
| The gateway's objects | `deploy/pacod-gw/platform-config.{dev,live}.json`, imported by `scripts/gw_bootstrap.py` (`make gw-bootstrap`) |
| Metrics, dashboards, alerts | `monitoring/` (job `pacod-gw-core`, Grafana folder `pacod-gw`, `alerts/gw.rules.yml`) |
| Addresses | `GATEWAY_URL=http://pacod-gw:8080` (data plane) and `GATEWAY_ADMIN_URL=http://pacod-gw-admin:8081` (management API), the gateway's names on the shared networks `pacod-net` and `pacod-admin-net`; only the latter reaches the management API (the code's defaults; compose sets them too) |

## Keys

Each service that calls the gateway (`ap-api`, `ap-admin-api`, `ap-improvement-loop(-worker)`,
`ap-newsletter-worker`) has its own key (`pgw_…`), interpolated into its compose
environment from `pacod-api/.env.gateway`: `GATEWAY_KEY_API`, `GATEWAY_KEY_ADMIN_API`,
`GATEWAY_KEY_LOOP` (improvement loop, daily spend cap 20 USD) and `GATEWAY_KEY_NEWSLETTER`
(5 USD). A key belongs to the workspace `pacod` of the organisation `pacod`, and speaks for the registered
agent `pacod-ap` and for every profile's own agent (see **Registered agents**). admin-api also holds
two management tokens: `GATEWAY_REPORT_TOKEN` (viewer: reports) and `GATEWAY_ADMIN_TOKEN`
(workspace admin: the users' quota overrides, the profiles' agents).

## Attribution

Every request carries a `gateway` object in its body (merged next to `thinking` /
`reasoning_effort`, never replacing them) and the header `x-gw-agent-id`:

```json
{"gateway": {"end_user": "<users.id>", "session_id": "<chat session>", "trace_id": "<turn id>",
             "task": "<purpose>",
             "tags": {"purpose": "<purpose>", "site": "<site>", "profile": "<profile id>", "variant": "<prod|dev>"}}}
```

- The agent is the header, not the body: the profile's own registered agent, else the fallback
  `pacod-ap` (see **Registered agents**). The gateway writes the agent it decided into the record,
  and refuses a body `agent_id` that differs from it. `tags.profile` names the profile in every case,
  and the app's reports group by it.

- `end_user` is sent only inside a person's request; workers (`site=internal`) send none, so the
  users' token limit counts people only. `users.id` is the person's pacod-id `sub`.
- `trace_id` = the turn id: the console's trace page shows one chat turn, every call in it.
- The tag keys are the workspace's `tag_keys`. Tags are not retroactive: a key added later
  only applies to calls made after it.
- A call on the OpenAI-compatible `/v1/*` is its caller's (a person, or a service account as
  itself); without a trusted site header it is tagged `site=unknown`. Calls made before Open-WebUI
  was retired keep their tag `site=openwebui` in the gateway's records.

## Retries and timeouts

The OpenAI client runs with `max_retries=0` and sends `x-gw-retries: 1`, so the gateway does not
retry on its own: the app's tenacity policy is the only retry layer. One classifier
(`_classify_error`) decides for the chat client, the stream opener and the improvement loop:

| Outcome | Raised as | Retried |
|---|---|---|
| client timeout, HTTP 504, `upstream_timeout` | `UpstreamTimeoutError` | **never** — the provider may still finish and bill it |
| 402 (`quota_exceeded`, `upstream_quota_exhausted`) | `UpstreamQuotaError` | never |
| 403 `agent_disabled` (or `not_allowed` "the agent … is disabled"): the kill switch | `AgentDisabledError` (503 to the user, "switched off by the administrator") | never, nor as another agent |
| other 4xx (bad key, model not granted, bad request) | `UpstreamRequestError` | never |
| 429 | `UpstreamError` | yes, after `Retry-After` (capped at 10 s) |
| 502/503, connection errors | `UpstreamError` | yes (a stream: only while opening) |

Every provider timeout configured in the gateway (600 s in both configs) must be at least
`LLM_TIMEOUT_SECONDS` (180) and `LOOP_LLM_TIMEOUT_SECONDS` (600), or the gateway gives up first.
The app still counts every logical call's outcome itself (`llm_requests_total{outcome}`,
`llm_retries_total`, the `llm_call_errors` table): those see what the gateway cannot — client
timeouts and an unreachable gateway.

## Registered agents

pacod-gw registers agents per workspace and binds them to keys (its runbook §21.3). A key bound to
one agent makes every call that agent's; a key bound to several must name one in `x-gw-agent-id` on
**every** call, `/v1/models` and `/gw/v1/quota` included; a key bound to none may not name a
registered agent. A registered agent can be switched off in the console (`status: disabled`, the
kill switch): every new call of its keys for it is refused within a second.

- **The fallback agent `pacod-ap`** (`GATEWAY_FALLBACK_AGENT`) is registered by `make gw-bootstrap`,
  which binds the four keys to it. Calls outside a profile (the model list, the quota outside a
  turn) and profiles that are no agent of their own speak for it.
- **Each profile is an agent of its own**, named by its id. admin-api's reconciler
  (`admin_api/services/gateway_agent_sync.py`) creates the missing ones (description "pacod-ap
  profile <slug> (managed by pacod-ap's admin-api)") and adds them to every key bound to `pacod-ap`,
  at start, every `GATEWAY_AGENT_SYNC_SECONDS` (60; 0 = off), after a profile is created or deleted
  and after the agent editor creates, imports or adopts agents. Writes made elsewhere (seeds,
  pacod-stack's bootstrap) run `python -m admin_api.services.gateway_agent_sync once` in ap-admin-api
  (`make -C pacod-api gw-agent-sync[-local]`; `make gw-bootstrap` and `seed-profile` do).
  - It only ever adds: it never changes an existing agent (status, allowed models, tool bundles) and
    never unbinds or deletes one. A deleted profile's agent stays (shown as orphaned).
  - An agent of a profile's name that it did not make is a **conflict**: the profile stays on the
    fallback.
  - A profile id that is not a gateway name (at most 63 lower-case letters, digits and hyphens) or is
    reserved (`pacod-ap`, the prefix `pacod-`, which pacod-kb, pacod-cms and pacod-aggregator use in
    the same workspace) stays on the fallback. New ids are refused there: the agent editor, its create
    schema and `seed_profile` check them.
- **The published state** (`app_settings` `gateway.agents` under `__global__`; not Redis, which the
  workers may not have): `registered` with the profile agents bound to every one of pacod-ap's keys,
  or `labels` (a gateway without agents, or no `pacod-ap` yet). Each process keeps it 15 s, and its last
  copy when the database does not answer. The header is the profile's id when it is bound, else
  `pacod-ap`; in `labels`, the profile's id as a label (none outside a profile); never published,
  `pacod-ap`.
- **To stop a profile, disable its agent** in the console. Every LLM call it makes is then refused,
  and a chat that needs one answers 503 "switched off by the administrator", never retried nor sent
  as the fallback. A repeated first-turn question can still be answered from the app's own caches
  (the topic classification and the response cache) without a gateway call, until those entries
  expire or the profile's response cache is cleared (admin **Response cache → Clear cache**). The
  quota check of a disabled agent's turn is refused too and fails open (logged
  `gateway_quota_unavailable`). Unbinding instead does not stick: the next round binds it again.
- **Rollout order: the app's services before the bootstrap.** An app older than this names its
  profile in the body (`gateway.agent_id`) with no header; once a key is bound to `[pacod-ap]` the
  gateway refuses that as a conflict (403) — every profile turn, the loop's and the newsletter's
  included. Deploy the new ap images first, then run `make gw-bootstrap` (live, pacod-stack alike).

**Tools and A2A.** An agent whose editor graph has a `tool.mcp` node calls the gateway tools it
binds through the gateway's `/mcp`, with the service's key and its own `x-gw-agent-id`
(pacod-api/CLAUDE.md, "Gateway tools"): the gateway grants what the key's bundles allow, narrowed
to the agent's `tool_bundles` (new agents start with the empty `ap-none`). No agent calls an A2A
agent. ap-api's `POST /mcp` is real MCP and is registered as a gateway tool server in pacod-stack
(its bootstrap), not in pacod-ap's own stack; ap-mcp (the internal REST facts server) is not MCP
and is never registered. No family service is an A2A agent this round.

**Whom a tool is called for.** Some tool servers keep things for people. With
`GATEWAY_USER_TOKENS=true`, ap-api sends the person's own pacod-id access token with each tool call
of their turn, in `x-gw-user-token`. The gateway checks it and gives the tool servers that are set
to be told a signed statement of its own, never the token (pacod-gw's runbook, section 21.5).
Two things at the gateway come first:

1. The key `pacod-api` gets `user_token_audiences: ["pacod-api"]`. Without it the gateway refuses
   every tool call of a signed-in person. `make gw-bootstrap` keeps this setting, also when it
   issues the key again.
2. The tool server gets `identify_users`. Without it the server is not told.

Turns nobody is signed in for (the improvement loop, scheduled work) send nothing.

## Plugins

The gateway can run plugins on a call before it picks the model. So far there is one, the intent
plugin, which classifies a request and can block it, route it, count it against per-intent limits
or flag it. Plugins are bound per organisation or workspace in the console (pacod-gw's
`docs/plugin-concept.md`). The platform configuration binds none, so the app's calls pass
unchanged. A binding starts in shadow mode, where it only records. Once switched to enforce, it
can answer the app with:

| Gateway answer | Raised as | Retried |
|---|---|---|
| 403 with the rule's code (e.g. `intent_blocked`) | `UpstreamRequestError` | never |
| 503 `plugin_unavailable` (timeout, its engine failed) | `UpstreamError` | yes |
| 503 `plugin_misconfigured` (no credential for its engine, …) | `UpstreamError` | yes, though it will not clear |
| 429 / 402 of an intent limit | as any limit (table above) | as any limit |

## Cost, usage and the turn's total

A call's cost is the gateway's (`usage.cost.amount`, USD; a warning if another currency comes
back). The turn's accumulator still adds the calls up for the `done` event and `audit_log`, but
`usage_events` stores only what the gateway does not see: **web searches** (purpose `web_search`,
model = the search provider, an estimated cost).

The admin pages read the gateway's reports through `admin_api/services/gateway_reports.py`:

| Page | Gateway report |
|---|---|
| Usage & costs: the cards | `/analytics/overview` — calendar periods in UTC (week from Monday, month from the 1st), so they match the console |
| Usage & costs: chart and breakdowns | `/analytics/usage` (`group_by=model`) and `/analytics/breakdown` by model, `tag:purpose`, `end_user`, `tag:profile`; providers are rolled up from the model id |
| Conversations: a turn's usage | `/analytics/traces/{turn id}`, grouped by purpose and requested model |
| Analytics (overview, users, a person) | breakdowns by `tag:site`, `tag:profile`, `model`, `end_user`, the time series by hour/day |
| Dashboard | all-time totals |

Rules of the facade:

- Each endpoint takes only its listed parameters. An unknown one is a programming error and is
  never forwarded.
- The workspace and organisation are always the platform's.
- Filters are spelled `tag.<key>`, groupings `tag:<key>`.
- Answers are cached in-process for 30 s.
- If the gateway cannot be read, a page answers its usual shape with the LLM figures at 0 and
  `gateway_error` set. It never answers 500.
- Answers carry `console_url` deep links. The console refuses framing, so they open in a new tab.
- Local web-search rows are added under the same keys.

## Quotas

- **Tokens:** the users' daily token budget is the gateway's advisory end-user limit
  `user-daily-tokens` (100 000 tokens/day in both configs).
  - The quota guard reads the user's standing (`GET /gw/v1/quota?end_user=`, cached 5 s per user and
    agent), asked as the turn's agent (`x-gw-agent-id`).
  - Over budget, the guard refuses the next turn with HTTP 429. A turn already running is never
    cut off.
  - If the gateway does not answer, the check fails open (and is logged).
- **Admin edits:** the quota pages change the limit's amount, window and on/off, and a user's own
  budget (an end-user override; `users.daily_token_limit` keeps the console's copy).
- **Requests and throttle:** the request quota and the per-minute throttle stay in Redis. They
  count turns; the gateway counts LLM calls.
- **Spend:** the workspace has an advisory monthly spend limit of 500 USD with alerts at 50/80/100 %.

## Models

The model ids the app uses are the platform's, unchanged: `anthropic/claude-sonnet-5-6`,
`gemini-3.1-pro-preview`, …. The gateway grants them to the workspace. GPT-6.2 Sol and GPT-6.3
Astra take function tools only on the Responses API: the gateway sends a chat call that offers
them tools there and translates the answer back, because both configurations' OpenAI provider has
the quirk `responses_api` (without it such a call is refused). The admin model pickers
offer exactly what `GET /v1/models` lists: the granted models, then the workspace's templates
(`@name`). A role or an app LLM template may name a gateway template; the call then sends `@name`,
and the app shapes its parameters (thinking dialect, sampling, native web search) for the model
the template uses (`gateway.model` in the list; for a failover pool, its first model). The LLM models page is read-only and links to the
console, where models, prices and provider credentials are edited. To make such an edit
permanent, re-author `platform-config.*.json` (see the runbook).

## Acceptance against the former proxy

The gateway replaced a LiteLLM proxy. The behaviours the app depends on were checked against the
gateway's mock:

- reasoning deltas, native web-search results and citations;
- `cached_tokens`, `finish_reason=length`;
- acceptance of `thinking`, `reasoning_effort` and `cache_control`;
- the timeout shape.

Two checks are still open, and both need provider keys:

- **Recorded fixtures:** record these behaviours as fixtures from the last commit with the proxy
  (tag `pre-gateway`), and compare them with `tests/fixtures/gw/` (`scripts/record_gw_fixtures.py`).
- **A live run:** one complex turn with thinking, native web search, the prompt cache and a forced
  `length` truncation, on `platform-config.live.json`.
