"""Where generated returns live on disk.

Every filing gets its own directory under a random, unguessable id. That is what
keeps one person's return out of another person's packet, and what makes erasure
and retention a single ``rmtree``. Callers never supply a path: they hold an id,
and only the three known packet names can be downloaded.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

from src.orchestrator.audit import _AUDIT_DIR_ENV

logger = logging.getLogger(__name__)

_ROOT_ENV = "QUADTAX_FILINGS_DIR"
_RETENTION_ENV = "QUADTAX_RETENTION_HOURS"
_ID_RE = re.compile(r"^[0-9a-f]{32}$")

PACKET_FILES = {
    "federal": "packet_federal.pdf",
    "ny": "packet_NY.pdf",
    "fica_843": "packet_843.pdf",
}


def root() -> Path:
    return Path(os.getenv(_ROOT_ENV, "outputs")).absolute()


def retention_seconds() -> float:
    return float(os.getenv(_RETENTION_ENV, "24")) * 3600


def create() -> tuple[str, Path]:
    filing_id = uuid.uuid4().hex
    path = root() / filing_id
    path.mkdir(parents=True, mode=0o700)
    return filing_id, path


def packet_path(filing_id: str, packet: str) -> Optional[Path]:
    """Path of a packet that exists and has not expired, else None."""
    if not _ID_RE.match(filing_id) or packet not in PACKET_FILES:
        return None
    path = root() / filing_id / PACKET_FILES[packet]
    if not path.is_file() or _expired(path.parent):
        return None
    return path


def delete(filing_id: str) -> bool:
    """Erase everything stored for one filing. False when nothing was found."""
    if not _ID_RE.match(filing_id):
        return False
    found = False
    for base in _bases():
        path = base / filing_id
        if path.is_dir():
            shutil.rmtree(path)
            found = True
    return found


def _bases() -> list[Path]:
    """Folders that hold one sub-folder per filing: packets, and audit logs if kept."""
    audit = os.getenv(_AUDIT_DIR_ENV)
    return [root(), Path(audit)] if audit else [root()]


def _expired(path: Path) -> bool:
    return time.time() - path.stat().st_mtime > retention_seconds()


def purge_expired() -> int:
    """Delete filings older than the retention window; returns how many."""
    # A filing that stopped before its packets were made only has an audit log.
    expired = {
        p.name
        for base in _bases()
        if base.is_dir()
        for p in base.iterdir()
        if _ID_RE.match(p.name) and _expired(p)
    }
    for filing_id in expired:
        delete(filing_id)
    if expired:
        logger.info("Purged %d expired filings", len(expired))
    return len(expired)
