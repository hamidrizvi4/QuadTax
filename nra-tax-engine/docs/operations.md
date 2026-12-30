# Operations & Deployment

This document covers running `nra-tax-engine` in production: required
configuration, secret handling, process supervision, logging/audit
persistence, alerts, output retention, TLS, and deploy mechanics. It describes only
what actually exists in this repo today — see `src/api/main.py`,
`src/api/auth.py`, `src/orchestrator/audit.py`, and `.env.example` as the
source of truth if this doc and the code ever disagree.

For local development setup, see the README's "Getting Started" section.
This document is the production-facing counterpart. Docker/ECS/Kubernetes
templates are in [deployment_examples.md](deployment_examples.md).

---

## 1. Required environment variables

All configuration is read from the process environment (typically via a
`.env` file loaded by whatever process manager starts the app — the engine
itself does not load `.env` automatically at import time, so make sure your
process supervisor or shell sources it before `uvicorn`/`gunicorn` starts).

| Variable | Required? | Purpose | Fail-closed behavior when missing/placeholder |
|---|---|---|---|
| `QUADTAX_API_KEY` | **Required in production** | Bearer token protecting every data endpoint (`/api/v1/ocr`, `/draft`, `/submit`, `/filings/…`). Checked in `src/api/auth.py::require_api_key`. | If unset, the server **refuses to start**. If it becomes unset later, **or is still equal to the literal `.env.example` placeholder value `change-me-to-a-long-random-secret`**, every authenticated request gets **HTTP 503** ("Service unavailable: authentication not configured"), not a 401. This is deliberate fail-closed behavior — a system handling SSN/ITIN PII must never run reachable-but-unauthenticated because someone forgot to change the example value. |
| `QUADTAX_STORAGE_KEY` | **Required** | Encrypts everything the engine keeps on disk (`src/vault.py`, AES-256-GCM). Make one with `python -m src.cli new-key`. See §2 for changing it. | The server **refuses to start** without 32 random bytes. |
| `QUADTAX_SITE_URL` | **Required in production** (default `http://localhost:3000`) | The address filers see, for example `https://example.com`, without a path. Passkeys belong to its host name: `www.example.com` and `example.com` are two different sites, so redirect one to the other. With `https` the session cookie is marked secure. | With a wrong address nobody can sign in. |
| `QUADTAX_ACCOUNTS_DB` | Optional (default `accounts.sqlite3` in `QUADTAX_FILINGS_DIR`) | Accounts, passkeys, sessions and signed consents. Must survive a deploy and be backed up. | N/A |
| `QUADTAX_COMPANY_NAME` | Optional (default `QuadTax`) | Your legal name in the consent that filers sign. | N/A |
| `QUADTAX_MODEL_HOSTS` | Optional, OpenRouter only (default `coreweave,modelrun`) | The only hosts OpenRouter may use. The consent names them, so a change asks every filer to sign again. Before you add one, check on OpenRouter that it is in the United States and keeps nothing. | A paper is not read when none of them can. |
| `QUADTAX_ALERT_WEBHOOK` | Recommended, engine **and** website | Webhook of a Slack, Google Chat or Discord channel for error alerts. See §4. | Unset = errors are only in the log. |
| `OPENAI_API_KEY` | Required for reading documents only | Reads uploaded documents (`src/intake/document_extractor.py`). Computing the return never uses it. Read directly by the `openai` SDK inside `src/llm_config.py`. | Not fail-closed at the API-auth layer — the server starts, and `/draft` and `/submit` work. `GET /api/v1/healthz` reports `llm_api_key_configured: false` so you can see the gap without triggering a live LLM call. If unset, every upload is reported as unreadable. |
| `OPENAI_BASE_URL` | Optional | Routes OpenAI-SDK calls through an alternate OpenAI-API-compatible provider (e.g. OpenRouter) instead of `api.openai.com`. Read in `src/llm_config.py`. | Unset = default OpenAI endpoint. With OpenRouter, every request demands hosts with zero data retention. |
| `OPENAI_PRIMARY_MODEL` / `OPENAI_SECONDARY_MODEL` | Optional | Override the `gpt-4o-2024-08-06` / `gpt-4o-mini` model pair used for structured-output calls (`src/llm_config.py`). Note: when pointing at OpenRouter, ids must be vendor-prefixed (e.g. `openai/gpt-4o`). | Defaults hardcoded in `llm_config.py`. |
| `OPENAI_FALLBACK_MODELS` | Optional, OpenRouter only | Comma-separated models to try, in order, when the primary one is busy or down. One filing makes 5 to 7 requests. Free models do not work here: their hosts may keep what they receive, so the engine refuses them. | Unset = when the primary one is busy, the filer is asked to try again in a minute. |
| `QUADTAX_SEND_IMAGES` | Optional (default `false`) | By default pages are read on this server (`src/intake/local_ocr.py`, instant for digital PDFs, 1 to 3 seconds for a scan or photo) and only text goes to the model. `true` sends page images to a vision model instead and skips the second reading, which compares every box with its position on the page (`src/intake/boxes.py`). | N/A |
| `QUADTAX_DUAL_EXTRACT` | Optional | Set to `true` to enable a second-model cross-check of numeric OCR fields; a mismatch routes the filing into the human-review gate instead of silently trusting one extraction. See `src/agents/_llm_safety.py`. | Unset = single-extraction path only. |
| `QUADTAX_CORS_ORIGINS` | Optional (default: `http://localhost:3000,http://127.0.0.1:3000`) | Comma-separated list of allowed CORS origins, read in `src/api/main.py`. **Must be pinned to your real frontend origin(s) in production** — the localhost defaults are dev-only and won't match a deployed frontend. | N/A — CORS just rejects browser requests from unlisted origins; it doesn't fail closed at startup. |
| `QUADTAX_AUDIT_DIR` | Optional | Folder for the encrypted decision log of each filing. See §4. | Unset = nothing is written. |
| `QUADTAX_FILINGS_DIR` | Optional (default `outputs`) | Where finished returns are written, encrypted, one directory per filer and filing. | N/A |
| `QUADTAX_RETENTION_HOURS` | Optional (default `24`) | Returns older than this are deleted hourly and can no longer be downloaded. | N/A |
| `QUADTAX_TRUSTED_PROXIES` | Optional (default `1`) | How many of your own proxies add an address to `X-Forwarded-For`. Rate limits count per visitor, and the engine reads the visitor's address that many places from the end of that header; what stands before it can be made up. See §6. | Too low: all visitors share one limit. Too high: visitors can dodge the limit. |
| `QUADTAX_RATE_LIMIT_STORAGE` | Optional (default `memory://`) | Where rate-limit counters live. In memory, every worker counts separately; use `redis://…` to count together (needs `pip install redis`). | N/A |

