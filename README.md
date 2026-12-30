# QuadTax

US tax returns for international students and scholars (F-1, J-1, M-1, Q-1). Upload
your papers, answer a handful of questions, and get filled PDF packets to sign and
mail: Form 1040-NR and its schedules, Form 8843, the Social Security refund claim
(Forms 843 and 8316), Form W-7 and New York Form IT-203.

[![Watch the 41-second film](nra-tax-client/public/film/poster.webp)](nra-tax-client/public/film/quadtax.mp4)

**[Watch the 41-second film](nra-tax-client/public/film/quadtax.mp4)** (no sound)

![Marketing page](docs/screenshots/landing.png)

## The three screens

| Documents | Details | Forms |
|---|---|---|
| ![Documents](docs/screenshots/file-1-documents.png) | ![Details](docs/screenshots/file-2-details.png) | ![Forms](docs/screenshots/file-3-forms.png) |

A typical student answers 6 to 8 short questions. About 22 personal details and every
W-2 and 1042-S amount are read from the papers and shown for checking.

## Parts

| Part | What it is |
|---|---|
| [`nra-tax-client/`](nra-tax-client) | Next.js 16: marketing page with a three.js story, and the filing app |
| [`nra-tax-engine/`](nra-tax-engine) | Python 3.11 and FastAPI: reads documents, computes the return, fills the PDFs |

**The rule everything follows:** a language model only reads documents. The tax is
plain Python that gives the same answer every time and can be checked by hand.

**Security in short:** filers sign in with a passkey. Papers are never saved. Their text goes
to an AI service only after the filer signs a consent, and without tax or passport numbers.
Finished forms are encrypted and deleted after 24 hours.

## Run it

```bash
# Engine on :8000
cd nra-tax-engine
python3.11 -m venv .venv && source .venv/bin/activate
pip install --require-hashes -r requirements.lock
cp .env.example .env
python -m src.cli new-key    # paste it as QUADTAX_STORAGE_KEY; set QUADTAX_API_KEY and an OpenRouter key
set -a; source .env; set +a
uvicorn src.api.main:app --port 8000

# Client on :3000
cd nra-tax-client
npm install
cp .env.example .env.local   # same QUADTAX_API_KEY
npm run dev                  # open http://localhost:3000, not 127.0.0.1: passkeys belong to a name
```

Tests: `pytest` in the engine; `npx tsc --noEmit`, `npm run lint` and `npm run build`
in the client.

## What it does not do yet

- File online. The packets are printed and mailed.
- Schedule 1 (Form 1040), New York IT-2 and IT-201: the blank 2025 PDFs are missing from
  `nra-tax-engine/assets/templates/2025/`. The app says when one is needed.
- Reduced treaty rates on interest and royalties. Dividends, and the pay of teachers and
  researchers, follow the treaty of each country.
- Dual-status years, tax residents, and states other than New York.

Design, security and capacity: [system design review](nra-tax-engine/docs/system-design-review.md).
Running it in production: [operations guide](nra-tax-engine/docs/operations.md).

## Disclaimer

QuadTax is a tool, not a law or accounting firm. Have a CPA review the rule files
before offering it to the public, and have filers check every form before signing.
