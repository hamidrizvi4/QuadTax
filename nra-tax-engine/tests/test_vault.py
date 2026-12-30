"""What is encrypted opens only with the key, unchanged, and in its own place."""

import asyncio

import pytest

from src import vault
from src.api import main


def test_the_same_data_never_looks_the_same():
    first, second = (vault.seal(b"refund $210", "a/b") for _ in range(2))
    assert first != second and b"refund" not in first
    assert vault.unseal(first, "a/b") == b"refund $210"


@pytest.mark.parametrize("change", [lambda s: s[:-1], lambda s: s[:20] + b"x" + s[21:], lambda s: b""])
def test_a_changed_file_does_not_open(change):
    with pytest.raises(vault.VaultError):
        vault.unseal(change(vault.seal(b"refund $210", "a/b")), "a/b")


def test_a_moved_file_does_not_open():
    with pytest.raises(vault.VaultError):
        vault.unseal(vault.seal(b"x", "a/b"), "a/c")


def test_an_old_key_opens_but_does_not_lock(monkeypatch):
    old, new = vault.new_key(), vault.new_key()
    monkeypatch.setenv(vault.KEY_ENV, old)
    before = vault.seal(b"x", "a")
    monkeypatch.setenv(vault.KEY_ENV, f"{new}, {old}")
    after = vault.seal(b"y", "a")
    assert vault.unseal(before, "a") == b"x"
    assert vault.renew(after, "a") is None and vault.unseal(vault.renew(before, "a"), "a") == b"x"
    monkeypatch.setenv(vault.KEY_ENV, new)
    assert vault.unseal(after, "a") == b"y"
    with pytest.raises(vault.VaultError):
        vault.unseal(before, "a")


@pytest.mark.parametrize("key", ["", "change-me", "short", "A" * 43 + "=", "not base64 at all!"])
def test_the_server_does_not_start_without_a_real_key(monkeypatch, key):
    monkeypatch.setenv(vault.KEY_ENV, key)

    async def start():
        async with main._lifespan(main.app):
            pass

    with pytest.raises(vault.VaultError, match="new-key"):
        asyncio.run(start())
