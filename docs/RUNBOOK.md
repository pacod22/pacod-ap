# Runbook

Operating pacod-ap: the three stacks, their secrets, the first start, the gateway's
configuration, backup and restore, and what goes wrong. Every command runs from the repository
root unless it says otherwise.

## The stacks

| Stack | Compose project | Where | What |
|---|---|---|---|
| App | `pacod` | `pacod-api/docker-compose.yml` (the app file) + `docker-compose.standalone.yml` (+ their `.local.yml` / `.standalone.local.yml` overlays locally) | the app file: `ap-api`, `ap-admin-api`, `ap-frontend`, the workers, `ap-mcp`, `pacod-embeddings`, `ap-ingestion(-cpu)`, `ap-pgbouncer`, `ap-redis`, `ap-adminer`; the standalone file: `pacod-caddy`, `pacod-postgres` 18.6, `pacod-db-init` (every role and database), `pacod-qdrant`, **`pacod-id`**, `pacod-mailpit` (local) |
| Gateway | `pacod-ap-gw` | pacod-gw's app file from a checkout at `GW_DIR` (default `../pacod-gw`; + its `docker-compose.dev.yml` in development) + `deploy/pacod-gw/docker-compose.platform-id*.yml` | `pacod-gw` (data plane, management API, metrics), `gw-console`, `gw-analytics`, `gw-tester`, `gw-clickhouse`, `gw-preflight`; `gw-mock` in development |
| Monitoring | `pacod-monitoring` | `monitoring/` | `pacod-prometheus`, `pacod-alertmanager`, `pacod-grafana`, the exporters |

