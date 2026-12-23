"""A software passkey: a real authenticator, without the hardware.

It makes a real ES256 key pair, a real "none" attestation and real signed
assertions, in the JSON a browser posts, so the tests run allauth's and
python-fido2's verification unmodified. What a browser and a phone would
refuse to do (another origin, another relying party, no user verification) can
be asked for explicitly: those answers are correctly signed, and the server
alone must refuse them.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2 import cbor
from fido2.utils import websafe_decode, websafe_encode

USER_PRESENT = 0x01
USER_VERIFIED = 0x04
HAS_CREDENTIAL = 0x40


class SoftPasskey:
    def __init__(self, origin: str):
        self.origin = origin
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.user_handle = b""
        self.counter = 0

    # ── the two things an authenticator does ────────────────────────────

    def create(self, options: dict, *, origin=None, rp_id=None, verified=True) -> dict:
        """Answer ``navigator.credentials.create(options)``."""
        public_key = options["publicKey"]
        self.user_handle = websafe_decode(public_key["user"]["id"])
        auth_data = (
            self._auth_data(
                rp_id or public_key["rp"]["id"], verified, extra=HAS_CREDENTIAL
            )
            + bytes(16)
            + struct.pack(">H", len(self.credential_id))
            + self.credential_id
            + cbor.encode(self._cose_key())
        )
        attestation = cbor.encode({"fmt": "none", "attStmt": {}, "authData": auth_data})
        client_data = self._client_data("webauthn.create", public_key, origin)
        return self._answer(
            {
                "clientDataJSON": websafe_encode(client_data),
                "attestationObject": websafe_encode(attestation),
            }
        )

    def get(
        self,
        options: dict,
        *,
        origin=None,
        rp_id=None,
        verified=True,
        user_handle=None,
        **client_data,
    ) -> dict:
        """Answer ``navigator.credentials.get(options)``."""
        public_key = options["publicKey"]
        auth_data = self._auth_data(rp_id or public_key["rpId"], verified)
        client_data = self._client_data(
            "webauthn.get", public_key, origin, **client_data
        )
        signature = self.key.sign(
            auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        return self._answer(
            {
                "clientDataJSON": websafe_encode(client_data),
                "authenticatorData": websafe_encode(auth_data),
                "signature": websafe_encode(signature),
                "userHandle": websafe_encode(user_handle or self.user_handle),
            }
        )

    # ── the bytes ───────────────────────────────────────────────────────

    def _auth_data(self, rp_id: str, verified: bool, extra: int = 0) -> bytes:
        self.counter += 1
        flags = USER_PRESENT | extra | (USER_VERIFIED if verified else 0)
        return hashlib.sha256(rp_id.encode()).digest() + struct.pack(
            ">BI", flags, self.counter
        )

    def _cose_key(self) -> dict:
        point = self.key.public_key().public_numbers()
        return {
            1: 2,  # kty: EC2
            3: -7,  # alg: ES256
            -1: 1,  # crv: P-256
            -2: point.x.to_bytes(32, "big"),
            -3: point.y.to_bytes(32, "big"),
        }

    def _client_data(self, kind: str, public_key: dict, origin, **extra) -> bytes:
        return json.dumps(
            {
                "type": kind,
                "challenge": public_key["challenge"],
                "origin": origin or self.origin,
                "crossOrigin": False,
                **extra,
            }
        ).encode()

    def _answer(self, response: dict) -> dict:
        credential_id = websafe_encode(self.credential_id)
        return {
            "id": credential_id,
            "rawId": credential_id,
            "type": "public-key",
            "clientExtensionResults": {},
            "response": response,
        }