**Fail-closed summary:** the server does not start without `QUADTAX_API_KEY` and a real
`QUADTAX_STORAGE_KEY`, and a placeholder API key takes down every endpoint, so a bad
deploy is immediately visible rather than silently insecure.
`OPENAI_API_KEY` fails at the point of
use, and `GET /api/v1/healthz` surfaces the gap proactively via
`checks.api_key_configured` / `checks.llm_api_key_configured` so you can
catch a missing key before a user hits it.

### Settings in the OpenRouter account

The engine asks for hosts that keep nothing with every request. Three things can only be set in
the account:

1. **Privacy settings → "ZDR only".** Normal accounts also allow "Safety Retention" hosts, which
   may keep any prompt to look for abuse, even for requests that ask for zero retention.
2. **"Input & Output Logging" and "Temporary Output Storage" off.** OpenRouter's data agreement
   allows Social Security numbers and financial data only under these conditions.
3. **US-only processing (recommended).** On the Business plan, set
   `OPENAI_BASE_URL=https://us.openrouter.ai/api/v1`. OpenRouter then handles the text only in the
   United States, and a request fails rather than leave. Not tried yet: first check that the model
   you use is offered at that address. OpenRouter's terms do not allow this address for people who
   are in the EU, the UK or Switzerland, so ask your lawyer about filers who have left the US.

OpenRouter screens every request for child abuse images and may keep what it flags. The consent
says so.

