"""FastAPI surface.

The filer's journey:

    POST   /api/v1/account/new, /account/sign-in     sign in with a passkey (sign_in.py)
    POST   /api/v1/consent                           allow the AI service (consent.py)
    POST   /api/v1/ocr                               read one document
    POST   /api/v1/draft                             prefill + what is missing
    POST   /api/v1/submit                            compute and generate the forms
    GET    /api/v1/filings/{id}/packets/{packet}     download
    DELETE /api/v1/filings/{id}                      erase (GDPR Art. 17)

Every request needs the ``QUADTAX_API_KEY`` bearer token, which only our own
Next.js server holds, and from the consent on the filer's session cookie. The server
refuses to start without that key and the one that encrypts what it stores.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sqlite3
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src import vault
from src.api import accounts, alerts, filings, private_logs
from src.api.auth import (
    _API_KEY_ENV,
    _PLACEHOLDER_API_KEY,
    require_api_key,
    signed_in_account,
)
from src.api.consent import router as consent_router
from src.api.guard import RequestGuard
from src.api.ocr_endpoint import router as documents_router
from src.api.rate_limit import SUBMIT_RATE_LIMIT, limiter
from src.api.responses import Packet, TaxProcessResponse
from src.api.sign_in import router as account_router
from src.assembly.mailing_packager import MailingPackage, MailingPackager
from src.intake.document_extractor import OcrResult, Papers
from src.intake.intake_schema import IntakePayload
from src.intake.mcq_router import MCQRouter
from src.intake.prefill import missing_fields
from src.narrative.generator import NarrativeGenerator
from src.orchestrator.engine import (
    HumanReviewRequiredError,
    TaxEngine,
    UnsupportedTaxYearError,
)
from src.orchestrator.state import ReturnStateObject

logger = logging.getLogger(__name__)
private_logs.install()


def _handle_pipeline_error(exc: Exception, correlation: str) -> None:
    """Log a pipeline failure server-side and raise a generic 500.

    The raw exception text (which can contain file paths, stack frames, or
    PII from the intake payload) must never reach the client or the log. The log
    gets the traceback without it (:mod:`private_logs`), the client only an opaque
    correlation id.
    """
    logger.error("Pipeline failure [%s]", correlation, exc_info=exc)
    raise HTTPException(
        status_code=500,
        detail=f"Internal processing error. Reference: {correlation}",
    ) from exc


async def _purge_hourly() -> None:
    while True:
        try:
            await asyncio.to_thread(filings.purge_expired)
            await asyncio.to_thread(accounts.purge)
        except (OSError, sqlite3.Error, vault.VaultError):
            logger.exception("Purging expired data failed; will retry in an hour")
        await asyncio.sleep(3600)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Refuse to start the server without the keys that protect the filers' data.

    Checked at startup rather than at import so that tooling which only needs
    the schema (``scripts/gen_openapi.py``, CI) can still import ``app``.
    """
    if not os.getenv(_API_KEY_ENV):
        raise RuntimeError(f"Missing {_API_KEY_ENV} environment variable; refusing to start.")
    vault.check()
    alerts.install()
    purge = asyncio.create_task(_purge_hourly())
    yield
    purge.cancel()


app = FastAPI(
    lifespan=_lifespan,
    title="QuadTax NRA Tax Engine API",
    version="0.5.0",
    description=(
        "Reads tax and immigration documents, computes a nonresident return and "
        "generates the filled IRS and New York forms."
    ),
    # The schema is in nra-tax-client/openapi.json; the server does not show it.
    openapi_url=None,
)

# Added first, so it runs last: the headers below also go on what it refuses.
app.add_middleware(RequestGuard)

# CORS: origins are environment-driven so production can pin specific frontends
# instead of the localhost dev defaults. Methods/headers are restricted to what
# the API actually uses — `*` with allow_credentials=True is too broad for a
# system handling SSN/ITIN PII.
_CORS_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "QUADTAX_CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Say what is wrong and where, but do not send the filer's data back."""
    problems = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": problems}, status_code=422)


