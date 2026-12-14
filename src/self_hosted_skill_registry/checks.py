"""Publish-time checks: SKILL.md rules (errors) and a scan for risky scripts (warnings)."""

from __future__ import annotations

import re
from typing import Any

import yaml

from .archive import Package

MAX_DESCRIPTION = 1024
MAX_SCAN_BYTES = 1_000_000

RISKY = (
    (
        re.compile(r"(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b"),
        "downloads and runs a script (curl or wget piped to a shell)",
    ),
    (
        re.compile(r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+(?:--no-preserve-root\s+)?/(?:\s|$|\*)"),
        "deletes the root folder (rm -rf /)",
    ),
    (
        re.compile(r"base64\s+(?:-d|--decode)\b[^\n|]*\|\s*(?:ba|z)?sh\b"),
        "decodes base64 and runs it in a shell",
    ),
)
BINARY_MAGIC = (
    b"\x7fELF",
    b"MZ",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
)
ALLOWED_BINARY = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
)


def frontmatter(text: str) -> dict[str, Any] | None:
    match = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        return None
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def check_package(package: Package, name: str) -> tuple[list[str], list[str]]:
    """Return (errors that reject the publish, warnings shown on the package page)."""
    errors: list[str] = []
    warnings: list[str] = []
    meta = frontmatter(package.skill_md)
    if meta is None:
        errors.append("SKILL.md has no valid frontmatter")
    else:
        if meta.get("name") != name:
            errors.append(f"SKILL.md name '{meta.get('name')}' must equal the skill name '{name}'")
        description = meta.get("description")
        if not isinstance(description, str) or not description.strip():
            errors.append("SKILL.md description is required")
        elif len(description) > MAX_DESCRIPTION:
            errors.append(
                f"SKILL.md description is {len(description)} characters; the limit is {MAX_DESCRIPTION}"
            )
    if package.root != name:
        errors.append(f"the archive folder '{package.root}' must equal the skill name '{name}'")
    for path in sorted(package.files):
        data = package.files[path]
        lowered = path.lower()
        if data.startswith(BINARY_MAGIC) or (
            b"\x00" in data[:8000] and not lowered.endswith(ALLOWED_BINARY)
        ):
            warnings.append(f"{path}: contains binary data")
            continue
        if len(data) > MAX_SCAN_BYTES or lowered.endswith(ALLOWED_BINARY):
            continue
        text = data.decode("utf-8", errors="ignore")
        for pattern, message in RISKY:
            if pattern.search(text):
                warnings.append(f"{path}: {message}")
    return errors, warnings


def skill_description(package: Package) -> str:
    meta = frontmatter(package.skill_md) or {}
    return str(meta.get("description", ""))
