"""API tokens: random, shown once, stored only as a sha256 hash, compared in constant time."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from dataclasses import dataclass

SCOPES = ("read", "publish", "admin")


@dataclass(frozen=True)
class Token:
    id: str
    scopes: frozenset[str]
    label: str

    def allows(self, scope: str) -> bool:
        return "admin" in self.scopes or scope in self.scopes


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(db: sqlite3.Connection, scopes: list[str], label: str = "") -> tuple[str, str]:
    """Return (token id, secret). The secret cannot be read back later."""
    unknown = [s for s in scopes if s not in SCOPES]
    if not scopes or unknown:
        raise ValueError(f"scopes must be a non-empty subset of {', '.join(SCOPES)}")
    secret = secrets.token_urlsafe(32)
    token_id = secrets.token_hex(4)
    db.execute(
        "INSERT INTO tokens (id, sha256, scopes, label) VALUES (?, ?, ?, ?)",
        (token_id, hash_token(secret), ",".join(sorted(set(scopes))), label),
    )
    db.commit()
    return token_id, secret


def authenticate(db: sqlite3.Connection, secret: str | None) -> Token | None:
    if not secret or len(secret) > 200:
        return None
    digest = hash_token(secret)
    row = db.execute(
        "SELECT id, sha256, scopes, label, revoked FROM tokens WHERE sha256 = ?", (digest,)
    ).fetchone()
    if row is None or row["revoked"]:
        return None
    if not hmac.compare_digest(row["sha256"], digest):
        return None
    return Token(row["id"], frozenset(row["scopes"].split(",")), row["label"])


def revoke_token(db: sqlite3.Connection, token_id: str) -> bool:
    cursor = db.execute("UPDATE tokens SET revoked = 1 WHERE id = ? AND revoked = 0", (token_id,))
    db.commit()
    return cursor.rowcount > 0
