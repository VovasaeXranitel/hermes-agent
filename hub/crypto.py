from __future__ import annotations

import os
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


@dataclass(frozen=True, slots=True)
class Ciphertext:
    nonce: bytes
    value: bytes


class EnvelopeCrypto:
    """AES-256-GCM envelope encryption with a separate DEK per tenant."""

    def __init__(self, master_key: bytes):
        if len(master_key) != 32:
            raise ValueError("master key must be 32 bytes")
        self._master = AESGCM(master_key)

    def new_tenant_key(self, tenant_id: str) -> tuple[bytes, Ciphertext]:
        dek = AESGCM.generate_key(bit_length=256)
        return dek, self.wrap_tenant_key(tenant_id, dek)

    def wrap_tenant_key(self, tenant_id: str, dek: bytes) -> Ciphertext:
        nonce = os.urandom(12)
        aad = f"hermes-hub:tenant-key:v1:{tenant_id}".encode()
        return Ciphertext(nonce, self._master.encrypt(nonce, dek, aad))

    def unwrap_tenant_key(self, tenant_id: str, wrapped: Ciphertext) -> bytes:
        aad = f"hermes-hub:tenant-key:v1:{tenant_id}".encode()
        return self._master.decrypt(wrapped.nonce, wrapped.value, aad)

    @staticmethod
    def encrypt(dek: bytes, plaintext: str, *, aad: str) -> Ciphertext:
        nonce = os.urandom(12)
        return Ciphertext(
            nonce, AESGCM(dek).encrypt(nonce, plaintext.encode(), aad.encode())
        )

    @staticmethod
    def decrypt(dek: bytes, encrypted: Ciphertext, *, aad: str) -> str:
        return (
            AESGCM(dek).decrypt(encrypted.nonce, encrypted.value, aad.encode()).decode()
        )
