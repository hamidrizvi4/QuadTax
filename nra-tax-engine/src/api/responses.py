"""What the engine answers when a return is ready. Kept with it, so it can be shown again."""

from __future__ import annotations

from typing import Dict, List, Literal

from pydantic import BaseModel, Field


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
