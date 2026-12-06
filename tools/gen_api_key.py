"""Generate a random API key and its SHA-256 hash for `service/.env` (`CNH_API_KEY_HASHES`)."""

from __future__ import annotations

import hashlib
import secrets


def main() -> int:
    key = "cnh_live_" + secrets.token_urlsafe(24)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    print(f"API Key (give to user once): {key}")
    print(f"SHA-256 (add to CNH_API_KEY_HASHES): {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
