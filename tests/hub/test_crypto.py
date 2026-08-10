import os

import pytest
from cryptography.exceptions import InvalidTag

from hub.crypto import Ciphertext, EnvelopeCrypto


def test_tenant_key_and_payload_round_trip():
    crypto = EnvelopeCrypto(os.urandom(32))
    dek, wrapped = crypto.new_tenant_key("tenant-a")
    assert crypto.unwrap_tenant_key("tenant-a", wrapped) == dek

    encrypted = crypto.encrypt(
        dek, "private message", aad="tenant-a:conversation-1:user"
    )
    assert encrypted.value != b"private message"
    assert (
        crypto.decrypt(dek, encrypted, aad="tenant-a:conversation-1:user")
        == "private message"
    )


def test_wrong_tenant_cannot_unwrap_key():
    crypto = EnvelopeCrypto(os.urandom(32))
    _, wrapped = crypto.new_tenant_key("tenant-a")
    with pytest.raises(InvalidTag):
        crypto.unwrap_tenant_key("tenant-b", wrapped)


def test_aad_and_ciphertext_tampering_are_rejected():
    crypto = EnvelopeCrypto(os.urandom(32))
    dek, _ = crypto.new_tenant_key("tenant-a")
    encrypted = crypto.encrypt(dek, "secret", aad="scope-a")

    with pytest.raises(InvalidTag):
        crypto.decrypt(dek, encrypted, aad="scope-b")

    damaged = bytearray(encrypted.value)
    damaged[-1] ^= 1
    with pytest.raises(InvalidTag):
        crypto.decrypt(dek, Ciphertext(encrypted.nonce, bytes(damaged)), aad="scope-a")
