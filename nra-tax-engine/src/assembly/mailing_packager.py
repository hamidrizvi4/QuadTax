"""Mailing packager — assembles printable, mail-ready packets.

Produces three deliverables for the typical NRA student:

1. ``packet_federal.pdf`` — 1040-NR and all federal attachments, ordered by
   the Attachment Sequence No. printed on each. Includes a Markdown cover sheet
   listing every enclosed form and the correct mailing address based on
   whether the filer has a balance due, a W-7 application, or just a
   refund.
2. ``packet_NY.pdf`` — IT-203 + IT-203-B + IT-203-D when applicable.
   Separate Albany NY DTF address.
3. ``packet_843.pdf`` — Form 843 FICA refund claim. Mails separately to
   a different IRS service center per the Form 843 instructions.

PDF merger uses pypdf. When the underlying form template is missing,
the packager merges the per-form JSON field-maps into the packet
manifest instead so the deliverable is still useful for human review
before the IRS publishes year-final PDFs.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional

from pypdf import PdfReader, PdfWriter

from src.assembly.flatten import flatten_page
from src.assembly.form_list import forms_to_file
from src.assembly.forms.form_843 import claims

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject

logger = logging.getLogger(__name__)


# The IRS wants attachments in the order of the "Attachment Sequence No." in the
# upper right corner of each form (in the comments). Forms the filer does not need
# are skipped.
FEDERAL_ASSEMBLY_ORDER: List[str] = [
    "W-7",  # "Attach Form W-7 to the front of your tax return" (Form W-7 instructions)
    "1040-NR",
    "Schedule-1",  # 01
    "Schedule-2",  # 02
    "Schedule-3",  # 03
    "2210",  # 06
    "Schedule-A",  # 7A
    "Schedule-NEC",  # 7B
    "Schedule-OI",  # 7C
    "6251",  # 32
    "8843",  # 102
    "8833",  # 150
]

# NY packet assembly order. Note: NY does NOT mix with federal forms.
NY_ASSEMBLY_ORDER: List[str] = [
    "IT-201",
    "IT-203",
    "IT-203-B",
    "IT-203-D",
]


@dataclass
class PacketManifest:
    """Description of a single mailing packet."""

    name: str                                   # 'federal' / 'ny' / 'fica_843'
    forms_in_order: List[str] = field(default_factory=list)
    pdf_output: Optional[str] = None            # Path if PDFs were available
    json_output: Optional[str] = None           # Field-map JSON fallback
    cover_sheet: Optional[str] = None           # Markdown cover sheet
    mailing_address: Dict[str, str] = field(default_factory=dict)
    has_payment: bool = False
    has_w7: bool = False
    title: str = ""
    amount: float = 0.0                         # positive = pay, negative = refund
    checklist: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "forms_in_order": self.forms_in_order,
            "pdf_output": self.pdf_output,
            "json_output": self.json_output,
            "cover_sheet": self.cover_sheet,
            "mailing_address": self.mailing_address,
            "has_payment": self.has_payment,
            "has_w7": self.has_w7,
            "title": self.title,
            "amount": self.amount,
            "checklist": self.checklist,
        }


@dataclass
class MailingPackage:
    """Container for all packets produced for one return."""

    federal: PacketManifest
    ny: Optional[PacketManifest] = None
    fica_843: Optional[PacketManifest] = None

    def to_dict(self) -> dict:
        return {
            "federal": self.federal.to_dict(),
            "ny": self.ny.to_dict() if self.ny else None,
            "fica_843": self.fica_843.to_dict() if self.fica_843 else None,
        }


class MailingPackager:
    """Assembles printable packets with cover sheets and correct addresses."""

    def __init__(
        self,
        tax_year: int = 2025,
        addresses_path: Optional[Path] = None,
    ) -> None:
        self.tax_year = tax_year
        if addresses_path is None:
            addresses_path = (
                Path(__file__).parent.parent
                / "database"
                / "tax_year"
                / str(tax_year)
                / "mailing_addresses.json"
            )
        with open(addresses_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        # Strip _meta keys but preserve nested dicts of addresses.
        self.addresses = _strip_meta(raw)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def assemble(
        self,
        state: "ReturnStateObject",
        forms_dir: Path,
        output_dir: Path,
    ) -> MailingPackage:
        """Build all three packets from per-form outputs in ``forms_dir``.

        Args:
            state: Finalized ReturnStateObject.
            forms_dir: Directory containing the per-form PDF / JSON outputs
                produced by :class:`FormPopulator`.
            output_dir: Directory to write the merged packet files into.

        Returns:
            :class:`MailingPackage` with manifests for each packet.
        """
        output_dir = Path(output_dir).absolute()
        output_dir.mkdir(parents=True, exist_ok=True)
        forms_dir = Path(forms_dir).absolute()

        federal = self._build_federal_packet(state, forms_dir, output_dir)
        ny = self._build_ny_packet(state, forms_dir, output_dir)
        fica_843 = self._build_fica_packet(state, forms_dir, output_dir)
        return MailingPackage(federal=federal, ny=ny, fica_843=fica_843)

    # ------------------------------------------------------------------
    # Per-packet builders
    # ------------------------------------------------------------------

    def _build_federal_packet(
        self,
        state: "ReturnStateObject",
        forms_dir: Path,
        output_dir: Path,
    ) -> PacketManifest:
        # Form 843 mails separately — see the FICA packet.
        present = set(forms_to_file(state))
        only_8843 = present == {"8843"}
        ordered = [f for f in FEDERAL_ASSEMBLY_ORDER if f in present]

        # Decide the mailing destination.
        has_balance_due = float(state.tax.refund_or_owed) > 0
        has_w7 = "W-7" in present
        if only_8843:
            address_key = "form_8843_only_no_1040nr"
        elif has_w7:
            address_key = "form_w7_itin_application"
        elif has_balance_due:
            address_key = "1040nr_with_payment"
        else:
            address_key = "1040nr_no_payment"
        address = self.addresses["federal"][address_key]

        packet = PacketManifest(
            name="federal",
            forms_in_order=ordered,
            mailing_address=address,
            has_payment=has_balance_due,
            has_w7=has_w7,
            title="Form 8843" if only_8843 else "Federal Tax Return (Form 1040-NR)",
            amount=float(state.tax.refund_or_owed),
            checklist=_federal_checklist(state, only_8843, has_balance_due, has_w7),
        )

        # Try the PDF merge path; fall back to JSON manifest.
        pdf_path = self._merge_pdfs(forms_dir, ordered, output_dir / "packet_federal.pdf")
        if pdf_path is not None:
            packet.pdf_output = str(pdf_path)
        else:
            manifest_path = self._merge_jsons(
                forms_dir, ordered, output_dir / "packet_federal.json"
            )
            packet.json_output = str(manifest_path)

        # Cover sheet.
        cover_path = output_dir / "packet_federal_cover.md"
        cover_path.write_text(self._cover_sheet_markdown(state, packet), encoding="utf-8")
        packet.cover_sheet = str(cover_path)

        return packet

    def _build_ny_packet(
        self,
        state: "ReturnStateObject",
        forms_dir: Path,
        output_dir: Path,
    ) -> Optional[PacketManifest]:
        to_file = forms_to_file(state)
        ny_forms_present = [f for f in NY_ASSEMBLY_ORDER if f in to_file]
        if not ny_forms_present:
            return None

        has_balance_due = float(state.ny.ny_refund_or_owed) > 0
        is_resident = state.ny.residency_status == "resident"
        if is_resident:
            address_key = (
                "it201_full_year_resident_balance_due"
                if has_balance_due
                else "it201_full_year_resident_refund"
            )
        else:
            address_key = "it203_balance_due" if has_balance_due else "it203_refund"
        address = self.addresses["ny"][address_key]

        packet = PacketManifest(
            name="ny",
            forms_in_order=ny_forms_present,
            mailing_address=address,
            has_payment=has_balance_due,
            title="New York State Return (Form IT-203)",
            amount=float(state.ny.ny_refund_or_owed),
            checklist=[
                "Sign and date page 4 of Form IT-203.",
                "Complete and attach Form IT-2 (summary of your W-2s). New York does not "
                "accept the W-2 itself in its place; QuadTax does not have this form yet.",
                "Attach a copy of your complete federal Form 1040-NR.",
                *(
                    ["Enclose a check payable to **New York State Income Tax**, with the last "
                     f"four digits of your SSN and \"{state.tax_year} Income Tax\" written on it, "
                     "together with Form IT-201-V."]
                    if has_balance_due
                    else []
                ),
            ],
        )

        pdf_path = self._merge_pdfs(forms_dir, ny_forms_present, output_dir / "packet_NY.pdf")
        if pdf_path is not None:
            packet.pdf_output = str(pdf_path)
        else:
            manifest_path = self._merge_jsons(
                forms_dir, ny_forms_present, output_dir / "packet_NY.json"
            )
            packet.json_output = str(manifest_path)

        cover_path = output_dir / "packet_NY_cover.md"
        cover_path.write_text(
            self._cover_sheet_markdown(state, packet), encoding="utf-8"
        )
        packet.cover_sheet = str(cover_path)
        return packet

    def _build_fica_packet(
        self,
        state: "ReturnStateObject",
        forms_dir: Path,
        output_dir: Path,
    ) -> Optional[PacketManifest]:
        if not state.fica.requires_form_843:
            return None

        address = self.addresses["federal"]["form_843_fica_refund"]
        fica_forms = ["843", "8316"] if "8316" in state.forms_required else ["843"]
        employers = [e.name or "your employer" for e in claims(state)]
        several = len(employers) > 1
        unknown = [e.name or "your employer" for e in claims(state) if not e.address.strip()]
        packet = PacketManifest(
            name="fica_843",
            forms_in_order=fica_forms,
            mailing_address=address,
            has_payment=False,
            title="FICA Refund Claim (Form 843)",
            amount=-(
                float(state.fica.incorrect_ss_withheld)
                + float(state.fica.incorrect_medicare_withheld)
            ),
            checklist=[
                *(
                    [f"This packet holds {len(employers)} claims, one for each employer that "
                     f"withheld the tax: {'; '.join(employers)}. Each is a Form 843 followed by "
                     "its own Form 8316. Leave out any employer that pays you back."]
                    if several
                    else []
                ),
                "Ask your employer for the refund first. File this claim only if they refuse "
                "or do not answer.",
                "Sign and date every Form 843." if several else "Sign and date Form 843.",
                "**Form 8316 is included in this packet, pre-filled** — sign and date it. It "
                "is your own certification that your employer has not refunded the tax, not "
                "a statement from them.",
                *(
                    [f"Write the address of {' and '.join(unknown)} in item 9 of Form 8316. "
                     "It is in box c of your W-2; we could not read it."]
                    if unknown and "8316" in fica_forms
                    else []
                ),
                "Attach a copy of each W-2 showing the FICA withholding.",
                "Attach copies of your visa, I-94 and I-20 or DS-2019 (and your EAD if you "
                "worked on OPT).",
                "Mail this claim SEPARATELY from your 1040-NR — do NOT bundle.",
            ],
        )
        pdf_path = self._merge_pdfs(
            forms_dir, fica_forms, output_dir / "packet_843.pdf", by_copy=True
        )
        if pdf_path is not None:
            packet.pdf_output = str(pdf_path)
        else:
            manifest_path = self._merge_jsons(
                forms_dir, fica_forms, output_dir / "packet_843.json"
            )
            packet.json_output = str(manifest_path)

        cover_path = output_dir / "packet_843_cover.md"
        cover_path.write_text(
            self._cover_sheet_markdown(state, packet), encoding="utf-8"
        )
        packet.cover_sheet = str(cover_path)
        return packet

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _form_outputs(self, forms_dir: Path, form_name: str) -> List[Path]:
        """Find PDF first, JSON fallback second, for a given form name."""
        pdfs = list(forms_dir.glob(f"*_{form_name}.pdf"))
        if pdfs:
            return pdfs
        return list(forms_dir.glob(f"*_{form_name}.fieldmap.json"))

    def _merge_pdfs(
        self,
        forms_dir: Path,
        ordered_forms: List[str],
        output_path: Path,
        by_copy: bool = False,
    ) -> Optional[Path]:
        """Merge the form PDFs into one packet; None unless every form has a PDF.

        ``by_copy`` puts the first copy of every form before the second copies, so
        that each employer's Form 843 is followed by its own Form 8316.
        """
        writer = PdfWriter()
        files = [sorted(forms_dir.glob(f"*_{form}.pdf")) for form in ordered_forms]
        if not all(files):
            return None
        for copies in zip(*files) if by_copy else files:
            for pdf in copies:
                for page in PdfReader(str(pdf)).pages:
                    flatten_page(writer, writer.add_page(page))
        if not writer.pages:
            return None
        with open(output_path, "wb") as f:
            writer.write(f)
        return output_path

    def _merge_jsons(
        self,
        forms_dir: Path,
        ordered_forms: List[str],
        output_path: Path,
    ) -> Path:
        """Merge per-form JSON field-maps into a single packet manifest JSON."""
        manifest: Dict[str, dict] = {"_assembly_order": ordered_forms, "forms": {}}
        for form in ordered_forms:
            outputs = self._form_outputs(forms_dir, form)
            if not outputs:
                manifest["forms"][form] = {"_status": "no output found"}
                continue
            # Read the first matching JSON.
            json_files = [p for p in outputs if p.suffix == ".json"]
            if json_files:
                manifest["forms"][form] = json.loads(json_files[0].read_text())
            else:
                # PDF exists but no JSON — record the path.
                manifest["forms"][form] = {"_pdf_path": str(outputs[0])}
        output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return output_path

    def _cover_sheet_markdown(
        self,
        state: "ReturnStateObject",
        packet: PacketManifest,
    ) -> str:
        ident = state.identity
        name = f"{ident.first_name} {ident.last_name}".strip() or "(name pending)"
        tin = ident.primary_tin or "(SSN/ITIN pending — Form W-7 attached)"

        addr = packet.mailing_address
        addr_lines = "  \n".join(
            x for x in (
                addr.get("addressee", ""),
                addr.get("line2", ""),
                addr.get("city_state_zip", ""),
                addr.get("country", ""),
            )
            if x
        )

        forms_list = "\n".join(f"- {f}" for f in packet.forms_in_order) or "- (none)"

        kind = {"federal": "Federal", "ny": "NY"}.get(packet.name, "FICA")
        if packet.amount < 0:
            label = "FICA refund claim" if kind == "FICA" else f"{kind} refund"
            money_line = f"**{label}:** ${-packet.amount:,.2f}"
        else:
            money_line = f"**{kind} balance due:** ${packet.amount:,.2f}"
        checklist = "\n".join(f"- {item}" for item in packet.checklist)
        return (
            f"# {packet.title} — Tax Year {state.tax_year}\n\n"
            f"**Filer:** {name}\n  \n"
            f"**Taxpayer ID:** {tin}\n  \n"
            f"{money_line}\n\n"
            f"## Mail to\n\n{addr_lines}\n\n"
            f"## Enclosed forms, in mailing order\n\n{forms_list}\n\n"
            f"## Before mailing\n\n"
            f"{checklist}\n"
            f"- Make a complete photocopy for your records.\n"
            f"- Use certified mail with return receipt or a trackable carrier.\n"
            "\n*Generated by QuadTax.*\n"
        )


def _federal_checklist(
    state: "ReturnStateObject", only_8843: bool, has_balance_due: bool, has_w7: bool
) -> List[str]:
    if only_8843:
        return ["Sign and date Form 8843. No tax return is needed because you had no US income."]
    items = ["Sign and date Form 1040-NR on page 2."]
    if state.tax.line_8_scholarship > 0:
        amount = f"{state.tax.line_8_scholarship:,.0f}"
        items.append(
            f"Add Schedule 1 (Form 1040): enter {amount} on lines 8r, 9 and 10. Place it right "
            "behind Form 1040-NR."
        )
    items.append("Attach a copy of each W-2 and 1042-S to the front of Form 1040-NR.")
    if has_balance_due:
        items.append(
            "Enclose a check payable to **United States Treasury**, with your SSN/ITIN, "
            f'"{state.tax_year} Form 1040-NR" written on it.'
        )
    if has_w7:
        items.append(
            "Sign **Form W-7** too. It stays on top of the return, with your original passport "
            "(or a certified copy). The whole packet mails to the ITIN Operations address shown "
            "here, NOT the regular address."
        )
        items.append(
            "Ask your school's international office for a letter that says you are here only to "
            "study and will not work. The IRS accepts it instead of a refusal letter from the "
            "Social Security Administration."
        )
    return items


def _strip_meta(value):
    """Recursively drop keys whose name begins with ``_``."""
    if isinstance(value, dict):
        return {k: _strip_meta(v) for k, v in value.items() if not k.startswith("_")}
    if isinstance(value, list):
        return [_strip_meta(v) for v in value]
    return value
