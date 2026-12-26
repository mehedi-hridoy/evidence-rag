# Running the full stack

**The default LLM is a fake** (`EVIDENCERAG_LLM_PROVIDER=fake`): everything works, but the answers
are placeholders. Production with the local model needs at least 8 GB of RAM. **Images must be
rebuilt after every pull** (`up -d --build`): an old image refuses to start against a newer database.

## Local use

    scripts/start.sh

db and llm run in Docker, api and web on the host (the api's torch models and the LLM do not both
fit in a small Docker VM). Needs Docker, uv and Node 20.9 or newer. Set the model up once with
`evidencerag llm setup` (the script prints the exact command if it is missing). Values in the
environment or `backend/.env` win over the script's defaults and `deploy/llm/local.env`; set
`EVIDENCERAG_LLM_BASE_URL` to use another OpenAI-compatible endpoint (an API key without a URL
means OpenAI). The script stops before an unbacked-up Postgres image change
(`EVIDENCERAG_DB_UPGRADE_OK=1` continues) and before migrating a remote database
(`EVIDENCERAG_ALLOW_REMOTE_DB=1`).

## Docker only

One machine:

    docker compose --profile app up -d --build
    # web: http://127.0.0.1:3000   api: http://127.0.0.1:8000/api/v1/health
    docker compose --profile app stop api web

`docker compose up -d db` still starts only Postgres (tests, local dev).
The api container applies migrations (`evidencerag migrate`) on every start, then runs
uvicorn with ONE worker (ADR-0031: the SSE event log is in memory).

## Configuration

Settings use the `EVIDENCERAG_` prefix. Put secrets in `backend/.env` (optional, git-ignored,
read by compose as `env_file`; never baked into images).

| Variable | Default in compose |
|---|---|
| `EVIDENCERAG_DATABASE_URL` | `db:5432` inside the network |
| `EVIDENCERAG_EMBEDDER` | `fake` (image built without model) |
| `EVIDENCERAG_LLM_PROVIDER` | `fake` |
| `EVIDENCERAG_CORS_ORIGINS` | localhost/127.0.0.1:3000 (JSON list) |

Build args: `WITH_MODEL` (api), `NEXT_PUBLIC_API_BASE` (web; baked in at build time, so
rebuild web after changing it).

## Real embedder and LLM

- Embedder: `WITH_MODEL=true docker compose --profile app build api` (adds torch and
  sentence-transformers, large image), then set `EVIDENCERAG_EMBEDDER=e5` in `backend/.env`.
  The image bakes the pinned e5, reranker and NLI models (safetensors only) at build time and
  runs with `HF_HUB_OFFLINE=1`; nothing downloads at runtime. Check offline loading with
  `docker run --rm --network none --entrypoint python <image> -m evidencerag.adapters.model_cache check`.
- LLM: in `backend/.env` set `EVIDENCERAG_LLM_PROVIDER=openai`, `EVIDENCERAG_LLM_API_KEY=...`,
  and optionally `EVIDENCERAG_LLM_BASE_URL` / `EVIDENCERAG_LLM_MODEL`. A hosted LLM through
  `--profile app` also needs `EVIDENCERAG_LLM_REASONING_EFFORT=` (empty): the default `none` is
  for the local runtime and hosted providers may reject it.
- Hosted embedder, for servers too small for the local models (ADR-0067):
  `EVIDENCERAG_EMBEDDER=gemini` and `EVIDENCERAG_EMBEDDER_API_KEY`. Document text and questions go
  to Google. With Gemini as the LLM too, set `EVIDENCERAG_LLM_SEND_SEED=false` and
  `EVIDENCERAG_VERIFIER_TIMEOUT_S=10`. Index existing collections again after a switch.
- Backup LLM for chat (optional, ADR-0066): set `EVIDENCERAG_LLM_BACKUP_BASE_URL`, `_API_KEY` and
  `_MODEL` to use a second provider when the first is rate-limited or down.

## Smoke test

`scripts/smoke.sh [BASE_URL]` (default `http://127.0.0.1:8000`) runs health, upload, index build, chat, stream and citation checks against the stack, and prints PASS or FAIL.

## Production (public instance)

Requires Docker Compose v2.24.4 or newer (the prod override uses `!reset`/`!override`); check with `docker compose version`.

