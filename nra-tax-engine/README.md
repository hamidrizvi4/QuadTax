# NRA Tax Engine

Reads a nonresident student's or scholar's documents, computes the 2025 federal
and New York returns, and produces filled, ready-to-sign PDF packets.

## How it works

1. `POST /api/v1/account/new` and `/account/sign-in`: a passkey, so a fingerprint, face or PIN on the filer's own device.
2. `POST /api/v1/consent`: the filer signs that an AI service may read the text of the papers.
3. `POST /api/v1/ocr`: read one document (W-2, 1042-S, 1099, passport, I-94, I-20 / DS-2019). The only step that uses a language model, which gets made-up tax, passport and account numbers instead of the real ones.
4. `POST /api/v1/draft`: merge everything, prefill the answers, list what no document can tell us.
5. `POST /api/v1/submit`: compute the return and fill the forms. Plain Python, no model.
6. `GET /api/v1/filings/{id}/packets/{federal|ny|fica_843}`: download a packet.
7. `DELETE /api/v1/filings/{id}`: erase it. Otherwise it is erased after 24 hours. Until then it is encrypted and opens only for its filer.

```
src/
├── intake/          document reading, prefilled draft, answer schema
├── functions/       pure tax math: tables, treaties, day counts, New York
├── agents/          one step per topic: residency, income, treaty, tax, FICA, NY
├── orchestrator/    runs the steps on one ReturnStateObject; stops for review
├── assembly/        maps results to form fields, fills PDFs, builds packets
├── database/        rates and treaty articles as JSON
├── api/             HTTP surface: sign-in, consent, uploads, downloads, alerts
└── vault.py         encrypts what is kept on disk
```

The design, its limits and what is open: [docs/system-design-review.md](docs/system-design-review.md).
Running it in production: [docs/operations.md](docs/operations.md).

## Quick start

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements.lock
cp .env.example .env
python -m src.cli new-key   # paste it as QUADTAX_STORAGE_KEY; set the two API keys too
set -a; source .env; set +a
uvicorn src.api.main:app --port 8000
```

The server refuses to start without `QUADTAX_API_KEY` and `QUADTAX_STORAGE_KEY`.

## Tests

```bash
pytest
```

`tests/test_returns` files eight complete returns and compares them line by line
with hand-computed values, then reads the numbers back from the finished PDFs.
Start there when a rule or a form changes.
