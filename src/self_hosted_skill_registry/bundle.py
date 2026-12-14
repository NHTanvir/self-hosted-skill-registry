"""Air-gapped transfer: export a tar of rows and blobs with a hash manifest; import verifies it."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import tarfile
from pathlib import Path

from . import db


class BundleError(Exception):
    """The bundle is damaged, unsafe or conflicts with existing versions."""


def export_bundle(data_dir: Path, out: Path) -> int:
    conn = db.connect(data_dir)
    try:
        skills = [dict(r) for r in conn.execute("SELECT * FROM skills ORDER BY name")]
        versions = [dict(r) for r in conn.execute("SELECT * FROM versions ORDER BY name, version")]
        tags = [dict(r) for r in conn.execute("SELECT * FROM tags ORDER BY name, tag")]
    finally:
        conn.close()
    hashes = sorted({v["sha256"] for v in versions})
    manifest = {"format": 1, "skills": skills, "versions": versions, "tags": tags, "blobs": hashes}
    with tarfile.open(out, "w") as archive:
        payload = json.dumps(manifest, indent=2).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
        for digest in hashes:
            data = db.read_blob(data_dir, digest)
            entry = tarfile.TarInfo(f"blobs/{digest}.zip")
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return len(versions)


def import_bundle(data_dir: Path, bundle: Path) -> int:
    blobs: dict[str, bytes] = {}
    manifest: dict[str, list[dict[str, object]]] | None = None
    with tarfile.open(bundle, "r") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                raise BundleError(f"unexpected entry in bundle: {member.name}")
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            if member.name == "manifest.json":
                manifest = json.loads(extracted.read())
            elif re.fullmatch(r"blobs/[0-9a-f]{64}\.zip", member.name):
                blobs[member.name[6:-4]] = extracted.read()
            else:
                raise BundleError(f"unexpected entry in bundle: {member.name}")
    if manifest is None:
        raise BundleError("bundle has no manifest.json")
    for digest, data in blobs.items():
        if db.sha256_hex(data) != digest:
            raise BundleError(f"blob {digest} does not match its hash")
    wanted = {str(v["sha256"]) for v in manifest["versions"]}
    if wanted - set(blobs):
        raise BundleError("the manifest lists blobs that are missing from the bundle")
    conn = db.connect(data_dir)
    added = 0
    try:
        for version in manifest["versions"]:
            row = conn.execute(
                "SELECT sha256 FROM versions WHERE name = ? AND version = ?",
                (version["name"], version["version"]),
            ).fetchone()
            if row is not None and row["sha256"] != version["sha256"]:
                raise BundleError(
                    f"{version['name']}@{version['version']} already exists with different content"
                )
        with conn:
            for skill in manifest["skills"]:
                conn.execute(
                    "INSERT INTO skills (name, description, created_at) VALUES (:name, :description, :created_at) "
                    "ON CONFLICT(name) DO UPDATE SET description = excluded.description",
                    skill,
                )
            for version in manifest["versions"]:
                db.store_blob(data_dir, blobs[str(version["sha256"])])
                try:
                    conn.execute(
                        "INSERT INTO versions (name, version, sha256, size, warnings, yanked, published_by, published_at) "
                        "VALUES (:name, :version, :sha256, :size, :warnings, :yanked, :published_by, :published_at)",
                        version,
                    )
                    added += 1
                except sqlite3.IntegrityError:
                    conn.execute(
                        "UPDATE versions SET yanked = :yanked WHERE name = :name AND version = :version",
                        version,
                    )
            for tag in manifest["tags"]:
                conn.execute(
                    "INSERT INTO tags VALUES (:name, :tag, :version) "
                    "ON CONFLICT(name, tag) DO UPDATE SET version = excluded.version",
                    tag,
                )
            db.audit(conn, "import", "import", str(bundle.name))
    finally:
        conn.close()
    return added
