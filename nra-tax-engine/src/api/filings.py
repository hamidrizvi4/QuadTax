"""Finished returns, encrypted on disk, one folder per filer and one per filing in it.

    <root>/<filer>/<filing>/federal.pdf.sealed

Both ids are random. Who owns a filing is its place: a filer can only name filings in
their own folder, and a file moved to another folder no longer decrypts. Erasure and
retention are a single ``rmtree``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from src import vault
from src.orchestrator.audit import AUDIT_DIR_ENV

logger = logging.getLogger(__name__)

_ROOT_ENV = "QUADTAX_FILINGS_DIR"
_RETENTION_ENV = "QUADTAX_RETENTION_HOURS"
_ID = re.compile(r"[0-9a-f]{32}")
_KEPT_PER_FILER = 3  # changing an answer makes a new filing; the oldest one goes
_MEMORY_DISK = Path("/dev/shm")
_WORKSPACE = "quadtax-"

PACKET_FILES = {
    "federal": "packet_federal.pdf",
    "ny": "packet_NY.pdf",
    "fica_843": "packet_843.pdf",
}


def root() -> Path:
    return Path(os.getenv(_ROOT_ENV, "outputs")).absolute()


def retention_seconds() -> float:
    return float(os.getenv(_RETENTION_ENV, "24")) * 3600


def new_id() -> str:
    return uuid.uuid4().hex


def workspace() -> tempfile.TemporaryDirectory:
    """A folder in memory for the readable forms, gone when the packets are made."""
    in_memory = _MEMORY_DISK if os.access(_MEMORY_DISK, os.W_OK) else None
    if in_memory is None:
        logger.warning("This system has no /dev/shm, so forms touch the disk while they are made")
    return tempfile.TemporaryDirectory(prefix=_WORKSPACE, dir=in_memory)


def save(filer: str, filing_id: str, made_in: Path, summary: Dict[str, Any]) -> None:
    """Encrypt the packets found in ``made_in``, and what the results page shows."""
    files = {
        packet: (made_in / name).read_bytes()
        for packet, name in PACKET_FILES.items()
        if (made_in / name).is_file()
    }
    files["summary"] = json.dumps(summary).encode()
    folder = root() / filer / filing_id
    folder.mkdir(parents=True, mode=0o700)
    for name, data in files.items():
        handle = os.open(folder / f"{name}.sealed", os.O_WRONLY | os.O_CREAT, 0o600)
        with open(handle, "wb") as out:
            out.write(vault.seal(data, f"{filer}/{filing_id}/{name}"))
    for old in sorted(_filings(filer), key=lambda p: p.stat().st_mtime)[:-_KEPT_PER_FILER]:
        delete(filer, old.name)


def _read(filer: str, filing_id: str, name: str) -> Optional[bytes]:
    if not (_ID.fullmatch(filer) and _ID.fullmatch(filing_id)):
        return None
    path = root() / filer / filing_id / f"{name}.sealed"
    if not path.is_file() or _expired(path.parent):
        return None
    return vault.unseal(path.read_bytes(), f"{filer}/{filing_id}/{name}")


def packet(filer: str, filing_id: str, name: str) -> Optional[bytes]:
    """The PDF, or None when this filer has no such packet or it has expired."""
    return _read(filer, filing_id, name) if name in PACKET_FILES else None


def summaries(filer: str) -> List[Dict[str, Any]]:
    """The filer's filings that can still be downloaded, newest first."""
    found = []
    for folder in sorted(_filings(filer), key=lambda p: p.stat().st_mtime, reverse=True):
        summary = _read(filer, folder.name, "summary")
        if summary:
            left = folder.stat().st_mtime + retention_seconds() - time.time()
            found.append({**json.loads(summary), "expires_in_hours": max(1, int(left // 3600))})
    return found


def delete(filer: str, filing_id: str) -> bool:
    """Erase everything kept for one filing. False when this filer has no such filing."""
    if not (_ID.fullmatch(filer) and _ID.fullmatch(filing_id)):
        return False
    folder = root() / filer / filing_id
    if not folder.is_dir():
        return False
    shutil.rmtree(folder)
    delete_log(filing_id)
    return True


def delete_all(filer: str) -> None:
    for folder in list(_filings(filer)):
        delete(filer, folder.name)
    if _ID.fullmatch(filer):
        shutil.rmtree(root() / filer, ignore_errors=True)


def delete_log(filing_id: str) -> None:
    """The decision log of one filing, also of one that stopped before it had packets."""
    logs = os.getenv(AUDIT_DIR_ENV)
    if logs and _ID.fullmatch(filing_id):
        shutil.rmtree(Path(logs) / filing_id, ignore_errors=True)


def _folders(base: Path) -> Iterator[Path]:
    if base.is_dir():
        yield from (p for p in base.iterdir() if _ID.fullmatch(p.name) and p.is_dir())


def _filings(filer: str) -> Iterator[Path]:
    return _folders(root() / filer) if _ID.fullmatch(filer) else iter(())


def _expired(path: Path) -> bool:
    return time.time() - path.stat().st_mtime > retention_seconds()


def purge_expired() -> int:
    """Delete filings and logs older than the retention window; returns how many filings."""
    purged = 0
    for filer in _folders(root()):
        for filing in _folders(filer):
            if _expired(filing):
                delete(filer.name, filing.name)
                purged += 1
        if _expired(filer) and not any(_folders(filer)):
            shutil.rmtree(filer)  # empty, or readable packets from before encryption
    logs = os.getenv(AUDIT_DIR_ENV)
    for log in _folders(Path(logs)) if logs else ():
        if _expired(log):
            shutil.rmtree(log)
            purged += 1
    for left in _MEMORY_DISK.glob(f"{_WORKSPACE}*"):  # by a server that was killed
        if time.time() - left.stat().st_mtime > 3600:
            shutil.rmtree(left, ignore_errors=True)
    if purged:
        logger.info("Purged %d expired filings", purged)
    return purged