### Pre-deploy checklist

Before pointing real traffic at a deployment, confirm:

```bash
curl -s https://your-deployment/api/v1/healthz | python3 -m json.tool
```

returns `"status": "ok"` with every check `true`. A `503` with
`"status": "degraded"` means at least one of `api_key_configured`,
`llm_api_key_configured`, `templates_present` or `storage_ready` (writable, with 300 MB
free) is false — the response body tells you which.

---

## 2. Secret management

- **Never commit `.env`.** `nra-tax-engine/.env.example` is the template;
  copy it to `.env` locally and to your platform's secret store
  (environment variables in your hosting provider's dashboard, a secrets
  manager, CI secrets, etc.) in production. Verify `.env` is in
  `.gitignore` before your first commit in any fork/clone.
- **Rotate `QUADTAX_API_KEY` before any real deployment.** The value
  shipped in `.env.example` (`change-me-to-a-long-random-secret`) is
  intentionally recognized and rejected by `src/api/auth.py` — the server
  will not serve authenticated traffic with that value. Generate a real
  secret, e.g.:
  ```bash
  python3 -c "import secrets; print(secrets.token_urlsafe(32))"
  ```
  Treat this as a normal API credential: unique per environment (dev/
  staging/prod should not share one), rotated on suspected compromise or
  personnel changes, and never logged (the comparison in `auth.py` uses
  `hmac.compare_digest` and only logs that the check failed, never the
  submitted value).
- **`QUADTAX_STORAGE_KEY`** opens every stored return and consent. Keep it in the secret
  store of your hosting provider, not in the same place as the disk or its backups. Give
  a second person access to a copy: signed consents are kept for three years, and without
  the key nobody can read them again.
  To change it, put the new key in front and keep the old one: `QUADTAX_STORAGE_KEY=new,old`.
  After two days all returns under the old key are gone and the consents are locked again
  with the new one, so remove the old key. Do this once a year, when someone who knew it
  leaves, or at once when it may have leaked. It also makes old backups unreadable.
- **The frontend must never hold this key client-side.** Per the README's
  auth note, the Next.js client only talks to same-origin proxy routes
  (`/api/ocr`, `/api/draft`, `/api/submit`, `/api/filings/…`) that hold `QUADTAX_API_KEY`
  server-side (as a non-`NEXT_PUBLIC_` env var). Confirm this convention
  is preserved in any new client route before shipping it.
- **`OPENAI_API_KEY`** can spend money, also with a free primary model: set a limit at the provider.
  `/ocr` is limited to 60 requests a minute per visitor and 600 for everyone together
  (`src/api/rate_limit.py`).

---

## 3. Production process: running the ASGI app

The entrypoint is the FastAPI instance `app` in `src/api/main.py`, i.e.
**`src.api.main:app`**, run from the `nra-tax-engine/` directory (module
resolution depends on `src` being importable from cwd, matching how the
dev command and test suite already invoke it).

Development uses `uvicorn --reload`, which is single-process and
unsuitable for production. For production, run without `--reload` and with
multiple workers:

Install exactly the packages that were tested. The lock file holds their versions and
checksums; the command that renews it after a change in `pyproject.toml` is in its
first lines.

```bash
pip install --require-hashes -r requirements.lock
```

Only the Next.js server talks to the engine, so do not expose port 8000 to the
internet. Use `127.0.0.1` when both run on one machine, else a private network.

**Option A — uvicorn with multiple worker processes:**
```bash
cd nra-tax-engine
uvicorn src.api.main:app \
  --host 127.0.0.1 \
  --port 8000 \
  --workers 4
```

**Option B — gunicorn managing uvicorn workers (more production process
control: graceful worker restarts, PID file, logging config):**
```bash
cd nra-tax-engine
pip install gunicorn   # not currently in pyproject.toml — add it before using this path
gunicorn src.api.main:app \
  --workers 4 \
  --worker-class uvicorn.workers.UvicornWorker \
  --bind 127.0.0.1:8000 \
  --access-logfile - \
  --error-logfile -
```

