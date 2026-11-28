"""The Hub's idempotency store (``SCITEX_API_IDEMPOTENCY_STORE``).

The SDK replays a write's stored answer for 24 hours (API-I001). For the two
operations that mint a secret (``hub.tokens.create`` and ``.rotate``) that
answer holds a plaintext API key, and the Hub keeps only key hashes at rest. So
the stored copy has the secret removed: a replay returns the token's
metadata with ``token: null`` and ``token_redacted: true``. A client that lost
the original answer cannot recover the secret; it revokes or rotates the
token, which it can identify from the replay.
"""

from __future__ import annotations

from scitex_sdk.app.api_serve import CacheIdempotencyStore

from ._tokens import SECRET_BEARING


class HubIdempotencyStore(CacheIdempotencyStore):
    def put(self, key, digest, status, body):
        operation_id = key[1] if isinstance(key, tuple) and len(key) > 1 else None
        data = body.get("data") if isinstance(body, dict) else None
        if (
            operation_id in SECRET_BEARING
            and isinstance(data, dict)
            and "token" in data
        ):
            body = {**body, "data": {**data, "token": None, "token_redacted": True}}
        super().put(key, digest, status, body)
