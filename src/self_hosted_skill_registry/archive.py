"""Read skill archives (zip or .skill) without ever trusting a path, size or file type."""

from __future__ import annotations

import io
import os
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

MAX_ARCHIVE = 10 * 1024 * 1024
MAX_UNPACKED = 50 * 1024 * 1024
MAX_FILES = 500


class ArchiveError(ValueError):
    """The archive is unsafe or malformed."""


@dataclass
class Package:
    root: str
    files: dict[str, bytes] = field(default_factory=dict)
    modes: dict[str, int] = field(default_factory=dict)

    @property
    def skill_md(self) -> str:
        return self.files["SKILL.md"].decode("utf-8", errors="replace")


def _check_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise ArchiveError(f"unsafe entry name {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or name.startswith("/"):
        raise ArchiveError(f"absolute path in archive: {name!r}")
    if any(part == ".." for part in path.parts):
        raise ArchiveError(f"path traversal in archive: {name!r}")
    if path.parts and len(path.parts[0]) >= 2 and path.parts[0][1] == ":":
        raise ArchiveError(f"drive path in archive: {name!r}")
    return path


def inspect(data: bytes) -> Package:
    """Validate an archive and return its single skill folder; raise ArchiveError otherwise."""
    if len(data) > MAX_ARCHIVE:
        raise ArchiveError(f"archive is larger than {MAX_ARCHIVE // (1024 * 1024)} MB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ArchiveError("not a zip archive") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES * 2:
            raise ArchiveError("too many entries")
        files = [i for i in infos if not i.is_dir()]
        if len(files) > MAX_FILES:
            raise ArchiveError(f"more than {MAX_FILES} files")
        if sum(i.file_size for i in files) > MAX_UNPACKED:
            raise ArchiveError("unpacked size is too large")
        roots: set[str] = set()
        package: Package | None = None
        for info in infos:
            path = _check_name(info.filename)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ArchiveError(f"symlink in archive: {info.filename!r}")
            if info.flag_bits & 0x1:
                raise ArchiveError("encrypted entries are not allowed")
            if not info.is_dir() and len(path.parts) < 2:
                raise ArchiveError("files must sit inside one skill folder")
            roots.add(path.parts[0])
        if len(roots) != 1:
            raise ArchiveError("the archive must contain exactly one top-level folder")
        package = Package(root=next(iter(roots)))
        remaining = MAX_UNPACKED
        for info in files:
            relative = "/".join(PurePosixPath(info.filename).parts[1:])
            with archive.open(info) as handle:
                content = handle.read(remaining + 1)
            remaining -= len(content)
            if remaining < 0:
                raise ArchiveError("unpacked size is too large")
            package.files[relative] = content
            package.modes[relative] = (info.external_attr >> 16) & 0o777
    if "SKILL.md" not in package.files:
        raise ArchiveError(f"{package.root}/SKILL.md is missing")
    return package


def extract(package: Package, destination: Path) -> Path:
    """Write the package to destination/<root>. Every path is re-checked against the folder."""
    base = (destination / package.root).resolve()
    base.mkdir(parents=True, exist_ok=True)
    for relative, content in package.files.items():
        target = (base / relative).resolve()
        if not target.is_relative_to(base):
            raise ArchiveError(f"unsafe path {relative!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if package.modes.get(relative, 0) & 0o111:
            os.chmod(target, 0o755)
    return base