@app.middleware("http")
async def security_headers(request, call_next):
    """Add baseline security headers to every response."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault(
        "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
    )
    return response

app.include_router(account_router)
app.include_router(consent_router)
app.include_router(documents_router)


class SubmitRequest(BaseModel):
    """Inputs to ``POST /api/v1/submit``: the reviewed draft."""

    intake: IntakePayload
    documents: Papers = Field(default_factory=OcrResult)
    force_assembly: bool = Field(
        default=False,
        description="True once the filer has read and accepted every human-review reason.",
    )


# Rendering PDFs is pure CPU work. Threads in one process share one core, and
# letting them compete makes every filing slower, so each worker process renders
# one filing at a time. Run one worker per core (docs/operations.md).
_render_slot = threading.Lock()


def _templates_dir() -> Path:
    """Vendored IRS PDF templates directory for the current tax year.

    Matches :class:`~src.assembly.form_populator.FormPopulator`'s default
    ``templates_dir="assets/templates"`` joined with the tax year. Kept as a
    small function (rather than inlined) so tests can monkeypatch it to
    simulate a missing/empty vendoring directory without touching the real
    filesystem.
    """
    return Path("assets/templates") / "2025"


def _health_checks() -> dict:
    """Fast, no-network checks of the conditions the API needs to actually work.

    No live network calls to the LLM provider — this environment blocks
    outbound network to LLM providers anyway, and a health check must stay
    cheap enough to poll frequently.
    """
    api_key = os.getenv(_API_KEY_ENV)
    api_key_configured = bool(api_key) and api_key != _PLACEHOLDER_API_KEY

    # The OpenAI library reads this variable itself (src/llm_config.py).
    llm_key_configured = bool(os.getenv("OPENAI_API_KEY"))

    templates_dir = _templates_dir()
    templates_present = templates_dir.is_dir() and any(templates_dir.iterdir())

    return {
        "api_key_configured": api_key_configured,
        "llm_api_key_configured": llm_key_configured,
        "templates_present": templates_present,
        "storage_ready": _storage_ready(),
    }


def _storage_ready() -> bool:
    """Finished returns can be written, with room for a hundred more."""
    folder = filings.root()
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        return os.access(folder, os.W_OK) and shutil.disk_usage(folder).free > 300_000_000
    except OSError:
        return False


@app.get("/api/v1/healthz", tags=["meta"])
def healthz() -> JSONResponse:
    """Liveness/readiness probe. Deliberately NOT rate-limited.

    Returns 200 with ``{"status": "ok", "checks": {...}}`` only when every
    check passes; otherwise 503 with ``{"status": "degraded", "checks": {...}}``
    so callers/orchestrators can see exactly which precondition failed.
    """
    checks = _health_checks()
    healthy = all(checks.values())
    body = {"status": "ok" if healthy else "degraded", "checks": checks}
    return JSONResponse(content=body, status_code=200 if healthy else 503)


@app.post(
    "/api/v1/submit",
    response_model=TaxProcessResponse,
    tags=["tax"],
    dependencies=[Depends(require_api_key)],
)
@limiter.limit(SUBMIT_RATE_LIMIT)
def submit(
    request: Request, payload: SubmitRequest, account: str = Depends(signed_in_account)
) -> TaxProcessResponse:
    """Compute the return and generate the forms. No LLM is involved."""
    missing = missing_fields(payload.documents, payload.intake)
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "missing_information",
                "fields": [{"path": f.path, "label": f.label} for f in missing],
            },
        )

    router = MCQRouter()
    state = router.populate_state(payload.intake)
    state.filing_id = filing_id = filings.new_id()
    try:
        with filings.workspace() as folder:
            made_in = Path(folder)
            with _render_slot:
                _, state = TaxEngine(force_assembly=payload.force_assembly).run_full_pipeline(
                    i94_ocr_text="",
                    w2_ocr_texts=[],
                    form_1042s_ocr_texts=[],
                    mcq_answers=router.to_mcq_answers(payload.intake),
                    initial_state=state,
                    documents=payload.documents,
                    output_dir=str(made_in / "forms"),
                )
                package = MailingPackager(tax_year=state.tax_year).assemble(
                    state, forms_dir=made_in / "forms", output_dir=made_in
                )
            answer = _answer(filing_id, state, package)
            filings.save(account, filing_id, made_in, answer.model_dump())
        return answer
    except HumanReviewRequiredError as exc:
        # Expected and actionable: outside what this engine can safely automate.
        filings.delete_log(filing_id)
        raise HTTPException(
            status_code=422,
            detail={"error": "human_review_required", "reasons": exc.reasons},
        ) from exc
    except UnsupportedTaxYearError as exc:
        filings.delete_log(filing_id)
        raise HTTPException(
            status_code=400,
            detail={
                "error": "unsupported_tax_year",
                "requested_tax_year": exc.tax_year,
                "supported_tax_years": exc.available_years,
                "message": str(exc),
            },
        ) from exc
    except Exception as exc:  # noqa: BLE001
        filings.delete(account, filing_id)
        filings.delete_log(filing_id)
        _handle_pipeline_error(exc, uuid.uuid4().hex[:12])


def _answer(filing_id: str, state: ReturnStateObject, package: MailingPackage) -> TaxProcessResponse:
    manifests = [m for m in (package.federal, package.ny, package.fica_843) if m]
    return TaxProcessResponse(
        filing_id=filing_id,
        tax_year=state.tax_year,
        federal_refund_or_owed=state.tax.refund_or_owed,
        ny_refund_or_owed=state.ny.ny_refund_or_owed,
        fica_refund_amount=(
            state.fica.incorrect_ss_withheld + state.fica.incorrect_medicare_withheld
        ),
        packets=[
            Packet(
                id=m.name,
                title=m.title,
                forms=m.forms_in_order,
                amount=m.amount,
                mailing_address=m.mailing_address,
                checklist=[item.replace("**", "") for item in m.checklist],
            )
            for m in manifests
        ],
        notices=state.notices,
        requires_human_review=state.requires_human_review,
        narrative_sections=NarrativeGenerator().generate_sections(state),
        expires_in_hours=filings.retention_seconds() / 3600,
    )


@app.get(
    "/api/v1/filings/{filing_id}/packets/{packet}",
    tags=["tax"],
    dependencies=[Depends(require_api_key)],
    response_class=Response,
)
def download_packet(
    filing_id: str, packet: str, account: str = Depends(signed_in_account)
) -> Response:
    """Download one packet of the signed-in filer."""
    pdf = filings.packet(account, filing_id, packet)
    if pdf is None:
        raise HTTPException(status_code=404, detail="This packet does not exist or has expired.")
    name = f"quadtax_{filings.PACKET_FILES[packet]}"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.delete(
    "/api/v1/filings/{filing_id}",
    status_code=204,
    tags=["privacy"],
    dependencies=[Depends(require_api_key)],
)
def erase_filing(filing_id: str, account: str = Depends(signed_in_account)) -> Response:
    """GDPR Art. 17: erase the forms, packets and audit trail of one filing.

    Idempotent: erasing a filing that is already gone also returns 204.
    """
    filings.delete(account, filing_id)
    return Response(status_code=204)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
