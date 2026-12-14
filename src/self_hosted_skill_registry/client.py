"""The client: publish a folder, install by hash-checked download, search, info, yank."""

from __future__ import annotations

import io
import json
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .archive import MAX_ARCHIVE, extract, inspect
from .db import sha256_hex

RECEIPT = ".skillreg.json"


class RegistryError(Exception):
    """The registry refused or something did not verify."""


class HashMismatchError(RegistryError):
    """The downloaded archive does not match its published sha256."""


class Client:
    def __init__(self, base_url: str, token: str | None = None, timeout: float = 30.0) -> None:
        self.base = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, body: bytes | None = None) -> tuple[bytes, Any]:
        request = urllib.request.Request(self.base + path, data=body, method=method)
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        if body is not None:
            request.add_header("Content-Type", "application/zip")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            try:
                detail = json.loads(detail).get("error", detail)
            except json.JSONDecodeError:
                pass
            raise RegistryError(f"HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RegistryError(f"cannot reach {self.base}: {exc.reason}") from exc

    def _json(self, method: str, path: str, body: bytes | None = None) -> Any:
        data, _ = self._request(method, path, body)
        return json.loads(data)

    def search(self, query: str = "") -> list[dict[str, Any]]:
        result = self._json("GET", f"/api/v1/skills?q={quote(query)}")
        return list(result["skills"])

    def info(self, name: str) -> dict[str, Any]:
        info: dict[str, Any] = self._json("GET", f"/api/v1/skills/{quote(name)}")
        return info

    def publish(self, folder: Path, version: str, tags: list[str] | None = None) -> dict[str, Any]:
        archive = zip_folder(folder)
        if len(archive) > MAX_ARCHIVE:
            raise RegistryError(
                f"{folder.name} zips to more than {MAX_ARCHIVE // (1024 * 1024)} MB; the registry limit"
            )
        query = f"?tag={quote(','.join(tags))}" if tags else ""
        result: dict[str, Any] = self._json(
            "POST", f"/api/v1/skills/{quote(folder.name)}/{quote(version)}{query}", archive
        )
        return result

    def yank(self, name: str, version: str) -> dict[str, Any]:
        result: dict[str, Any] = self._json(
            "POST", f"/api/v1/skills/{quote(name)}/{quote(version)}/yank", b""
        )
        return result

    def install(self, name: str, ref: str, destination: Path) -> dict[str, str]:
        """Download name@ref, verify its sha256 three ways, then extract it to destination/<name>."""
        info = self.info(name)
        wanted = info["latest"] if ref == "latest" else info["tags"].get(ref, ref)
        record = next((v for v in info["versions"] if v["version"] == wanted), None)
        if record is None:
            raise RegistryError(f"{name}@{ref} was not found")
        data, headers = self._request(
            "GET", f"/api/v1/skills/{quote(name)}/{quote(wanted)}/download"
        )
        actual = sha256_hex(data)
        if actual != record["sha256"] or actual != headers.get("X-Content-SHA256"):
            raise HashMismatchError(
                f"hash mismatch for {name}@{wanted}: expected {record['sha256']}, got {actual}. Stop and tell the owner."
            )
        package = inspect(data)
        target = destination / name
        if target.exists():
            shutil.rmtree(target)
        destination.mkdir(parents=True, exist_ok=True)
        extract(package, destination)
        _write_receipt(destination, name, wanted, actual, self.base)
        return {"name": name, "version": wanted, "sha256": actual, "path": str(target)}


def _write_receipt(destination: Path, name: str, version: str, digest: str, registry: str) -> None:
    path = destination / RECEIPT
    data = json.loads(path.read_text()) if path.exists() else {}
    data[name] = {"version": version, "sha256": digest, "registry": registry}
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def zip_folder(folder: Path) -> bytes:
    """Zip a skill folder under one root named after it. Symlinks and .git are refused or skipped."""
    if not (folder / "SKILL.md").is_file():
        raise RegistryError(f"{folder} has no SKILL.md")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            if ".git" in relative.parts:
                continue
            if path.is_symlink():
                raise RegistryError(f"{relative} is a symlink; symlinks cannot be published")
            if path.is_file():
                info = zipfile.ZipInfo(
                    f"{folder.name}/{relative.as_posix()}", (2026, 1, 1, 0, 0, 0)
                )
                info.external_attr = (path.stat().st_mode & 0o777) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())
    return buffer.getvalue()
