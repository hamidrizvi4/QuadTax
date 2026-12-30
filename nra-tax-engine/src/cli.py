"""Command-line interface for QuadTax.

Usage::

    python -m src.cli generate --intake-json intake.json --output packet/ w2.pdf i94.pdf ...

Reads the documents (any order, any type), prefills the intake from them, applies
the answers in ``intake.json`` (same shape as the API's IntakePayload; only the
values you want to add or change), runs the pipeline and writes the packets.
They are written readable: use this for tests, not for real filers.

For whoever runs the server, with its environment variables set::

    python -m src.cli new-key              a key for QUADTAX_STORAGE_KEY
    python -m src.cli test-alert           send a test message to the alert channel
    python -m src.cli read-log FILING_ID   the decision log of one filing
    python -m src.cli consents             every signed consent, one JSON line each
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict

from src import vault
from src.api import accounts, alerts
from src.assembly.mailing_packager import MailingPackager
from src.intake.document_extractor import DocumentExtractor, OcrResult
from src.intake.intake_schema import IntakePayload
from src.intake.mcq_router import MCQRouter
from src.intake.prefill import build_draft, missing_fields
from src.orchestrator.audit import AUDIT_DIR_ENV, read_log
from src.orchestrator.engine import TaxEngine

logger = logging.getLogger(__name__)


def _overlay(base: Dict[str, Any], changes: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _overlay(base[key], value)
        else:
            base[key] = value
    return base


def cmd_generate(args: argparse.Namespace) -> int:
    out_dir = Path(args.output).expanduser().resolve()
    forms_dir = out_dir / "forms"
    if forms_dir.exists() and any(forms_dir.iterdir()):
        # Packets merge everything in forms/: never mix two people's returns.
        print(f"{forms_dir} already contains a return. Choose an empty --output folder.")
        return 2

    paths = [Path(p).expanduser() for p in args.documents]
    documents = (
        DocumentExtractor().extract_files([(p.read_bytes(), p.name) for p in paths], args.tax_year)
        if paths
        else OcrResult()
    )
    for report in documents.files:
        print(f"{report.filename}: {report.label} [{report.status}] {' '.join(report.messages)}")

    draft = build_draft(documents, args.tax_year).intake.model_dump()
    answers = json.loads(Path(args.intake_json).read_text("utf-8")) if args.intake_json else {}
    intake = IntakePayload.model_validate(_overlay(draft, answers))
    missing = missing_fields(documents, intake)
    if missing:
        print("Missing information. Add it to --intake-json:")
        for field in missing:
            print(f"  {field.path}: {field.label}")
        return 2

    router = MCQRouter()
    _, state = TaxEngine(force_assembly=args.force).run_full_pipeline(
        i94_ocr_text="",
        w2_ocr_texts=[],
        form_1042s_ocr_texts=[],
        mcq_answers=router.to_mcq_answers(intake),
        initial_state=router.populate_state(intake),
        documents=documents,
        output_dir=str(forms_dir),
    )
    package = MailingPackager(tax_year=state.tax_year).assemble(
        state, forms_dir=forms_dir, output_dir=out_dir
    )

    summary_path = out_dir / "summary.json"
    summary = {
        "tax_year": state.tax_year,
        "filer": f"{state.identity.first_name} {state.identity.last_name}".strip(),
        "federal_refund_or_owed": float(state.tax.refund_or_owed),
        "ny_refund_or_owed": float(state.ny.ny_refund_or_owed),
        "fica_refund_amount": float(
            state.fica.incorrect_ss_withheld + state.fica.incorrect_medicare_withheld
        ),
        "forms_required": list(state.forms_required),
        "notices": state.notices,
        "package": package.to_dict(),
    }
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"Wrote {summary_path}")
    print(f"Federal packet: {package.federal.pdf_output or package.federal.json_output}")
    if package.ny:
        print(f"NY packet:      {package.ny.pdf_output or package.ny.json_output}")
    if package.fica_843:
        print(f"FICA 843 packet: {package.fica_843.pdf_output or package.fica_843.json_output}")
    return 0


def cmd_new_key(_args: argparse.Namespace) -> int:
    print(vault.new_key())
    return 0


def cmd_test_alert(_args: argparse.Namespace) -> int:
    if not os.getenv(alerts.WEBHOOK_ENV):
        print(f"{alerts.WEBHOOK_ENV} is not set.")
        return 2
    try:
        alerts.post("QuadTax engine: this is a test. Alerts work.")
    except (OSError, ValueError) as exc:
        print(f"The message did not arrive: {exc}")
        return 1
    print("Sent. Check the channel.")
    return 0


def cmd_read_log(args: argparse.Namespace) -> int:
    try:
        for entry in read_log(args.filing_id):
            print(json.dumps(entry))
    except (KeyError, FileNotFoundError):
        print(f"There is no log for this filing. Is {AUDIT_DIR_ENV} set?")
        return 2
    return 0


def cmd_consents(_args: argparse.Namespace) -> int:
    for record in accounts.all_consents():
        print(json.dumps(record))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli",
        description="QuadTax — NRA tax return generator.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="Run the full pipeline and assemble mail packets.")
    g.add_argument("documents", nargs="*", help="W-2, 1042-S, 1099, I-94, passport, I-20 ...")
    g.add_argument("--intake-json", help="Answers no document contains.")
    g.add_argument("--force", action="store_true", help="Accept all human-review reasons.")
    g.add_argument("--output", required=True, help="Output directory.")
    g.add_argument("--tax-year", type=int, default=2025)
    g.set_defaults(func=cmd_generate)

    for name, run, about in (
        ("new-key", cmd_new_key, "Make a key for QUADTAX_STORAGE_KEY."),
        ("test-alert", cmd_test_alert, "Send a test message to the alert channel."),
        ("read-log", cmd_read_log, "Print the decision log of one filing."),
        ("consents", cmd_consents, "Print every signed consent."),
    ):
        command = sub.add_parser(name, help=about)
        command.set_defaults(func=run)
        if name == "read-log":
            command.add_argument("filing_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