Caddy terminates TLS (automatic Let's Encrypt) and is the only service publishing ports
(80/443). `/api/*` goes to api:8000 (response buffering off for SSE), everything else to
web:3000, on one origin. api, web and db publish no host ports. The `app` profile is
unchanged. See ADR-0037.

1. VPS with Docker and the compose plugin; clone the repo.
2. DNS: an A record (and AAAA if IPv6) for `$DOMAIN` pointing at the VPS. It must resolve
   before first start or the certificate request fails.
3. Firewall: allow inbound 22 (ssh), 80 and 443 (tcp, and 443/udp for HTTP/3) only.
   Note Docker-published ports bypass ufw; only Caddy publishes any, which keeps this safe.
4. `cp .env.prod.example .env.prod` and set `DOMAIN`, `ACME_EMAIL`, `POSTGRES_PASSWORD`,
   `EVIDENCERAG_ACCESS_KEYS` and the LLM variables.
5. Start (`NEXT_PUBLIC_API_BASE` is set to `https://$DOMAIN` by the override and baked in at
   build time):

       alias dcp='docker compose --env-file .env.prod -f docker-compose.yml -f docker-compose.prod.yml --profile prod'
       dcp up -d --build

   Check: `curl https://$DOMAIN/api/v1/health`.

Real embedder (e5): set `WITH_MODEL=true` and `EVIDENCERAG_EMBEDDER=e5` in `.env.prod`, then
`dcp build api && dcp up -d`. The image is large; it bakes the pinned e5, reranker and NLI models
and runs offline (`HF_HUB_OFFLINE=1`), so there is no model cache volume.
Hosts that ran an older version should `docker volume rm <project>_hfcache`.

Backups (host cron, daily 03:15, keep 14 days):

    15 3 * * * cd /opt/evidence-rag && docker compose --env-file .env.prod -f docker-compose.yml -f docker-compose.prod.yml exec -T db pg_dump -U evidencerag evidencerag | gzip > /var/backups/evidencerag-$(date +\%F).sql.gz && find /var/backups -name 'evidencerag-*.sql.gz' -mtime +14 -delete

Updating: `git pull && dcp up -d --build` (migrations run on api start; Caddy keeps its
certificates in the `caddy_data` volume).
If the update changes the `db` image, follow "Upgrading the Postgres image" below first.

Logs: `dcp logs -f --tail=100 api` (also `web`, `caddy`, `db`).

## Public demo: private spaces (ADR-0069)

`EVIDENCERAG_DEMO=true` gives every browser its own space: visitors see only what they added,
plus the sample collections. Runs, comparisons, evaluation and pipeline configs are closed.
Data that exists already belongs to the operator and is shown to nobody.

Startup fails unless all of these hold:

- `EVIDENCERAG_EXPOSE_DOCS=false`
- rate limits are on (`EVIDENCERAG_RATE_LIMIT_ENABLED`, on by default)
- `EVIDENCERAG_TRUSTED_PROXIES` lists the proxy in front of the API (JSON list of CIDRs)

Turn it on only together with web pages that send the `X-Visitor` header. Visitors have no
access key, so leave `EVIDENCERAG_ACCESS_KEYS` empty on the demo (the compose prod override
currently requires a value; set the variables directly on the host that serves the demo).

Samples are chosen on the server, not over HTTP (the id or the name of a collection):

    evidencerag samples mark "My sample"
    evidencerag samples unmark "My sample"

Visitors can read a sample and chat with it, but not change it. A collection that a visitor
made cannot be marked.

### Optional login with Google

Off unless `EVIDENCERAG_GOOGLE_CLIENT_ID` is set on a demo; then `/api/v1/health` gives it to the
page. No client secret is used, no billing account or card is needed.

1. In Google Cloud Console, "Google Auth Platform": set up the consent screen for external users
   with no extra scopes, and publish it (in testing mode only listed test users can sign in).
2. Create a client of type "Web application". Under "Authorized JavaScript origins" put the
   address of the pages (for example `https://your-app.vercel.app`, and `http://localhost:3000`
   for local work). No redirect URI.
3. Set the client id as `EVIDENCERAG_GOOGLE_CLIENT_ID`. Run `evidencerag migrate` first
   (migration 0017).

The API stores a hash of Google's user id and, per signed-in browser, a hash of its secret and
an expiry 30 days ahead. No name, email or picture. Signing in moves that browser's files and
chats to the account, and what it used today counts against the account. The limits are the
same as for a visitor. "Delete my data" on an account also signs out all its browsers. The API
fetches Google's public keys (and keeps them) to check a token, so it needs outbound HTTPS.

### Daily limits, small uploads and expiry

Counted per Pacific day, as `[visitor, network, whole site]`:

| Variable | Default |
|---|---|
| `EVIDENCERAG_DEMO_LIMIT_QUESTIONS` (regenerating counts) | `[20,40,150]` |
| `EVIDENCERAG_DEMO_LIMIT_PASSAGES` (new passages embedded) | `[170,255,540]` |
| `EVIDENCERAG_DEMO_LIMIT_FILES` | `[5,10,60]` |
| `EVIDENCERAG_DEMO_LIMIT_ITEMS` (new collections and chats) | `[40,80,1000]` |
| `EVIDENCERAG_DEMO_QUESTIONS_PER_MIN` (whole site) | `5` |

Uploads are one file at a time:

| Variable | Default |
|---|---|
| `EVIDENCERAG_DEMO_MAX_FILE_BYTES` | `5242880` |
| `EVIDENCERAG_DEMO_MAX_PDF_PAGES` | `40` |
| `EVIDENCERAG_DEMO_PARSE_TIMEOUT_S` (reading one file) | `90` |
| `EVIDENCERAG_DEMO_MAX_PASSAGES_PER_FILE` | `85` |
| `EVIDENCERAG_DEMO_EMBED_BATCH` | `20` |
| `EVIDENCERAG_DEMO_EMBED_PASSAGES_PER_MIN` | `85` |

`EVIDENCERAG_PARSE_MEMORY_MB` (default `1024`, in every mode) caps each process that reads a
PDF or a large text file. There can be two at once, so on a 512 MB server set `128`.

A file is counted when reading starts. It is given back only if it turns out within 10
seconds to be a duplicate or too long; a file that cannot be read, or an upload the visitor abandons, stays counted.

A chat is deleted 7 days after its last message and a collection 7 days after its last upload,
once no chat uses it (30 days for accounts). What a visitor deletes, and "Delete my data", goes
at the next sweep. The sweep runs when the API starts and every hour while it is awake. Samples
and your own data are never touched. Vectors of a build that was cancelled stay up to 2 days.
A database provider's history or backups keep deleted rows until their own retention ends.

### On a free host (Render and Neon)

- `EVIDENCERAG_WARMUP_ENABLED=false`: no model calls at every start.
- Use a new, empty Neon database, and its **direct** connection string, not the pooled one (the
  API keeps its own pool and holds session locks, which a transaction pooler breaks).
- `EVIDENCERAG_LLM_FIRST_TOKEN_TIMEOUT_S=6`: a hosted model that is silent for 6 seconds is given up for the backup
  model, which gets 6 seconds too. Set it only together with a backup. The default of 30 is for a model on your own computer.
- Health check path: `/api/v1/alive`. It answers without the database. `/api/v1/health` queries
  it, so a check every few seconds would never let the free database sleep. A cron job may call
  `/api/v1/alive` every 10 minutes to keep the host awake; the database still sleeps, apart from
  the hourly sweep.

- `PORT=8000`: the image listens there, and Render otherwise expects 10000.
- `FORWARDED_ALLOW_IPS=127.0.0.1`, so that only our own code reads the visitor's address. Render is
  behind Cloudflare, so `EVIDENCERAG_TRUSTED_PROXIES` needs the private ranges (`10.0.0.0/8`,
  `172.16.0.0/12`, `192.168.0.0/16`, `100.64.0.0/10`, `127.0.0.0/8`) and
  [Cloudflare's](https://www.cloudflare.com/ips/).
- `EVIDENCERAG_CORS_ORIGINS` holds the address of the pages, and the pages are built with
  `NEXT_PUBLIC_API_BASE` set to the address of the API.
- A question used one or two model requests in our tests, not the worst case of six, so
  `EVIDENCERAG_DEMO_LIMIT_QUESTIONS=[30,90,300]` still fits two free Gemini models. On a bad day the free
  requests can run out before the limit does; `[20,40,150]` is the setting that is always safe.
- Google's sign-in button does not work behind `deploy/Caddyfile`, which sets stricter headers.
- The sample documents: [samples/README.md](../samples/README.md).

### Before opening the demo

Check the visitor's address is read correctly. Ask a question from two different internet
connections (say home and a phone's mobile data): `SELECT DISTINCT subject FROM usage WHERE
scope = 'network';` must show two rows. Then send a request with a forged header
(`X-Forwarded-For: 203.0.113.9`): there must be no third row. One row for both means the proxy is
missing from `EVIDENCERAG_TRUSTED_PROXIES`; a row with the forged address means it lists too much.

## Upgrading the Postgres image (18.2 to 18.7, #204)
Same major version and same Debian release, so an existing `pgdata` volume starts on the new image without a dump and restore, and no reindex is needed. Take a backup first, outside the repo.

Local development:

```bash
docker compose exec -T db pg_dump -U evidencerag -Fc evidencerag > ~/evidencerag-before-18.7.dump
docker compose up -d --wait db    # recreates the container on the new image, keeps the volume
docker compose exec db psql -U evidencerag -d evidencerag -c 'ALTER EXTENSION vector UPDATE'
```

Production: the same three steps with the `dcp` alias above instead of `docker compose` (same database user and name), and the dump in `/var/backups`. Do them after `git pull` and before `dcp up -d --build`.

`ALTER EXTENSION` applies per database. Until it is run, vector search keeps working with the older extension version.
