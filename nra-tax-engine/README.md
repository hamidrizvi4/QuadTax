# NRA Tax Engine

Reads a nonresident student's or scholar's documents, computes the 2025 federal
and New York returns, and produces filled, ready-to-sign PDF packets.

## How it works

1. `POST /api/v1/ocr`: read one document (W-2, 1042-S, 1099, passport, I-94, I-20 / DS-2019). The only step that uses a language model.
2. `POST /api/v1/draft`: merge everything, prefill the answers, list what no document can tell us.
3. `POST /api/v1/submit`: compute the return and fill the forms. Plain Python, no model.
4. `GET /api/v1/filings/{id}/packets/{federal|ny|fica_843}`: download a packet.
5. `DELETE /api/v1/filings/{id}`: erase it. Otherwise it is erased after 24 hours.

```
src/
├── intake/          document reading, prefilled draft, answer schema
├── functions/       pure tax math: tables, treaties, day counts, New York
├── agents/          one step per topic: residency, income, treaty, tax, FICA, NY
├── orchestrator/    runs the steps on one ReturnStateObject; stops for review
├── assembly/        maps results to form fields, fills PDFs, builds packets
├── database/        rates and treaty articles as JSON
└── api/             HTTP surface
```

The design, its limits and what is open: [docs/system-design-review.md](docs/system-design-review.md).
Running it in production: [docs/operations.md](docs/operations.md).

## Quick start

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements.lock
cp .env.example .env        # set QUADTAX_API_KEY and OPENAI_API_KEY
set -a; source .env; set +a
uvicorn src.api.main:app --port 8000
```

The server refuses to start without `QUADTAX_API_KEY`.

## Tests

```bash
pytest
```

`tests/test_returns` files eight complete returns and compares them line by line
with hand-computed values, then reads the numbers back from the finished PDFs.
Start there when a rule or a form changes.
