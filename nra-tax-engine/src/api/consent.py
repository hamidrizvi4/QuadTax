"""The filer's signed permission to have an outside AI service read their papers.

US law (26 CFR 301.7216-3) lets a tax preparer hand tax return information to others
only with a consent that names them, says what for, and is signed before it happens.
The wording and form follow IRS Rev. Proc. 2013-14: a screen of its own, nothing filled
in or ticked in advance, and a signature the filer types.

A lawyer must approve this text before real filers sign it. When the text or a recipient
changes, older consents no longer count and every filer is asked again.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from src.api import accounts
from src.api.auth import require_api_key, signed_in_account
from src.llm_config import recipients, send_images

COMPANY_ENV = "QUADTAX_COMPANY_NAME"
VALID_SECONDS = 365 * 86400

router = APIRouter(tags=["consent"], dependencies=[Depends(require_api_key)])


class ConsentText(BaseModel):
    version: str = Field(description="Changes with every word of the text.")
    title: str
    paragraphs: List[str]


class Signature(BaseModel):
    version: str
    name: str = Field(min_length=3, max_length=100, description="Typed by the filer.")

    @field_validator("name")
    @classmethod
    def _a_name(cls, name: str) -> str:
        name = " ".join(name.split())
        if sum(letter.isalpha() for letter in name) < 3:
            raise ValueError("Type your full name.")
        return name


def _company() -> str:
    return os.getenv(COMPANY_ENV, "QuadTax")


def _and(names: List[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def current_text() -> ConsentText:
    company, others = _company(), _and(recipients())
    if send_images():
        sent = "pictures of the papers you upload, with everything printed on them"
        numbers = ""
    else:
        sent = (
            "the text of the papers you upload: your name, address, date of birth, travel "
            "dates, school, employer, income and taxes withheld"
        )
        numbers = (
            " Before we send it, we replace the taxpayer, passport and account numbers that we "
            "find in it with made-up ones."
        )
    title = "Consent to disclosure of your tax return information"
    paragraphs = [
        "Federal law requires this consent form be provided to you. Unless authorized by law, "
        "we cannot disclose your tax return information to third parties for purposes other than "
        "those related to the preparation and filing of your tax return without your consent. If "
        "you consent to the disclosure of your tax return information, Federal law may not "
        "protect your tax return information from further use or distribution.",
        "You are not required to complete this form. Because our ability to disclose your tax "
        "return information to another tax return preparer affects the tax return preparation "
        "service that we provide to you and its cost, we may decline to provide you with tax "
        "return preparation services if you do not sign this form. If you agree to the "
        "disclosure of your tax return information, your consent is valid for the amount of time "
        "that you specify. If you do not specify the duration of your consent, your consent is "
        "valid for one year from the date of signature.",
        f"You agree that {company} sends {others} {sent}.{numbers}",
        "They use it for one thing: an AI model copies the printed names, dates and amounts into "
        "fields, so that we can prepare your tax return. We send it only to services that "
        "state that they do not train on it and do not keep it, except a text that their check "
        "for illegal content flags or that the law makes them keep.",
        "This consent to disclose may result in your tax return information being disclosed to a "
        "tax return preparer located outside the United States.",
        "This consent is valid for one year. You can end it at any time by deleting your account.",
        "If you believe your tax return information has been disclosed or used improperly in a "
        "manner unauthorized by law or without your permission, you may contact the Treasury "
        "Inspector General for Tax Administration (TIGTA) by telephone at 1-800-366-4484, or by "
        "email at complaints@tigta.treas.gov.",
    ]
    version = hashlib.sha256("\n".join([title, *paragraphs]).encode()).hexdigest()[:16]
    return ConsentText(version=version, title=title, paragraphs=paragraphs)


def valid_consent(account: str) -> Dict[str, Any] | None:
    return accounts.consent(account, current_text().version, VALID_SECONDS)


def require_consent(request: Request) -> None:
    """For every endpoint that can reach a language model."""
    if not valid_consent(signed_in_account(request)):
        raise HTTPException(status_code=403, detail={"error": "consent_required"})


@router.get("/api/v1/consent", response_model=ConsentText)
def show_consent() -> ConsentText:
    return current_text()


@router.post("/api/v1/consent", status_code=204)
def sign_consent(signature: Signature, account: str = Depends(signed_in_account)) -> Response:
    text = current_text()
    if signature.version != text.version:
        raise HTTPException(409, "This text has changed. Load the page again and read it.")
    record = {
        "signed_by": signature.name,
        "signed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **text.model_dump(),
    }
    accounts.save_consent(account, text.version, record)
    return Response(status_code=204)


@router.get("/api/v1/consent/copy", response_class=Response)
def consent_copy(account: str = Depends(signed_in_account)) -> Response:
    """The signed consent, for the filer to keep."""
    record = valid_consent(account)
    if not record:
        raise HTTPException(status_code=404, detail="You have not signed a consent.")
    lines = [
        record["title"],
        *record["paragraphs"],
        f"Signed by typing the name: {record['signed_by']}",
        f"Date: {record['signed_at']} (UTC)",
    ]
    return Response(
        "\n\n".join(lines) + "\n",
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="quadtax_consent.txt"'},
    )
