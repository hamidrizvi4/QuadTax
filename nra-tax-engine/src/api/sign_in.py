"""Sign-in with a passkey (WebAuthn): two factors in one touch, and no password to steal.

The device holds the key and asks for a fingerprint, face or PIN before each use. Both
are required here (``REQUIRED`` user verification), so a stolen phone or laptop alone
signs nobody in. A passkey answers only to this website's own address, so a copy of the
site cannot trick anyone out of it.
"""

from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    parse_authentication_credential_json,
    parse_client_data_json,
    parse_registration_credential_json,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from src.api import accounts, consent, filings
from src.api.auth import (
    require_api_key,
    session_cookie,
    session_token,
    signed_in_account,
    site_url,
)
from src.api.rate_limit import NEW_ACCOUNT_LIMIT, SIGN_IN_LIMIT, limiter
from src.api.responses import TaxProcessResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/account", tags=["account"], dependencies=[Depends(require_api_key)])

_REFUSED = "This passkey did not work. Try again, or create a new one."


class Me(BaseModel):
    """What the website needs to know about whoever is signed in."""

    account: str = Field(description="So a page can tell when another filer signs in.")
    consent_signed_at: Optional[str] = Field(
        default=None, description="When the current consent was signed; null: ask for it."
    )
    filings: List[TaxProcessResponse] = Field(
        default_factory=list, description="Returns that can still be downloaded, newest first."
    )


Answer = Dict[str, Any]  # what the browser's WebAuthn call returned


def _site() -> str:
    return urlsplit(site_url()).hostname or "localhost"


def _options(options: Any, purpose: str) -> Response:
    accounts.remember_challenge(options.challenge, purpose)
    return Response(options_to_json(options), media_type="application/json")


def _challenge(client_data: bytes, purpose: str) -> bytes:
    """The challenge that was signed, if it is one we just gave out. It counts once."""
    challenge = parse_client_data_json(client_data).challenge
    if not accounts.take_challenge(challenge, purpose):
        raise HTTPException(401, "This took too long. Try again.")
    return challenge


def _start(account: str) -> Response:
    response = Response(status_code=204)
    response.set_cookie(
        session_cookie(),
        accounts.start_session(account),
        max_age=accounts.SESSION_SECONDS,
        path="/",
        httponly=True,
        samesite="strict",
        secure=site_url().startswith("https:"),
    )
    return response


@router.post("/new/options")
@limiter.limit(NEW_ACCOUNT_LIMIT)
def new_account_options(request: Request) -> Response:
    """Step 1 of a new account: what the browser needs to make a passkey."""
    # Shown in the filer's password manager, so it says which passkey is which.
    label = f"Tax return, {date.today():%d %B %Y}"
    options = generate_registration_options(
        rp_id=_site(),
        rp_name=os.getenv(consent.COMPANY_ENV, "QuadTax"),
        user_name=label,
        user_display_name=label,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,  # so sign-in needs no user name
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    return _options(options, "new")


@router.post("/new", status_code=204)
@limiter.limit(NEW_ACCOUNT_LIMIT)
def new_account(request: Request, answer: Answer) -> Response:
    """Step 2: keep the public half of the passkey, and sign in."""
    try:
        credential = parse_registration_credential_json(answer)
        checked = verify_registration_response(
            credential=credential,
            expected_challenge=_challenge(credential.response.client_data_json, "new"),
            expected_rp_id=_site(),
            expected_origin=site_url(),
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        logger.warning("A new passkey was refused: %s", type(exc).__name__)
        raise HTTPException(401, _REFUSED) from None
    if accounts.passkey(checked.credential_id):
        raise HTTPException(401, _REFUSED)
    account = accounts.create(
        checked.credential_id, checked.credential_public_key, checked.sign_count
    )
    return _start(account)


@router.post("/sign-in/options")
@limiter.limit(SIGN_IN_LIMIT)
def sign_in_options(request: Request) -> Response:
    options = generate_authentication_options(
        rp_id=_site(), user_verification=UserVerificationRequirement.REQUIRED
    )
    return _options(options, "sign-in")


@router.post("/sign-in", status_code=204)
@limiter.limit(SIGN_IN_LIMIT)
def sign_in(request: Request, answer: Answer) -> Response:
    try:
        credential = parse_authentication_credential_json(answer)
        challenge = _challenge(credential.response.client_data_json, "sign-in")
        known = accounts.passkey(credential.raw_id)
        if not known:
            # Deleted accounts and those not used for a year look the same as made-up ones.
            raise HTTPException(401, "We do not know this passkey. Create a new one.")
        checked = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=_site(),
            expected_origin=site_url(),
            credential_public_key=known.public_key,
            credential_current_sign_count=known.uses,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        logger.warning("A sign-in was refused: %s", type(exc).__name__)
        raise HTTPException(401, _REFUSED) from None
    accounts.passkey_used(credential.raw_id, checked.new_sign_count)
    return _start(known.account)


@router.get("", response_model=Me)
def me(account: str = Depends(signed_in_account)) -> Me:
    signed = consent.valid_consent(account)
    return Me(
        account=account,
        consent_signed_at=signed["signed_at"] if signed else None,
        filings=filings.summaries(account),
    )


def _signed_out() -> Response:
    response = Response(status_code=204)
    response.delete_cookie(
        session_cookie(), path="/", httponly=True, samesite="strict",
        secure=site_url().startswith("https:"),
    )
    return response


@router.post("/sign-out", status_code=204)
def sign_out(request: Request) -> Response:
    accounts.end_session(session_token(request.headers))
    return _signed_out()


@router.delete("", status_code=204)
def delete_account(account: str = Depends(signed_in_account)) -> Response:
    """GDPR Art. 17: the account, its passkey, sessions and returns. Signed consents stay."""
    accounts.delete(account)
    return _signed_out()
