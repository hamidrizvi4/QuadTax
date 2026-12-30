"""Who is signed in: passkeys, sessions and consents, in one small database.

There is no name, email or password here. An account is a random id and the public half
of a passkey; the private half never leaves the filer's device. What a copy of this file
gives away is therefore nothing to sign in with: sessions are stored as hashes, and
signed consents, which hold a name, are encrypted (:mod:`src.vault`).

SQLite serves all worker processes of one machine. Several machines need a shared
database instead (docs/operations.md).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, NamedTuple, Optional

from src import vault
from src.api import filings

DATABASE_ENV = "QUADTAX_ACCOUNTS_DB"

IDLE_SECONDS = 30 * 60
SESSION_SECONDS = 12 * 3600
CHALLENGE_SECONDS = 5 * 60
_DAY = 86400
UNUSED_ACCOUNT_SECONDS = 400 * _DAY  # one season to the next
CONSENT_KEPT_SECONDS = 3 * 366 * _DAY  # how long the IRS can usually ask about a return
_SECONDS_BETWEEN_TOUCHES = 60  # one write a minute is enough to know a session is in use

_TABLES = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, created REAL NOT NULL, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS passkeys (
    id BLOB PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts ON DELETE CASCADE,
    public_key BLOB NOT NULL, uses INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    hash TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts ON DELETE CASCADE,
    ends REAL NOT NULL, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS challenges (
    challenge BLOB PRIMARY KEY, purpose TEXT NOT NULL, ends REAL NOT NULL);
CREATE TABLE IF NOT EXISTS consents (
    id INTEGER PRIMARY KEY, account TEXT NOT NULL, version TEXT NOT NULL,
    signed REAL NOT NULL, sealed BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS consents_by_account ON consents (account, signed);
"""


class Passkey(NamedTuple):
    account: str
    public_key: bytes
    uses: int


def path() -> Path:
    chosen = os.getenv(DATABASE_ENV)
    return Path(chosen).absolute() if chosen else filings.root() / "accounts.sqlite3"


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    """One connection per question. Everything in the block happens, or nothing."""
    file = path()
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(file, os.O_CREAT, 0o600))
    db = sqlite3.connect(file, timeout=10)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'consents'").fetchone():
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(_TABLES)
        with db:
            yield db
    finally:
        db.close()


# -- Challenges: the random question a passkey signs, good for one answer ------------


def remember_challenge(challenge: bytes, purpose: str) -> None:
    now = time.time()
    with _database() as db:
        db.execute("DELETE FROM challenges WHERE ends < ?", (now,))
        db.execute(
            "INSERT INTO challenges VALUES (?, ?, ?)", (challenge, purpose, now + CHALLENGE_SECONDS)
        )


def take_challenge(challenge: bytes, purpose: str) -> bool:
    """True once for a challenge of ours that is still fresh."""
    with _database() as db:
        gone = db.execute(
            "DELETE FROM challenges WHERE challenge = ? AND purpose = ? AND ends > ?",
            (challenge, purpose, time.time()),
        )
        return gone.rowcount == 1


# -- Accounts and passkeys -----------------------------------------------------------


def create(passkey_id: bytes, public_key: bytes, uses: int) -> str:
    account, now = filings.new_id(), time.time()
    with _database() as db:
        db.execute("INSERT INTO accounts VALUES (?, ?, ?)", (account, now, now))
        db.execute(
            "INSERT INTO passkeys VALUES (?, ?, ?, ?)", (passkey_id, account, public_key, uses)
        )
    return account


def passkey(passkey_id: bytes) -> Optional[Passkey]:
    with _database() as db:
        row = db.execute(
            "SELECT account, public_key, uses FROM passkeys WHERE id = ?", (passkey_id,)
        ).fetchone()
    return Passkey(*row) if row else None


def passkey_used(passkey_id: bytes, uses: int) -> None:
    with _database() as db:
        db.execute("UPDATE passkeys SET uses = ? WHERE id = ?", (uses, passkey_id))


def delete(account: str) -> None:
    """Forget the filer and their returns. A signed consent stays: it is our proof."""
    filings.delete_all(account)
    with _database() as db:
        db.execute("DELETE FROM accounts WHERE id = ?", (account,))


# -- Sessions ------------------------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(account: str) -> str:
    """A new random token. Only its hash is kept, so the file cannot sign anyone in."""
    token, now = secrets.token_urlsafe(32), time.time()
    with _database() as db:
        db.execute("DELETE FROM sessions WHERE ends < ? OR seen < ?", (now, now - IDLE_SECONDS))
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?)",
            (_hash(token), account, now + SESSION_SECONDS, now),
        )
        db.execute("UPDATE accounts SET seen = ? WHERE id = ?", (now, account))
    return token


def signed_in(token: str) -> Optional[str]:
    """The account of a session that is neither over nor idle."""
    if not token:
        return None
    now = time.time()
    with _database() as db:
        row = db.execute(
            "SELECT account, seen FROM sessions WHERE hash = ? AND ends > ? AND seen > ?",
            (_hash(token), now, now - IDLE_SECONDS),
        ).fetchone()
        if not row:
            return None
        account, seen = row
        if now - seen > _SECONDS_BETWEEN_TOUCHES:
            db.execute("UPDATE sessions SET seen = ? WHERE hash = ?", (now, _hash(token)))
    return account


def end_session(token: str) -> None:
    with _database() as db:
        db.execute("DELETE FROM sessions WHERE hash = ?", (_hash(token),))


# -- Consents ------------------------------------------------------------------------


def save_consent(account: str, version: str, record: Dict[str, Any]) -> None:
    sealed = vault.seal(json.dumps(record).encode(), f"consent/{account}")
    with _database() as db:
        db.execute(
            "INSERT INTO consents (account, version, signed, sealed) VALUES (?, ?, ?, ?)",
            (account, version, time.time(), sealed),
        )


def consent(account: str, version: str, valid_seconds: float) -> Optional[Dict[str, Any]]:
    """The newest consent to this version of the text that is still valid."""
    with _database() as db:
        row = db.execute(
            "SELECT sealed FROM consents WHERE account = ? AND version = ? AND signed > ? "
            "ORDER BY signed DESC LIMIT 1",
            (account, version, time.time() - valid_seconds),
        ).fetchone()
    return json.loads(vault.unseal(row[0], f"consent/{account}")) if row else None


def all_consents() -> Iterator[Dict[str, Any]]:
    """Every signed consent, oldest first, for whoever must prove one."""
    with _database() as db:
        rows = db.execute("SELECT account, sealed FROM consents ORDER BY signed").fetchall()
    for account, sealed in rows:
        yield json.loads(vault.unseal(sealed, f"consent/{account}"))


# -- Housekeeping --------------------------------------------------------------------


def purge() -> None:
    """Forget what is over, and lock consents again after a change of the storage key."""
    now = time.time()
    with _database() as db:
        db.execute("DELETE FROM accounts WHERE seen < ?", (now - UNUSED_ACCOUNT_SECONDS,))
        db.execute("DELETE FROM consents WHERE signed < ?", (now - CONSENT_KEPT_SECONDS,))
        db.execute("DELETE FROM sessions WHERE ends < ? OR seen < ?", (now, now - IDLE_SECONDS))
        db.execute("DELETE FROM challenges WHERE ends < ?", (now,))
        kept = db.execute("SELECT id, account, sealed FROM consents").fetchall()
        for number, account, sealed in kept:
            renewed = vault.renew(sealed, f"consent/{account}")
            if renewed:
                db.execute("UPDATE consents SET sealed = ? WHERE id = ?", (renewed, number))
