"""Encrypts what the server keeps on disk: finished returns, decision logs and consents.

AES-256-GCM with the key in ``QUADTAX_STORAGE_KEY``, which is not on the disk it protects.
Each file is tied to its place: moved to another filer or renamed, it does not open.

To change the key, put the new one first and keep the old one for two days::

    QUADTAX_STORAGE_KEY=new,old
"""

from __future__ import annotations

import base64
import binascii
import os
from typing import List, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_ENV = "QUADTAX_STORAGE_KEY"
_NONCE = 12  # bytes, random for each file


class VaultError(RuntimeError):
    """The key is missing or malformed, or does not open this file."""


def new_key() -> str:
    return base64.urlsafe_b64encode(AESGCM.generate_key(256)).decode()


def _keys() -> List[AESGCM]:
    """The key that locks, then older ones that may still open."""
    keys = []
    for text in os.getenv(KEY_ENV, "").split(","):
        try:
            key = base64.b64decode(text.strip(), altchars=b"-_", validate=True)
        except binascii.Error:
            key = b""
        if len(key) != 32 or len(set(key)) < 8:  # 32 equal letters are no key
            raise VaultError(
                f"{KEY_ENV} must hold 32 random bytes. Make one with: python -m src.cli new-key"
            )
        keys.append(AESGCM(key))
    return keys


def check() -> None:
    """Raise :class:`VaultError` unless the key can be used."""
    _keys()


def seal(data: bytes, place: str) -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + _keys()[0].encrypt(nonce, data, place.encode())


def _try(key: AESGCM, sealed: bytes, place: str) -> Optional[bytes]:
    try:
        return key.decrypt(sealed[:_NONCE], sealed[_NONCE:], place.encode())
    except (InvalidTag, ValueError):
        return None


def unseal(sealed: bytes, place: str) -> bytes:
    for key in _keys():
        data = _try(key, sealed, place)
        if data is not None:
            return data
    raise VaultError("No key opens this file.")


def renew(sealed: bytes, place: str) -> Optional[bytes]:
    """The same data under the newest key, or None when it already is."""
    if _try(_keys()[0], sealed, place) is not None:
        return None
    return seal(unseal(sealed, place), place)
