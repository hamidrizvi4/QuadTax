# Operations & Deployment

This document covers running `nra-tax-engine` in production: required
configuration, secret handling, process supervision, logging/audit
persistence, output retention, TLS, and deploy mechanics. It describes only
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
| `OPENAI_API_KEY` | Required for reading documents only | Reads uploaded documents (`src/intake/document_extractor.py`). Computing the return never uses it. Read directly by the `openai` SDK inside `src/llm_config.py`. | Not fail-closed at the API-auth layer — the server starts, and `/draft` and `/submit` work. `GET /api/v1/healthz` reports `llm_api_key_configured: false` so you can see the gap without triggering a live LLM call. If unset, every upload is reported as unreadable. |
| `OPENAI_BASE_URL` | Optional | Routes OpenAI-SDK calls through an alternate OpenAI-API-compatible provider (e.g. OpenRouter) instead of `api.openai.com`. Read in `src/llm_config.py`. | Unset = default OpenAI endpoint. With OpenRouter, every request demands hosts with zero data retention. |
| `OPENAI_PRIMARY_MODEL` / `OPENAI_SECONDARY_MODEL` | Optional | Override the `gpt-4o-2024-08-06` / `gpt-4o-mini` model pair used for structured-output calls (`src/llm_config.py`). Note: when pointing at OpenRouter, ids must be vendor-prefixed (e.g. `openai/gpt-4o`). | Defaults hardcoded in `llm_config.py`. |
| `OPENAI_FALLBACK_MODELS` | Optional, OpenRouter only | Comma-separated models to try, in order, when the primary one is busy or down. Set it before real filers arrive if the primary is a free model: OpenRouter limits those to 20 requests a minute and a daily number, and one filing makes 5 to 7. | Unset = when the primary one is busy, the filer is asked to try again in a minute. |
| `QUADTAX_SEND_IMAGES` | Optional (default `false`) | By default pages are read on this server (`src/intake/local_ocr.py`, instant for digital PDFs, 1 to 3 seconds for a scan or photo) and only text goes to the model. `true` sends page images to a vision model instead and skips the check that every amount is printed on the paper. | N/A |
| `QUADTAX_DUAL_EXTRACT` | Optional | Set to `true` to enable a second-model cross-check of numeric OCR fields; a mismatch routes the filing into the human-review gate instead of silently trusting one extraction. See `src/agents/_llm_safety.py`. | Unset = single-extraction path only. |
| `QUADTAX_CORS_ORIGINS` | Optional (default: `http://localhost:3000,http://127.0.0.1:3000`) | Comma-separated list of allowed CORS origins, read in `src/api/main.py`. **Must be pinned to your real frontend origin(s) in production** — the localhost defaults are dev-only and won't match a deployed frontend. | N/A — CORS just rejects browser requests from unlisted origins; it doesn't fail closed at startup. |
| `QUADTAX_AUDIT_DIR` | Optional | Directory root for persisted JSONL audit trails. See §4 below. | Unset = audit entries stay in-memory on `state.audit_trail` only, nothing written to disk. |
| `QUADTAX_FILINGS_DIR` | Optional (default `outputs`) | Where generated returns are written, one directory per filing. Put it on an encrypted volume; share it between machines if you run more than one. | N/A |
| `QUADTAX_RETENTION_HOURS` | Optional (default `24`) | Returns older than this are deleted hourly and can no longer be downloaded. | N/A |
| `QUADTAX_TRUSTED_PROXIES` | Optional (default `1`) | How many of your own proxies add an address to `X-Forwarded-For`. Rate limits count per visitor, and the engine reads the visitor's address that many places from the end of that header; what stands before it can be made up. See §6. | Too low: all visitors share one limit. Too high: visitors can dodge the limit. |
| `QUADTAX_RATE_LIMIT_STORAGE` | Optional (default `memory://`) | Where rate-limit counters live. In memory, every worker counts separately; use `redis://…` to count together (needs `pip install redis`). | N/A |

**Fail-closed summary:** the only variable this API actively fails closed on
is `QUADTAX_API_KEY`. A missing or placeholder value takes down every
authenticated endpoint (a missing key also stops the server from starting) —
so a bad deploy is immediately visible rather than silently insecure.
`OPENAI_API_KEY` fails at the point of
use, and `GET /api/v1/healthz` surfaces the gap proactively via
`checks.api_key_configured` / `checks.llm_api_key_configured` so you can
catch a missing key before a user hits it.

### Pre-deploy checklist