Run **one worker per CPU core**. Filling PDFs is pure CPU work, so each worker
process renders one filing at a time (about 0.8 s) and more threads do not help.
Workers share nothing except `QUADTAX_FILINGS_DIR`; rate-limit counters are per
worker unless `QUADTAX_RATE_LIMIT_STORAGE` points at Redis.

**Memory.** Each worker reads up to 30 uploads at once and opens two files at a time,
each in a separate program. A normal paper needs 50 to 200 MB for a moment, the largest
picture allowed (60 megapixels) about 700 MB. Plan 2 GB per worker.

Run under a process supervisor (systemd unit, Docker `restart: unless-stopped`,
or your platform's process manager) so a crashed worker is restarted
automatically. A minimal systemd unit:

```ini
[Unit]
Description=QuadTax NRA Tax Engine API
After=network.target

[Service]
WorkingDirectory=/opt/quadtax/nra-tax-engine
EnvironmentFile=/opt/quadtax/nra-tax-engine/.env
ExecStart=/opt/quadtax/nra-tax-engine/.venv/bin/uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --workers 4
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

---

## 4. Errors, alerts and logs

**Alerts.** With `QUADTAX_ALERT_WEBHOOK` set, every error of the engine
(`src/api/alerts.py`) and of the website (`src/lib/alert.ts`) goes to your chat channel:
what kind of error, and where in the code. The same error is told once an hour per
process, with the number held back in between. To set it up:

1. In Slack: *Apps → Incoming Webhooks → Add*. In Discord: *Channel settings →
   Integrations → Webhooks*. Copy the address and treat it like a password.
2. Set it for the engine and for the website, then run `python -m src.cli test-alert`.
   "The key is wrong or its credit is used up" means that no paper can be read until you add
   credit at the provider or raise the spending limit of the key.
3. Let an outside monitor (UptimeRobot, Better Stack or similar) call
   `https://your-site/api/health` every few minutes. It answers 503 when the engine is
   down or cannot store returns. Alerts cannot tell you that: a dead server sends nothing.

**Personal data.** `src/api/private_logs.py` keeps it out of the log and the alerts: an
error is reported with its kind and the lines of code it passed through, but without its
message, and ids are cut to six letters. A filer who sees "Reference: 4e018c156c38" gives
you the text to search for. Never paste a filer's data into the alert channel.

**The decision log** (optional, `QUADTAX_AUDIT_DIR`) keeps the reason for every number of a
return in `<dir>/<filing>/audit.sealed`: encrypted, without names, addresses and account
numbers, and deleted with the filing. Read one with `python -m src.cli read-log FILING_ID`.

---

## 5. What is kept, and for how long

| What | Where | Until |
|---|---|---|
| Uploaded papers | Memory only | They are read |
| Single forms while they are made | `/dev/shm`, a disk in memory | The packets are ready |
| Finished packets and the results page | `QUADTAX_FILINGS_DIR`, encrypted | `QUADTAX_RETENTION_HOURS` (24), the filer deletes them, or three newer ones exist |
| Decision log | `QUADTAX_AUDIT_DIR`, encrypted | With its filing |
| Sessions | `QUADTAX_ACCOUNTS_DB`, as hashes | 30 minutes without use, at most 12 hours |
| Account and passkey (no name, no email) | `QUADTAX_ACCOUNTS_DB` | 400 days without use, or the filer deletes it |
| Signed consents (name, date, text) | `QUADTAX_ACCOUNTS_DB`, encrypted | 3 years, also after the account is deleted |

The server deletes what is over every hour. No cron job is needed. `python -m src.cli
consents` prints all signed consents, for a lawyer or an inspector.

**Back up** `QUADTAX_ACCOUNTS_DB` once a day (`sqlite3 accounts.sqlite3 ".backup copy"`), and
nothing else: a backup of the returns would outlive the 24 hours we promise.

**Docker** gives a container only 64 MB of `/dev/shm`. One return needs about 4 MB there, so
that is enough; `--shm-size=256m` leaves room for forms of a server that was killed. Without `/dev/shm` (macOS, Windows) the
engine uses the normal temporary folder and says so in the log.

**Several machines.** The accounts are in SQLite, a file that serves all workers of one
machine. Before you add a second machine, move `src/api/accounts.py` to a shared database
such as PostgreSQL and `QUADTAX_FILINGS_DIR` to shared storage.

---

## 6. TLS / SSL

This application does not manage certificates or terminate TLS itself —
`uvicorn`/`gunicorn` in the configurations above serve plain HTTP. In
production, put it behind:

- A reverse proxy (nginx, Caddy, or your platform's managed ingress) doing
  TLS termination and forwarding to `http://127.0.0.1:8000`, or
- A platform that manages TLS for you at the edge (e.g. the frontend on
  Vercel gets TLS automatically; a container platform / PaaS hosting the
  engine typically offers managed TLS on its ingress).

**The website needs a proxy in front too.** `next start` passes on whatever
`X-Forwarded-For` a visitor sends, so without a proxy that sets it, one visitor can
pretend to be many and dodge the limit per visitor (the limit for everyone together
still holds). The proxy should also drop uploads that are too large or stall. Hosting
platforms such as Vercel set the header themselves. With nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:3000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;  # replaces what the visitor sent
    client_max_body_size 16m;                       # the engine takes files up to 15 MB
    client_body_timeout 15s;                        # a stalled upload ends here
    proxy_read_timeout 150s;                        # reading a paper can take 2 minutes
}
```

With more proxies in a row, each adding an address, set `QUADTAX_TRUSTED_PROXIES`.

---

## 7. Deploy notes (zero-downtime-ish)

This is a small FastAPI service with one SQLite file and no
distributed coordination, so a full blue-green or canary setup is more
infrastructure than this app currently warrants. A proportionate approach:

- **Multiple workers, rolling restart.** With `--workers N > 1` (uvicorn) or
  gunicorn's worker model, you can send `SIGHUP` (gunicorn) or restart the
  service under your process supervisor; gunicorn supports graceful worker
  reload (`kill -HUP <master pid>`) so in-flight requests on other workers
  aren't dropped mid-restart. Plain `uvicorn --workers N` does not support
  graceful reload the way gunicorn's master process does — prefer the
  gunicorn+uvicorn-worker setup (§3, Option B) if rolling restarts without
  dropped connections matter to you.
- **Health check before flipping traffic.** Whatever deploys the new
  version, gate it on `GET /api/v1/healthz` returning 200 before routing
  production traffic to it (this is cheap and network-free by design — see
  the docstring in `main.py` — so it's safe to poll aggressively during a
  deploy).
- **Nothing in memory to preserve across restarts.** Sessions are in the accounts
  database, so filers stay signed in during a deploy. Keep that file and the filings on a
  disk that the deploy does not replace.
- **One machine for now** (see §5), so a deploy has a brief gap while the process
  restarts. The website shows "try again in a minute" during it.
- **CI gate before any deploy.** `.github/workflows/ci.yml` runs on every
  push and pull request: the backend pytest suite, a frontend typecheck +
  `next build`, and an OpenAPI schema-drift check (regenerates
  `openapi.json` / `api-types.ts` and fails if they differ from what's
  committed). Treat a green CI run as a deploy precondition — don't deploy
  a commit that hasn't passed it.

---

## 8. Continuous integration

`.github/workflows/ci.yml` runs three jobs on every push and pull request
(any branch):

1. **Backend (pytest)** — installs `requirements.lock` and runs the full test
   suite (`python3 -m pytest -q`).
2. **Frontend (typecheck + build)** — `npx tsc --noEmit` and `npx next build`
   against `nra-tax-client/`.
3. **OpenAPI schema drift check** — regenerates `openapi.json` from the live
   FastAPI schema (`python -m scripts.gen_openapi`) and `api-types.ts` from
   that schema (`npx openapi-typescript`), then fails the build if either
   generated file differs from what's committed. This is what keeps the
   client's generated TypeScript types honest against the actual API
   contract — see the README's "Contract sync" note; run
   `npm run sync-api` locally before committing an API change instead of
   letting CI catch the drift after the fact.

There is currently no CD step in this workflow — it verifies the commit is
deployable, it does not itself deploy. Deployment is a manual/external step
per the process guidance above.
