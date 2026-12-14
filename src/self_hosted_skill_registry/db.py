"""SQLite storage and content-addressed blobs. Versions are immutable once published."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import semver

SCHEMA = (
    """CREATE TABLE skills (name TEXT PRIMARY KEY, description TEXT, created_at TEXT)""",
    """CREATE TABLE versions (
        name TEXT REFERENCES skills(name), version TEXT, sha256 TEXT NOT NULL,
        size INTEGER, warnings TEXT, yanked INTEGER DEFAULT 0, published_by TEXT,
        published_at TEXT, PRIMARY KEY (name, version))""",
    """CREATE TABLE tags (name TEXT, tag TEXT, version TEXT, PRIMARY KEY (name, tag))""",
    """CREATE TABLE tokens (
        id TEXT PRIMARY KEY, sha256 TEXT UNIQUE, scopes TEXT, label TEXT, revoked INTEGER DEFAULT 0)""",
    """CREATE TABLE audit (at TEXT, token_id TEXT, action TEXT, target TEXT)""",
)
NAME = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
TAG = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


class Conflict(Exception):
    """A published version already exists."""


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def valid_name(name: str) -> bool:
    return bool(NAME.match(name)) and len(name) <= 64


def connect(data_dir: Path) -> sqlite3.Connection:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "blobs").mkdir(exist_ok=True)
    conn = sqlite3.connect(data_dir / "registry.db", timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS migrations (version INTEGER PRIMARY KEY, applied_at TEXT)"
    )
    if conn.execute("SELECT 1 FROM migrations WHERE version = 1").fetchone() is None:
        with conn:
            for statement in SCHEMA:
                conn.execute(statement)
            conn.execute("INSERT INTO migrations VALUES (1, ?)", (now(),))
    return conn


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_blob(data_dir: Path, data: bytes) -> str:
    """Write the archive once, named by its hash, and return the hash."""
    digest = sha256_hex(data)
    target = data_dir / "blobs" / f"{digest}.zip"
    if not target.exists():
        fd, temp = tempfile.mkstemp(dir=data_dir / "blobs")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temp, target)
    return digest


def read_blob(data_dir: Path, digest: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("bad digest")
    return (data_dir / "blobs" / f"{digest}.zip").read_bytes()


def audit(conn: sqlite3.Connection, token_id: str, action: str, target: str) -> None:
    conn.execute("INSERT INTO audit VALUES (?, ?, ?, ?)", (now(), token_id, action, target))


def add_version(
    conn: sqlite3.Connection,
    name: str,
    version: str,
    description: str,
    digest: str,
    size: int,
    warnings: list[str],
    token_id: str,
    tags: list[str],
) -> None:
    try:
        with conn:
            conn.execute(
                "INSERT INTO skills (name, description, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET description = excluded.description",
                (name, description, now()),
            )
            conn.execute(
                "INSERT INTO versions (name, version, sha256, size, warnings, published_by, published_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (name, version, digest, size, json.dumps(warnings), token_id, now()),
            )
            for tag in tags:
                conn.execute(
                    "INSERT INTO tags VALUES (?, ?, ?) ON CONFLICT(name, tag) DO UPDATE SET version = excluded.version",
                    (name, tag, version),
                )
            audit(conn, token_id, "publish", f"{name}@{version}")
    except sqlite3.IntegrityError as exc:
        raise Conflict(f"version {version} already exists (versions are immutable)") from exc


def yank(conn: sqlite3.Connection, name: str, version: str, token_id: str) -> bool:
    with conn:
        cursor = conn.execute(
            "UPDATE versions SET yanked = 1 WHERE name = ? AND version = ?", (name, version)
        )
        if cursor.rowcount:
            audit(conn, token_id, "yank", f"{name}@{version}")
    return cursor.rowcount > 0


def versions_of(conn: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM versions WHERE name = ?", (name,)).fetchall()
    items = [
        {
            "version": r["version"],
            "sha256": r["sha256"],
            "size": r["size"],
            "yanked": bool(r["yanked"]),
            "warnings": json.loads(r["warnings"] or "[]"),
            "published_at": r["published_at"],
        }
        for r in rows
    ]
    return sorted(items, key=lambda item: semver.parse(item["version"]), reverse=True)


def latest(items: list[dict[str, Any]]) -> str | None:
    """Highest stable version that is not yanked; a pre-release only if nothing else exists."""
    live = [i for i in items if not i["yanked"]]
    stable = [i for i in live if not semver.parse(i["version"]).is_prerelease]
    pool = stable or live
    return pool[0]["version"] if pool else None


def tags_of(conn: sqlite3.Connection, name: str) -> dict[str, str]:
    rows = conn.execute(
        "SELECT tag, version FROM tags WHERE name = ? ORDER BY tag", (name,)
    ).fetchall()
    return {r["tag"]: r["version"] for r in rows}


def get_skill(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM skills WHERE name = ?", (name,)).fetchone()
    if row is None:
        return None
    items = versions_of(conn, name)
    return {
        "name": name,
        "description": row["description"],
        "latest": latest(items),
        "tags": tags_of(conn, name),
        "versions": items,
    }


def search(conn: sqlite3.Connection, query: str) -> list[dict[str, Any]]:
    pattern = (
        "%" + query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    )
    rows = conn.execute(
        "SELECT name FROM skills WHERE lower(name) LIKE ? ESCAPE '\\' OR lower(description) LIKE ? ESCAPE '\\' "
        "ORDER BY name",
        (pattern, pattern),
    ).fetchall()
    result = []
    for row in rows:
        skill = get_skill(conn, row["name"])
        if skill:
            result.append({k: skill[k] for k in ("name", "description", "latest")})
    return result


def resolve(conn: sqlite3.Connection, name: str, ref: str) -> dict[str, Any] | None:
    """Turn a version, a tag or 'latest' into one version record."""
    skill = get_skill(conn, name)
    if skill is None:
        return None
    wanted = skill["latest"] if ref == "latest" else skill["tags"].get(ref, ref)
    return next((v for v in skill["versions"] if v["version"] == wanted), None)
