"""FastAPI surface.

The filer's journey is four calls:

    POST   /api/v1/ocr                               read one document
    POST   /api/v1/draft                             prefill + what is missing
    POST   /api/v1/submit                            compute and generate the forms
    GET    /api/v1/filings/{id}/packets/{packet}     download
    DELETE /api/v1/filings/{id}                      erase (GDPR Art. 17)

Every request needs the ``QUADTAX_API_KEY`` bearer token, which only our own
Next.js server holds. The server refuses to start without it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Literal

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.api import filings, private_logs
from src.api.auth import _API_KEY_ENV, _PLACEHOLDER_API_KEY, require_api_key
from src.api.guard import RequestGuard
from src.api.ocr_endpoint import router as documents_router
from src.api.rate_limit import SUBMIT_RATE_LIMIT, limiter
from src.assembly.mailing_packager import MailingPackager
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


class Packet(BaseModel):
    """One envelope: a PDF to download, print, sign and mail."""

    id: Literal["federal", "ny", "fica_843"]
    title: str
    forms: List[str]
    amount: float = Field(description="Positive = to pay; negative = refund.")
    mailing_address: Dict[str, str]
    checklist: List[str]


class TaxProcessResponse(BaseModel):
    filing_id: str = Field(description="Random id; the key to download or erase this filing.")
    tax_year: int
    federal_refund_or_owed: float = Field(
        description="Positive = owes IRS; negative = federal refund due."
    )
    ny_refund_or_owed: float = Field(
        default=0.0,
        description="Positive = owes New York; negative = refund.",
    )
    fica_refund_amount: float = Field(
        default=0.0, description="Social Security + Medicare tax claimed back on Form 843."
    )
    packets: List[Packet]
    notices: List[str] = Field(
        default_factory=list, description="Things to know or do by hand; none block filing."
    )
    requires_human_review: List[str] = Field(
        default_factory=list,
        description="Reasons that were overridden with force_assembly.",
    )
    narrative_sections: Dict[str, str] = Field(
        default_factory=dict, description="Plain-English explanation, keyed by section title."
    )
    expires_in_hours: float = Field(description="The files are deleted after this time.")


async def _purge_hourly() -> None:
    while True:
        try:
            await asyncio.to_thread(filings.purge_expired)
        except OSError:
            logger.exception("Purging expired filings failed; will retry in an hour")
        await asyncio.sleep(3600)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Refuse to start the server when QUADTAX_API_KEY is missing.

    Checked at startup rather than at import so that tooling which only needs
    the schema (``scripts/gen_openapi.py``, CI) can still import ``app``.
    """
    if not os.getenv(_API_KEY_ENV):
        raise RuntimeError(f"Missing {_API_KEY_ENV} environment variable; refusing to start.")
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
    }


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
def submit(request: Request, payload: SubmitRequest) -> TaxProcessResponse:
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
    filing_id, filing_dir = filings.create()
    state.filing_id = filing_id
    try:
        with _render_slot:
            _, state = TaxEngine(force_assembly=payload.force_assembly).run_full_pipeline(
                i94_ocr_text="",
                w2_ocr_texts=[],
                form_1042s_ocr_texts=[],
                mcq_answers=router.to_mcq_answers(payload.intake),
                initial_state=state,
                documents=payload.documents,
                output_dir=str(filing_dir / "forms"),
            )
            package = MailingPackager(tax_year=state.tax_year).assemble(
                state, forms_dir=filing_dir / "forms", output_dir=filing_dir
            )
        narrative = NarrativeGenerator().generate_sections(state)
    except HumanReviewRequiredError as exc:
        # Expected and actionable: outside what this engine can safely automate.
        filings.delete(filing_id)
        raise HTTPException(
            status_code=422,
            detail={"error": "human_review_required", "reasons": exc.reasons},
        ) from exc
    except UnsupportedTaxYearError as exc:
        filings.delete(filing_id)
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
        filings.delete(filing_id)
        _handle_pipeline_error(exc, uuid.uuid4().hex[:12])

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
        narrative_sections=narrative,
        expires_in_hours=filings.retention_seconds() / 3600,
    )


@app.get(
    "/api/v1/filings/{filing_id}/packets/{packet}",
    tags=["tax"],
    dependencies=[Depends(require_api_key)],
    response_class=FileResponse,
)
def download_packet(filing_id: str, packet: str) -> FileResponse:
    """Download one packet. The id is random, so it cannot be guessed or enumerated."""
    path = filings.packet_path(filing_id, packet)
    if path is None:
        raise HTTPException(status_code=404, detail="This packet does not exist or has expired.")
    return FileResponse(path, media_type="application/pdf", filename=f"quadtax_{path.name}")


@app.delete(
    "/api/v1/filings/{filing_id}",
    status_code=204,
    tags=["privacy"],
    dependencies=[Depends(require_api_key)],
)
def erase_filing(filing_id: str) -> Response:
    """GDPR Art. 17: erase the forms, packets and audit trail of one filing.

    Idempotent: erasing a filing that is already gone also returns 204.
    """
    filings.delete(filing_id)
    return Response(status_code=204)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
