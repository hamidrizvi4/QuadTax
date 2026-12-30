# System design review

How the engine is built, how it compares with common practice for software that
handles tax data, and what is still open. Reviewed for tax year 2025.

## How a filing flows

```
browser ──> Next.js server ──> engine (FastAPI)
              holds API key       │
                                  ├─ POST /ocr      one file  → structured data   (OCR here, LLM sorts the text)
                                  ├─ POST /draft    all files → prefilled answers  (no LLM)
                                  ├─ POST /submit   answers   → tax + PDFs         (no LLM)
                                  ├─ GET  /filings/{id}/packets/{packet}
                                  └─ DELETE /filings/{id}
```

The rule that matters most: **a language model reads documents, plain Python does
the tax.** Every number on a form can be traced to a document or an answer and
recomputed by hand. `/submit` cannot call a model at all: the code that computes a
return has no way to make a model client.

A file is opened by a small program of its own, without the engine's keys and with
limits on memory and time ([open_upload.py](../src/intake/open_upload.py)). A PDF built
to crash its reader ends that program, not the server.

## Compared with common practice

| Area | Common practice | Here | Verdict |
|---|---|---|---|
| Calculations | Deterministic, versioned rules, tested against known returns | Rates and tables in versioned JSON per tax year; eight complete filings with hand-computed lines run in CI | Meets |
| Unknown cases | Stop and ask instead of guessing | Unmodelled treaties, dual-status years and missing travel dates stop the filing with a reason | Meets |
| Tenant isolation | One user's data can never reach another | Each filing has its own directory under a random 128-bit id; callers never send a path | Meets (was broken: all filers shared one folder) |
| Authentication | Secrets stay on servers | Engine refuses to start without a key; only the Next.js server holds it. Requests without it are refused before their body is read | Meets |
| User accounts | Sign-in with a second factor | None. Whoever has the filing id can download for 24 hours | **Open** |
| Data minimisation | Keep personal data as short as possible | Uploads are never written to disk; results are erased after 24 hours or on request | Meets |
| Logs | No personal data | Errors are logged by kind and place in the code, without their message; filing ids are cut to 6 letters; the optional decision log hides identity and bank details | Meets |
| Hostile files | Untrusted input is opened in isolation | Separate program: 1.5 GB of memory, 10 s of processor time, no file writes, no keys; PDF, JPEG, PNG and WebP only | Meets. A container without network access would be stricter |
| Input checks | Reject what cannot be true | Dates, amounts, lengths and letters are checked on every answer and on everything the model returns; errors do not repeat the input | Meets |
| Browser | Pages load only their own code | Content-Security-Policy, no framing, no third-party scripts. Inline scripts stay allowed, because Next.js needs them on prebuilt pages | Meets, not the strictest form |
| Encryption in transit | TLS everywhere | Left to the hosting platform | Check at deploy |
| Encryption at rest | Encrypted disks or files | Files are private to the process user, not encrypted by the engine | **Open**: use an encrypted volume |
| Third parties | Only what is needed, no retention | Pages are read on our server; only their text goes to a model provider, with zero retention demanded on OpenRouter | Needs a contract and a privacy notice |
| Overload | Bounded work, back-pressure | Uploads capped at 15 MB; 60 a minute per visitor and 600 for everyone; 30 at once per process, then "try again" with a time; one PDF render at a time per process | Meets |
| Resilience | Timeouts and retries on every remote call | At most 60 s at the model for one paper, retries and pauses included; the website then offers "Try again" | Meets |
| API contract | Generated types, checked in CI | `openapi.json` and TypeScript types are generated; CI fails on drift | Meets |
| Observability | Metrics, traces, alerts | Health check, correlation id on errors, optional audit trail | **Open**: no metrics or alerts |
| Delivery | Locked dependencies, audits, containers | npm and Python packages are locked with checksums; audited by hand; no container image | **Open** |

## Capacity, measured

One 6-form filing on a 4-core machine, whole request:

| Requests at once | Before, 1 worker | Now, 1 worker | 4 workers |
|---|---|---|---|
| 1 | 0.8 s | 0.8 s | 0.8 s |
| 4 | 4.5 s | 2.1 s | 0.8 s |
| 16 | 22 s | 7 s | 4.2 s |
| 32 | 51 s | 16 s | 10 s |

(Median time. "Before" let threads compete for one core. The 4-worker column was
measured before the change.) A worker finishes about 60 filings a minute, so
traffic is limited by reading documents (about 5 s for 7 files read together),
not by the PDFs. Run one worker per core.

## What to do next, in order

1. **Accounts with a second factor.** A tax return should not depend on a secret link.
2. **Written security plan.** The IRS says federal law requires tax professionals
   to have one ([IRS](https://www.irs.gov/newsroom/irs-security-summit-remind-tax-pros-they-need-a-written-information-security-plan-to-protect-client-data)).
3. **Legal check on the model provider.** Sending tax return information to a
   recipient outside the United States needs the filer's consent first
   ([26 CFR 301.7216-2](https://www.law.cornell.edu/cfr/text/26/301.7216-2)).
   Pick a provider that contractually stays in the US, and ask a tax lawyer
   whether consent is needed anyway.
4. **Encrypted storage** for `QUADTAX_FILINGS_DIR`, shared between machines if
   there is more than one (or object storage with an expiry rule).
5. **Metrics and alerts**: failed extractions, 5xx rate, share of filings stopped
   for review. The last one shows which missing rule costs the most filers.
6. **Alerts for vulnerable packages.** Turn on Dependabot alerts in the GitHub settings.
   Known today: CVE-2026-137940 in Pillow 13.0.0, without a fix yet. It is in
   `ImageMath`, which the engine does not use.
7. **CPA review** of the rule files before the first paid filing.

## Known limits of the tax rules

- The 2025 versions of Schedule 1 (Form 1040), NY IT-2 and NY IT-201 are missing from
  `assets/templates/2025/`. A notice tells the filer when one is needed.
- Teacher and researcher articles (38 countries) apply to J-1 visas. Someone who used a
  treaty on an earlier stay is stopped for review: the effect differs by treaty.
- Treaty rates cover dividends. Interest and royalties stay at 30%, and a notice says so.
- The treaty articles and rates come from the tables of IRS Publication 901 as two
  university payroll offices and two rate services reproduce them, because irs.gov could
  not be read directly. A CPA should compare them with the current publication once a year.
- Of a W-2 with two state lines, only one state is read.
- Yonkers nonresident earnings tax (Form Y-203) is not produced.
- Dual-status years are not automated.
- Left blank for the filer: signatures and dates, payment dates on Form 843 line 3,
  convenient hours on Form 8316, and the school's phone number if no one entered it.