One external network joins them: **`pacod-net`**, which every container joins under its one name
(service key = container name = DNS name; shared components `pacod-*`, pacod-ap's own `ap-*`, the
gateway's `gw-*` — [pacod-stack/docs/NETWORK.md](../../pacod-stack/docs/NETWORK.md)). Every `make up*`
target creates it (`make ensure-pacod-net`). The gateway runs from pacod-gw's app file only: the
shared components it uses are the platform's — `pacod-postgres` (its database `pacod_gw`, made by
the platform's `pacod-db-init` from pacod-gw's `platform/postgres/gw-db.sh`, password
`GW_DB_PASSWORD` in `deploy/secrets/gw.env`), `pacod-id` (`PGW_AUTH=oidc`,
`PGW_ID_INTERNAL_URL=http://pacod-id-internal:8071`), `pacod-caddy` (the console) and `pacod-prometheus`
(the console's Metrics page, `make monitor-up`).

Listeners that only servers reach are on a second external network, **`pacod-admin-net`**, which is
internal (no route out): the gateway's management API, bound to `pacod-gw-admin:8081`, and
pacod-id's internal listener, bound to `pacod-id-internal:8071`, each an alias its service has there
alone. Their callers join it too (`ap-frontend`, `ap-api`, `ap-admin-api`; the gateway's `pacod-gw`,
`gw-console`, `gw-analytics`, `gw-tester`) and use those aliases; the rest of `pacod-net` cannot
reach either. `make ensure-pacod-net` creates it as well, and the external volume
`pacod-hf-cache` (the embedding models, see [Re-deploying and restarting](#re-deploying-and-restarting)).

**Start order matters:** pacod-id first (the gateway signs in through it), then the gateway, then
its bootstrap (which hands the app's services their gateway keys and recreates them).
`make up-all` does exactly that; `make down-all` stops the gateway
and the app, volumes kept.

The gateway stack uses pacod-gw's development ports, so it cannot run at the same time as a
standalone pacod-gw development stack (project `pacod-gw`, whose volumes it never touches).

## Ports (local)

| Port | Service |
|---|---|
| 8080 | the app (Caddy) |
| 8070 | pacod-id's public listener (Caddy → `pacod-id:8070`): sign-in, account, `/oidc/*` |
| 13000 | the gateway console (Caddy → `gw-console:3000`) |
| 127.0.0.1:3001 | admin-api direct (accepts the development `dev-token-<id>` bearer) |
| 8025 | mailpit |
| 15432 | PostgreSQL |
| 6333, 8081 | Qdrant, Adminer |
| 18080 / 18081 / 19100 | gateway data plane / management API / metrics |
| 19000 | the gateway's mock provider (its `/__mock/*` control API scripts replies) |
| 9095, 3300, 9093 | monitoring: Prometheus (not 9090), Grafana, Alertmanager |

In production Caddy is the only public edge: `www.<domain>` (the app), `id.<domain>` (pacod-id's
public listener), `console.<domain>` (the gateway console), each with an access log that leaves out
sign-in codes, tokens and API keys (see **Logs**). The gateway's management API and pacod-id's
internal listener are never routed.

## Logs

Every pacod repo logs the same way: [pacod-stack/docs/LOGGING.md](../../pacod-stack/docs/LOGGING.md).

- **stdout, one event per line**, read with `docker logs <container>` / `make logs`. Every compose
  service (third-party ones included) rotates its container log: `json-file`, 10 MB × 5
  (`x-logging` in each compose file).
- **The event:** `timestamp` (UTC, milliseconds, `Z`), `level` (`debug|info|warn|error`), `service`
  (the compose service name, `SERVICE_NAME`), `logger`, `message`, then the fields flat;
  `error` + `stack_trace` with an exception. JSON, or one text line:

  ```text
  {"timestamp":"2026-10-23T06:41:07.695Z","level":"info","service":"ap-api","logger":"uvicorn.access","message":"GET /api/v1/quota 200","method":"GET","path":"/api/v1/quota","status":200,"client_ip":"172.18.0.9"}
  2026-10-23T06:41:07.695Z INFO  ap-api uvicorn.access: GET /api/v1/quota 200 method=GET path=/api/v1/quota status=200 client_ip=172.18.0.9
  ```

- **Level and format.** Python services: `APP_LOG_LEVEL` and `APP_LOG_FORMAT` (`json|text`; unset:
  text while `APP_ENV=development`, else json) in `.env` (pacod-embeddings, which has no env_file,
  by compose interpolation of the same names). The frontend: `FRONTEND_LOG_LEVEL` (default `info`)
  and `FRONTEND_LOG_FORMAT` (default `json`) by interpolation, its `LOG_LEVEL` / `LOG_FORMAT`.
  Request lines (`GET /path 200`, never the query string) come from uvicorn's access log, the
  admin-api middleware and the frontend's request hook; health checks are at `debug`.
- **Files** (the Python services with a log directory: ap-api, ap-admin-api, ap-ingestion(-cpu),
  both loop services, ap-newsletter-worker): `APP_LOG_DIR` (`/srv/logs`, mounted from
  `/data/logs/<service>` on a server) holds `<service>.log` (e.g. `ap-api.log`), always JSON,
  rotated at midnight UTC and at 20 MB to `<service>.<yyyy-mm-dd>.<n>.log.gz`; rotated files are
  kept 30 days and 600 MB per directory. **The file used to be `pacod-agent.log`** (rotated to
  `pacod-agent.log.<date>.tar.gz`): point log shippers, `tail -f` habits and logrotate rules at
  the new names. The old archives are not touched by the new rotation; delete them by hand when no
  longer needed.
- **The edge:** `/data/caddy/logs/caddy.log`, JSON, every site's requests (`www`, `id`, `console`)
  with the query parameters `token`, `code`, `state`, `next`, `flow`, `id_token_hint`,
  `login_hint`, `key`, the request headers `Referer`, `X-Api-Key`, `X-Goog-Api-Key` and the response
  header `Location` removed.

## Secrets

All secret files are gitignored and mode 0600. The scripts print **names, never values**; never
`cat` these files, and check merged compose files with `docker compose … config --quiet` (a plain
`config` prints every secret).

| File | Holds | Written by |
|---|---|---|
| `pacod-api/.env` | the app's settings (the `env_file` of every backend container): database, Redis and session secrets, search keys | `make ensure-env` (from `.env.example`, generating blank secrets) |
| `pacod-api/.env.local` | local deltas (dev tokens, issuer `http://127.0.0.1:8070`, hash embeddings, …) | `make ensure-env-local` from `.env.local.example` |
| `pacod-api/.env.gateway` | compose interpolation only (no service's `env_file`): one gateway key (`pgw_…`) per service, admin-api's report and admin tokens, the platform workspace's ids, the pacod-id client secrets of the API and the frontend (copied from `id.env`) | `make gw-bootstrap`, `make secrets-init` |
| `deploy/secrets/id.env` | pacod-id: database password, `PID_KEK` (seals its signing keys), token pepper, bootstrap admin, client secrets | `make secrets-init` |
| `deploy/secrets/gw.env` | the gateway's stores, KEK, pepper, internal token, console session secret + the client secrets shared with `id.env` | `make secrets-init` |
| `deploy/secrets/providers.env` | LLM provider keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `GLM_API_KEY`), and Azure OpenAI's resource (`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENTS`, `AZURE_OPENAI_API_KEY`) — read only by `scripts/gw_bootstrap.py` | you, with `make secret-set` |

`make secrets-init` fills only what is missing. `make secret-set NAME=<VAR> [FILE=<file>]` reads
one value from stdin without echoing it, e.g.

```bash
make secret-set FILE=deploy/secrets/providers.env NAME=ANTHROPIC_API_KEY
make secret-set FILE=deploy/secrets/id.env NAME=PID_BOOTSTRAP_ADMIN_EMAIL   # before the first start
```

The services each get only their own variables: compose interpolates the gateway keys into each
service's `environment:` from `.env.gateway` (which is no service's `env_file`), and the frontend
gets no `env_file` at all. **Compose by hand needs every env file:**
`docker compose --env-file .env --env-file .env.local --env-file .env.gateway …` in `pacod-api/`
— without `.env.gateway` the services start with blank gateway keys (every LLM call 401s).

## First start (local)

```bash
make secrets-init
make up-all          # pacod-net → up-local (app + pacod-id + pacod-gw's database) → gw-up → gw-bootstrap (→ monitor-up)
make bootstrap-local # tables, the starter agent's reference facts and corpus (CPU pipeline)
make smoke-all       # smoke-local + gw-turn-smoke + the gateway's own smoke-mock
```

- `bootstrap-local` creates the schema (`init_db` + the `_MIGRATIONS` ledger), seeds the `starter`
  profile's facts from `pacod-api/data/profiles/starter/` and ingests its corpus. On a server,
  `make bootstrap` / `make seed-example` use whichever ingestion container runs (`ap-ingestion` after
  `make up-gpu`, `ap-ingestion-cpu` after `make up-cpu`). The ingestion API refuses a named agent that
  does not exist (404 `unknown_profile`) instead of filing its sources under the default one.
- Optional example: `make -C pacod-api seed-example-local PROFILE=taxes`. Its CPU ingest of the
  Bulgarian law corpus is slow (tens of minutes) and memory-hungry on a laptop.
- `gw-turn-smoke` scripts the mock's replies, runs one chat turn and checks that the gateway's
  trace of it (trace id = the turn id) has the same cost as the turn's `done` event.
- Locally `LOCAL_EMBEDDINGS_BACKEND=hash` (`.env.local`) keeps the embeddings service from
  downloading bge-m3 (~2 GB, 7 GB on disk); retrieval quality is then meaningless.
- The models are downloaded once per host into the volume `pacod-hf-cache` (see
  [Re-deploying and restarting](#re-deploying-and-restarting)): later starts, `make clean` and
  `make clean-local` included, reuse them.

Sign in at http://localhost:8080 with the bootstrap admin (`PID_BOOTSTRAP_ADMIN_*`), or create an
account (self sign-up is `PACOD_ID_SELF_SIGNUP`, default on); the confirmation mail is in mailpit.

## Re-deploying and restarting

`make up-local` / `make up-cpu` build every image and start every service: right for the first
start and after pulling, slow for anything else. Two things make it slow: building, and
`pacod-embeddings`, which loads bge-m3 and its reranker at every container start (tens of seconds
on CPU) while every service that waits for it to be healthy waits too. The targets below avoid both.
From the repo root or in `pacod-api/` (where the server variants live):

| Task | Local (repo root or `pacod-api/`) | Server (`pacod-api/`; repo root in brackets) |
|---|---|---|
| Start everything from the images there are, building nothing | `make start-local` | `make start-cpu` (`make start`) |
| Rebuild and recreate only the changed services | `make rebuild-local SVC="ap-api ap-admin-api"` | `make rebuild-cpu SVC="…"` (`make rebuild SVC="…"`) |
| Restart services as they are (new env from a `restart` is **not** read: recreate for that) | `make restart-local SVC="…"` | `make restart SVC="…"` |
| Rebuild the embeddings service alone (after a change to `embeddings_service/` or its Dockerfile) | `make -C pacod-api rebuild-embeddings-local` | `make rebuild-embeddings` |

- `SVC` defaults to `ap-api`; several services are one quoted, space-separated list.
- `rebuild-*` pass `--no-deps`: without it compose builds and recreates what the services depend
  on as well, `pacod-embeddings` among them — whose image also copies `app/core/metrics.py` and
  `app/core/log_schema.py`, so an edit there would recreate it and reload its models. The other side
  of `--no-deps`: a dependency that is stopped stays stopped (`make start-local` starts it).
  `ap-volumes` (**The services' user**, below) is the exception: they run it first.
- `start-*` need the images: after a pull, or the first time, use `make up-local` / `make up-cpu`.
- After `make gw-bootstrap` issued new keys, `make -C pacod-api recreate-gateway-clients[-local]`
  recreates the services that read them.

**The model cache.** The models live in the external Docker volume **`pacod-hf-cache`**, shared
by every pacod stack on the host (pacod-stack's too) and owned by none of their compose projects.
`make ensure-pacod-net` — run by every `up*` / `start*` target — creates it; `down -v`,
`make clean` and `make clean-local` leave it alone, so a teardown never costs the download again.
`make clean MODELS=1` / `make clean-local MODELS=1` (or `make -C pacod-api clean-models`) delete it,
and refuse while a container still mounts it. Once it is filled, `EMBEDDINGS_HF_OFFLINE=1` in
`pacod-api/.env` (or `.env.local`) makes `pacod-embeddings` load the models without asking
HuggingFace for updates — leave it at 0 on a host whose cache is still empty, or the first start
fails.

**The services' user.** No image of ours runs as root: the Python services are uid 10001 (`app`),
`ap-pgbouncer` is `pgbouncer`, the frontend `app`. The code in an image is root's, so a service
cannot change it; what it writes is in its volumes (`/srv/documents`, `/srv/readings`,
`/srv/app-releases`, `/srv/logs`, and `/model-cache` in `pacod-embeddings`).

- The one-shot **`ap-volumes`** runs before the services at every `up*` / `start*` / `rebuild-*`
  (`docker/volumes/own.sh`; `docker logs ap-volumes`). What root owns there becomes uid 10001's: the
  files from before the images had a user, and those of a restored backup. What somebody else owns
  stays theirs, and gets the group 10001 with the right to write.
- When it says `uid 10001 cannot write …`, the services do not start: the directory's file system
  refused the change (NFS, a read-only mount). Run the `chown` it prints on the host, as root. For a
  log directory it only warns; the service then runs without its log file.
- Files put into a volume by hand (`docker cp`, a root shell) are root's until the next start:
  `docker compose … run --rm --no-deps ap-volumes`, or `make start-cpu` / `make start-local`.
- **On a GPU host**, root could open `/dev/kfd` and `/dev/dri` whatever their group; uid 10001 needs
  the right `RENDER_GID` in `.env` (`stat -c %g /dev/kfd /dev/dri/renderD128`). With a wrong one
  `EMBEDDINGS_DEVICE=auto` runs on the CPU without an error. After the first start with these images:
  `docker exec pacod-embeddings python -c "import torch; print(torch.cuda.is_available())"` says
  `True`.
- **Upgrading.** Nothing to do with `make up*` or `rebuild-*`. A server's own
  `docker-compose.override.yml` that mounts something at `/root/.cache/huggingface` of
  `pacod-embeddings` must say `/model-cache`, or the models are downloaded into the container at
  every start; and one that moves a service's `/srv/logs` must move the same directory of
  `ap-volumes` (`/own/logs/<service>`). To go back to images that run as root, nothing is needed
  either: root can write what uid 10001 owns.
- **The images without this compose file** (Docker Hub): give what they mount to the user once, with
  the containers stopped: `chown -R 10001:10001 <the volume or directory>`.

**First deploy of this on a server.** `make up-cpu` creates `pacod-hf-cache` and copies the models
over from the volume it replaces, `pacod_pacod-embeddings-hf-cache` (2–4 GB, about a minute; a failed
copy removes the new volume, so the next run tries again). `pacod-embeddings` is recreated once
because its mount changed. Afterwards `docker volume rm pacod_pacod-embeddings-hf-cache` frees the
old copy. A server's own `docker-compose.override.yml` that names `pacod-embeddings-hf-cache` must
say `pacod-hf-cache` instead, or compose refuses to start.

## The gateway's configuration

The platform's gateway objects — providers, the platform's model ids with prices and capability
presets, organisation and workspace `pacod` (tag keys `purpose`, `site`, `profile`, `variant`),
grants, the end-user token limit `user-daily-tokens`, the workspace spend limit with alerts — are
two files imported by `scripts/gw_bootstrap.py` (`POST /system/config-import`, dry run first):

| File | Providers | Used by |
|---|---|---|
| `deploy/pacod-gw/platform-config.dev.json` | the mock, one per family (`mock-anthropic`, …) | `make gw-bootstrap` (default `GW_ENV=dev`) |
| `deploy/pacod-gw/platform-config.live.json` | the real providers | `GW_ENV=live` |

`make gw-bootstrap` is idempotent: objects keep their ids (an import updates in place and never
deletes), stored keys are probed and reissued only when they stop working, and the services that
read `.env.gateway` are recreated when it changed. It also registers the gateway agent `pacod-ap`,
binds the four keys to it, and has admin-api register each profile as an agent of its own
(`docs/LLM_GATEWAY.md`, **Registered agents**). **Upgrade the app's services before running a
bootstrap that binds the keys:** an older app names its profile in the request body, which a bound
key refuses (403) on every profile turn. Models, prices and limits may also be edited
in the console; to keep such a change, re-author the files (`python3 -I scripts/gw_bootstrap.py
--env dev --author` / `--author-live`, which converge the development gateway and write the
files) and commit them. Run them on a development gateway without real providers: `--author-live`
puts the live file's providers there with their ids, and deletes them again at the end, so it
refuses a gateway that has real providers with keys. Nor on one that syncs its prices from
pacod-aggregator: they would go into the files. A file that is up to date is left as it is; after an
upgrade of pacod-gw, what changes is what its presets and new fields add.

In the development file, the prices of the Anthropic and OpenAI models are **pinned**: these models
all call the mock's `claude-mock` and `gpt-mock`, which no price list has, so the gateway's sync could
never confirm a price and would report each as last checked long ago. The live file pins none.

### Real providers

Status: the switch to real providers has been prepared but **not yet run** with real keys.

1. Put the keys into `deploy/secrets/providers.env` with `make secret-set` (one per provider in use).
2. Production layout: `GW_ENV=live` on every gateway target (`make gw-up GW_ENV=live`, …) — pacod-gw's
   production compose file with every secret from `deploy/secrets/gw.env`.
3. Create a platform-admin token in the console (Platform → Access → Admin tokens, role
   `platform_admin`) and store it: `make secret-set FILE=pacod-api/.env.gateway NAME=GW_ADMIN_TOKEN`
   (only development signs in by itself).
4. `make gw-bootstrap GW_ENV=live` imports `platform-config.live.json` and the provider
   credentials. A server publishes neither the gateway's data plane nor its management API, which
   listens on `pacod-admin-net` only, so the target runs `scripts/gw_bootstrap.py` in a one-shot
   container (`python:3.13-slim`, `GW_BOOTSTRAP_IMAGE`, as your user) on `pacod-net` and
   `pacod-admin-net`, where they are `pacod-gw:8080` and `pacod-gw-admin:8081`. Two networks on
   one `docker run` need Docker 25 or later.

Every provider's timeout in the gateway must stay at least the app's `LLM_TIMEOUT_SECONDS` (180)
and `LOOP_LLM_TIMEOUT_SECONDS` (600): the configs carry 600 s.

### Azure OpenAI

Optional, beside either configuration: neither file holds it, and setting it does not switch the
mock to the live one. Put into `deploy/secrets/providers.env` (`make secret-set`):

| Name | Value |
|---|---|
| `AZURE_OPENAI_ENDPOINT` | The resource's endpoint as the Azure portal shows it, `https://<resource>.openai.azure.com` (an AI Foundry resource's `https://<name>.services.ai.azure.com` works too), or `mock` for the development gateway's emulation |
| `AZURE_OPENAI_DEPLOYMENTS` | The resource's deployments to offer, comma-separated (`gpt-5.6-luna,gpt-5.6-sol`); with `mock` it defaults to `gpt-5.6-luna` |
| `AZURE_OPENAI_API_KEY` | One of the resource's two keys; not needed with `mock` |

`make gw-bootstrap` then creates the provider `azure` from the gateway's preset (Azure's v1 API at
`<endpoint>/openai/v1`, the key sent as `api-key`), gives it the key, and adds a model
`azure/<deployment>` for each deployment, activated and granted to the organisation. Name each
deployment after its model, as the Azure portal does: the gateway suggests the capabilities and
the catalogue finds the price from that name, and the app recognises the model's family from it
(`azure/gpt-5.6-sol` is a reasoning model; `azure/prod-chat` is not recognised). A deployment the
resource lacks fails the gateway's probe, and one without a catalogue price cannot be activated:
both stay drafts, named in the output; price the second in the console and run the bootstrap
again. Nothing is deleted: a deployment dropped from the list keeps its model. The bootstrap
activates drafts only: a model retired or disabled in the console stays so until the console
takes it back. A model made with `mock` is free; once the endpoint is a real resource, the
bootstrap turns that off, as its calls cost money. Point a profile or `AGENT_PRIMARY_MODEL` at
`azure/<deployment>` to use it. A key is rotated like any provider's (`--rotate-credentials`); a
changed endpoint moves the provider on the next run.

## Identity (pacod-id)

- **The bootstrap admin** holds `id.admin`, `pacod.superuser`, `pacod.admin` and
  `gw.platform_admin`, so it administers the app, pacod-id and the gateway.
- **Admins and superusers** are role bindings at pacod-id. Grant them on the app's Users page,
  which acts at pacod-id as you, so pacod-id enforces who may grant what: an admin cannot make a
  superuser, and the last admin cannot be removed. pacod-id's own admin pages are at
  `<issuer>/admin`.
- **The catalogue.** The app's roles and permissions are `pacod-api/authz/pacod.yaml`. The api
  pushes it to pacod-id at boot. A role dropped from it is named in `RETIRED_ROLES`
  (`pacod-api/app/services/identity.py`), sent with the push as `migrate`: pacod-id removes its
  bindings rather than refusing the catalogue (409 `role_in_use`).
- **The OpenAI-compatible API** (`/v1/models`, `/v1/chat/completions` on `ap-api`, reachable on
  `pacod-net` and locally on 127.0.0.1:8000, not through the edge) takes the same tokens as the
  rest of the API: a person's pacod-id access token, a development token, or a pacod-id service
  account's `pidt_` token — the call is then the service account's own. A service account has no
  local user row, so no agent assignments: with a `pacod.admin` binding it sees every active
  agent, without one none.
- **Mail** (confirmation, password reset, invitations) is pacod-id's: `PID_SMTP_*` and
  `PID_EMAIL_FROM_*` in `deploy/secrets/id.env`. Set `PID_EMAIL_FROM_NAME` in a deployment:
  pacod-id's default sender name is `pacod-id`. Locally it always goes to mailpit. The app's own
  SMTP settings are only for the newsletter.
- **The look of the sign-in pages and mails** is the realm's `brand` in
  `pacod-api/docker/pacod-id/pacod-id.toml`. It must be one of pacod-id's built-in brands
  (`gateway`, `shop`, `bazaar`), or pacod-id refuses to start. The platform uses `gateway`: the
  base teal and gold, with the wordmark "pacod-gw · AI Gateway". pacod-id has no brand for the
  platform itself.

## pacod-broker

pacod-broker is the platform's catalogue of models, MCP servers, agents, tools and datasets. All of
this is off until a broker address is configured (`pacod-api/ARCHITECTURE.md` §9.1).

1. **The connection.** Either in the deployment — `BROKER_URL` (e.g. `http://pacod-broker:8060` on
   `pacod-net`) and `BROKER_TOKEN` in `pacod-api/.env.gateway`, then recreate `ap-api` and
   `ap-admin-api` — or, as a superuser, on the admin **Broker** page (**Connection**), with no
   restart. The token is a pacod-id service account's `pidt_` token holding `broker.consumer` and
   `broker.provider` at the platform (pacod-id's admin pages, or the full stack's bootstrap). The page
   shows where each setting comes from; **Test connection** asks the broker whether it answers and
   takes the token. A token entered there is stored encrypted (it needs `APP_SECRETS_KEY`) and goes
   only to the address it was saved with: changing the address asks for that broker's token (or
   "no token" for a broker in open mode). **Reset all to the deployment** forgets what the page set.
2. **The search tool.** Add the node "Platform catalogue" to an agent in the agent editor and
   publish: its planner can then call `broker_search`. Agents without it never search the broker.
3. **Offering an agent.** In the agent editor's Agent tab, under "pacod-broker", choose to whom it is
   offered and publish. A released agent is then announced (admin **Broker** page), and **anyone
   signed in to the platform's pacod-id may call it**, assigned or not.
4. **The agents' public address.** Offered agents are announced only with the agents' address set
   (`BROKER_AGENT_URL`, or the Broker page), and the MCP server only with its address
   (`BROKER_MCP_URL`). Both point at the optional edge site
   `platform/caddy/ap-agents.caddy`: mount it beside `ap.caddy` and set `AP_AGENT_API_SITE` (and
   `AP_AGENT_API_SITE_OPTIONS` for certificates and the redacted log). That site reaches `ap-api`
   with the caller's own bearer, so `AUTH_ALLOW_DEV_TOKENS` must never be set where it is mounted.
5. **When something fails.** The Broker page shows the broker's error and the announcer's last one;
   ap-admin-api logs `broker_announce_failed`, `broker_lease` and `broker_config_set`. A turn whose
   search failed says the catalogue was unavailable and goes on. Disconnecting (an empty address)
   withdraws the announcement but does not close an offered agent: it stays open to every signed-in
   caller until its offer is withdrawn in the agent editor. To update the client:
   `scripts/vendor-pacod-broker.sh [../pacod-broker]`, then rebuild the api and admin-api images.

**Models and templates from the broker.** The Broker page lists every model and embedding the broker
shows the platform's token, and every gateway template offered to it. A row is **usable now** when
the gateway already offers it: it is then in every model picker, under the name shown. Otherwise it
is **not in the gateway**: a platform admin accepts it in the gateway's model discovery (its link on
the page), which creates the model as a draft; once it is priced and active it is usable. A template
reaches consumers as the gateway offers it (`broker_offer` on the template; visibility `platform` or
`public` for every signed-in client, `organisation` for that organisation's clients only).

## Monitoring

`make monitor-up` (needs `monitoring/.env`, from `.env.example`; `make up-all` runs it when the file
exists). Prometheus scrapes the platform's jobs (`monitoring/prometheus/prometheus.yml.tpl`: the
edge, Qdrant, PostgreSQL, node, cAdvisor, pacod-id at `pacod-id:9170` and the gateway at
`pacod-gw:9100`, job `pacod-gw-core`, `instance=core`) and pacod-ap's own
(`platform/prometheus/ap.yml`, loaded through `scrape_config_files` — the fragment the full stack
loads too), all by name on `pacod-net`. The gateway console's Metrics page asks this Prometheus
(`PROMETHEUS_URL=http://pacod-prometheus:9090`).
Grafana (http://127.0.0.1:3300/monitoring, embedded in the admin console's Metrics page in
production) has the app's dashboards in the folder **pacod** and the gateway's in **pacod-gw**.
Alertmanager is the platform's only one; the gateway's rules are `monitoring/prometheus/alerts/gw.rules.yml`.
Caddy routes `/monitoring` to `pacod-grafana` behind the admin check, locally too; Grafana's
`GF_SERVER_ROOT_URL` (monitoring/.env) must name the origin the browser uses
(`http://localhost:8080/monitoring/` locally), or open Grafana directly.

## Backup and restore

```bash
make backup                                    # stack up; → ./backups/pacod-backup-<UTC>.tar.gz (0600)
make restore ARCHIVE=backups/pacod-backup-<UTC>.tar.gz [ARGS='--yes --overwrite-config']
```

The archive holds PostgreSQL globals and dumps of `pacod` and `pacod_id`; Qdrant snapshots; the
config and secrets (`.env`, `.env.gateway`, `deploy/secrets/`, the pacod-id and gateway
configuration, compose files, Caddyfiles, monitoring config, `data/`); the documents volume; with `REMOTE_HOST` set in `scripts/backup.env` the archive is also copied
there with scp. **The secrets must travel with the dumps**: `APP_SECRETS_KEY` decrypts the
admin-managed search keys and `PID_KEK` unseals pacod-id's signing keys. The archive is a secret.
Restore only previews config unless `--overwrite-config`; afterwards recreate the services that
read the restored env files (the script lists them). An older archive's Open-WebUI database dump
and data directory are skipped with a note. The gateway's own stores are backed up with
pacod-gw's tooling, not here.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Admin pages answer 503 `identity_unavailable` | The copy of pacod-id's feed is older than 60 s (`ID_MAX_STALENESS`): pacod-id is down or unreachable. Chat keeps working on the last copy. |
| Every LLM call 401s | The service's gateway key is blank or revoked: compose was run without `--env-file .env.gateway`, or run `make gw-bootstrap`. |
| Every profile turn answers 403 from the gateway ("this call is the agent pacod-ap's, not …") | The keys are bound to agents, but the running app is older than the bootstrap: deploy the app's services from the same commit (they name the agent in `x-gw-agent-id`). |
| Every gateway tool call of a signed-in person is refused ("not allowed") | `GATEWAY_USER_TOKENS` is on, but the gateway's key `pacod-api` may not carry people's tokens: set its `user_token_audiences` to `["pacod-api"]` in the console (Keys). |
| One agent's chats answer "switched off by the administrator" | Its gateway agent is disabled in the console (Workspace → Agents): the kill switch. Enable it there; unbinding it from a key does not stick. A repeated first-turn question may still be answered from the app's caches while it is off (no LLM call): clear the profile's response cache to stop that too. |
| A profile's calls are the agent `pacod-ap`'s, not its own | The profiles page shows why (Gateway agent column): pending (admin-api's next round, or `make -C pacod-api gw-agent-sync[-local]`), an id that is no gateway name, or a name another agent already has. |
| The gateway's management API answers 503 | Its copy of pacod-id's feed is stale (`identity_unavailable`); it recovers by itself. Only 401/403 mean a refused credential. |
| A local chat answers "echo: …" or is off-topic | The mock echoes. Script the classifier/planner replies first (`POST 127.0.0.1:19000/__mock/script`, see `scripts/smoke_gateway_turn.sh`). A repeated question is served by the response cache. |
| Admin LLM figures are 0 with a "gateway did not answer" note | admin-api could not read the gateway's reports (`GATEWAY_REPORT_TOKEN`, the workspace ids in `.env.gateway`, or the gateway is down). |
| Docker builds fail, PostgreSQL crash-loops with "No space left" | The Docker VM's disk is full (the CPU ingestion image alone is ~10 GB; a rebuild needs much more transiently). `docker builder prune -f`, build one image at a time, check with `docker run --rm alpine df -h /`. PostgreSQL and pacod-id recover once space is free. |
| A person exists at pacod-id but not on the Users page | The page lists the app's shadow rows; a row appears with the person's first request to the API. |
| Every start of `pacod-embeddings` downloads the models again | Its volume is not the shared `pacod-hf-cache` (an old override file, a hand-run compose without the Makefile). `docker volume inspect pacod-hf-cache`, then `make ensure-pacod-net`. |
| `ap-volumes` exits with 1 and nothing else starts | A volume or directory the services' user cannot write, named in `docker logs ap-volumes` (Re-deploying and restarting, **The services' user**). |
| `pacod-embeddings` is slow on a GPU host | It cannot open the GPU: `RENDER_GID` (the same place). |
| `external volume "pacod-hf-cache" not found` | Compose was run without the Makefile, which creates it: `make -C pacod-api ensure-hf-cache` (or `docker volume create pacod-hf-cache`). |
| `pacod` containers collide with another checkout | The original pacod uses the same compose project name and container names: do not run both on one Docker host. |
| "container name `/pacod-postgres` is already in use" | Another pacod stack (pacod-id, pacod-gw, pacod-cms, pacod-kb standalone, or pacod-stack) runs its own copy of a shared component: only one of each `pacod-*` may run on a host. Stop the other stack. |

## Upgrading to the pacod-net names

The services, containers and volumes were renamed to the shared convention (api → `ap-api`,
postgres → `pacod-postgres`, …); the networks `agent-net` and `pacod-link` are gone. Once:

1. Stop everything with the **old** checkout (`make down-all`, `make monitor-down`), then check out
   the new one. `docker network rm agent-net pacod-link` when nothing uses them.
2. The database volume keeps its old name (`pacod_postgres_data`, pinned in
   `docker-compose.standalone.yml`), and so does the local Qdrant volume (`pacod_qdrant_data`); the
   server's Qdrant, Caddy and log data are bind mounts under `/data` and stay (the services' log
   files are now `<service>.log`, not `pacod-agent.log`: see **Logs**).
3. The other named volumes have new names, and start empty unless copied. Copy the uploads (the
   only irreplaceable one) before the first start:

   ```bash
   docker volume create pacod_ap-documents-data
   docker run --rm -v pacod_documents_data:/from:ro -v pacod_ap-documents-data:/to alpine \
     sh -c 'cp -a /from/. /to/'
   ```

   The same works for `pacod_redis_data` → `pacod_ap-redis-data` (sessions and caches; without it
   everybody signs in again). The models now live in the external volume `pacod-hf-cache`, which `make ensure-pacod-net`
   creates and, the first time, fills from `pacod_pacod-embeddings-hf-cache` when that exists;
   copying `pacod_hf_cache` → `pacod-hf-cache` the same way only saves the model download. The
   monitoring volumes (`pacod-monitoring_prometheus_data`, `…_grafana_data`) become
   `pacod-monitoring_pacod-prometheus-data` / `…_pacod-grafana-data`.
4. `make secrets-init` rewrites `PID_DATABASE_URL` in `deploy/secrets/id.env` to the host
   `pacod-postgres` and adds `GW_DB_PASSWORD` to `deploy/secrets/gw.env`. The gateway's data moves
   from its own PostgreSQL into the platform's (`pacod_gw`, a fresh database, made by
   `pacod-db-init` whenever `GW_DIR` holds pacod-gw's `platform/postgres/gw-db.sh` — `make up-all`,
   `make up-local`, `make up`/`up-api`). Its old PostgreSQL volume (`pacod-ap-gw_postgres-data`) is
   left behind: `make gw-bootstrap` (with `GW_ENV=live` on a server) brings back everything
   `platform-config` describes, the providers' keys and the app's keys; anything else made in the
   console (users' tokens, extra workspaces) needs a `pg_dump` of the old database restored into
   `pacod_gw` as the role `pacod_gw` before the gateway's first start.
5. Remove the old volumes with `docker volume rm` once the new stack works.

## Upgrading: Open-WebUI removed

Open-WebUI (the alternative chat UI on `ai.<domain>`, locally :3000) is gone: the app's own chat
is the chat UI. Its service, its sites and port 3000, its SSO bridge, the `pacod-webui` service
account's role and `make id-bootstrap` were removed. Nothing is deleted automatically; once the
new checkout runs:

1. A still-running `ap-open-webui` container is now an orphan of the compose project:
   `docker rm -f ap-open-webui` (or `docker compose … up -d --remove-orphans` in `pacod-api/`).
2. Its database, which `pacod-db-init` no longer creates:
   `docker exec pacod-postgres dropdb -U pacod --force openwebui`. `--force` ends the connections
   a still-running old `ap-pgbouncer` may hold to it.
3. Its data: on a server the bind mounts under `/data/openwebui` (`rm -rf /data/openwebui`);
   locally the named volumes — `docker volume ls | grep open-webui`, then `docker volume rm` each
   (e.g. `pacod_ap-open-webui-data`, `pacod_ap-open-webui-logs`; older checkouts named it
   `pacod_open_webui_data`).
4. The service account `pacod-webui` at pacod-id: the api's next catalogue push removes its
   binding of the retired role `pacod.webui_service`, so it holds no role; its `pidt_` token would
   still sign in as a service account without rights. Delete the account in pacod-id's admin
   (`<issuer>/admin`), which revokes the token, and drop `PACOD_WEBUI_SERVICE_TOKEN` from
   `pacod-api/.env.gateway`.
5. The variables `OPENWEBUI_URL`, `WEBUI_SECRET_KEY`, `WEBUI_ADMIN_EMAIL`, `WEBUI_ADMIN_PASSWORD`
   (`pacod-api/.env`) and `LOCAL_OPENWEBUI_URL` (`.env.local`) are read by nothing any more and
   may be deleted.

Analytics rows written before the removal keep the site `openwebui`; they stay in the database and
are shown and filtered under that name. New `/v1/*` calls without a trusted site header count as
`unknown`.