Before pointing real traffic at a deployment, confirm:

```bash
curl -s https://your-deployment/api/v1/healthz | python3 -m json.tool
```

returns `"status": "ok"` with every check `true`. A `503` with
`"status": "degraded"` means at least one of `api_key_configured`,
`llm_api_key_configured`, or `templates_present` is false — the response
body tells you which.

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
- **The frontend must never hold this key client-side.** Per the README's
  auth note, the Next.js client only talks to same-origin proxy routes
  (`/api/ocr`, `/api/draft`, `/api/submit`, `/api/filings/…`) that hold `QUADTAX_API_KEY`
  server-side (as a non-`NEXT_PUBLIC_` env var). Confirm this convention
  is preserved in any new client route before shipping it.
- **`OPENAI_API_KEY`** can spend money, also with a free primary model: set a limit at the provider.
  `/ocr` is limited to 60 requests a minute per visitor and 600 for everyone together
  (`src/api/rate_limit.py`).
- **The audit trail can contain sensitive filing data.** `QUADTAX_AUDIT_DIR`
  (§4) writes JSONL to disk without identity and bank details, but with income
  amounts and treaty articles. The engine makes its folders and files readable only
  by its own user. Do not copy them into backups that outlive the filing:
  `DELETE /filings/{id}` and the 24-hour limit cannot reach those.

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

## 4. Log rotation / audit trail

The engine's audit mechanism (`src/orchestrator/audit.py::record`) is
distinct from ordinary application logs:

- Every state-mutating pipeline step appends a structured entry (layer,
  function, input/output hashes, a plain-English rationale, and small
  redacted previews) to `state.audit_trail` in memory. This always happens,
  regardless of configuration, and is what powers the "Why this number?"
  narrative and the human-review gate.
- **If and only if `QUADTAX_AUDIT_DIR` is set**, each entry is *additionally*
  persisted as one JSON line appended to
  `<QUADTAX_AUDIT_DIR>/<filing_id or "default">/audit.jsonl`. The directory
  is created on demand (`Path.mkdir(parents=True, exist_ok=True)`), and a
  write failure is logged as a warning rather than raised (it never breaks
  the request).
- `POST /api/v1/submit` gives every filing its own id, so each filing has its own
  audit file, and `DELETE /api/v1/filings/{id}` erases it with the forms.
- **PII redaction:** the whole identity section (names, addresses, birth date, SSN,
  ITIN, passport) and bank details are replaced with `"[REDACTED]"` in the
  human-readable preview before it's written (`audit.py`), though the full values
  are still hashed (SHA-256, truncated) for tamper-detection. Treat
  `audit.jsonl` files as sensitive regardless — amounts are not redacted.
- **This module does not rotate or cap file size itself** — it only appends.
  If you set `QUADTAX_AUDIT_DIR` in production, put it under your platform's
  log rotation (`logrotate` on a VM, your log-shipping sidecar's rotation
  policy in a container platform, etc.) or point it at a volume you monitor
  for growth. There is no built-in cap.
- **Ordinary application logs** go to stdout/stderr by default under
  uvicorn/gunicorn — route those through your platform's standard log
  collection rather than a file this app manages. `src/api/private_logs.py` keeps
  personal data out of them: an error is logged with its kind and the lines of code
  it passed through, but without its message, and filing ids are cut to six
  letters. A filer who sees "Reference: 4e018c156c38" gives you the text to search for.

---

## 5. Output-file retention

Each filing is one directory under `QUADTAX_FILINGS_DIR`. The server deletes
directories older than `QUADTAX_RETENTION_HOURS` (24 by default) every hour, and
refuses to serve them once expired even if the hourly sweep has not run yet.
`DELETE /api/v1/filings/{id}` erases one immediately. No cron job is needed.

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

This is a small, stateless FastAPI service — no database migrations, no
distributed coordination — so a full blue-green or canary setup is more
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
- **No in-memory state to preserve across restarts** beyond a single
  in-flight request's `state.audit_trail` (which is also persisted to disk
  immediately per-entry when `QUADTAX_AUDIT_DIR` is set, so a mid-request
  restart loses at most the not-yet-persisted entries of that one request,
  not history). There's no session store or cache to warm.
- **If deploying behind a load balancer with 2+ instances**, this is
  sufficient for true zero-downtime deploys today: deploy to one instance,
  wait for its `/api/v1/healthz` to go green, then move to the next. A
  single-instance deployment will have a brief gap during process restart —
  acceptable for this app's current traffic profile, but worth knowing
  going in.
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
