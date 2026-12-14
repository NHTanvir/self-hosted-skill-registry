from __future__ import annotations

import io
import threading
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from self_hosted_skill_registry import auth, db
from self_hosted_skill_registry.server import App, make_server

SKILL_MD = "---\nname: {name}\ndescription: Does a thing.\n---\n# {name}\n"


def make_zip(
    name: str = "pdf",
    files: dict[str, bytes | str] | None = None,
    root: str | None = None,
    skill_md: str | None = None,
) -> bytes:
    root = root or name
    entries: dict[str, bytes | str] = {"SKILL.md": skill_md or SKILL_MD.format(name=name)}
    entries.update(files or {})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in entries.items():
            archive.writestr(f"{root}/{path}", content)
    return buffer.getvalue()


def raw_zip(entries: list[tuple[str, bytes, int]]) -> bytes:
    """Build a zip with chosen names and unix modes, for hostile-archive tests."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content, mode in entries:
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return buffer.getvalue()


class Registry:
    def __init__(self, data: Path, private: bool = False) -> None:
        self.data = data
        self.app = App(data, private=private)
        self.server = make_server(self.app, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def token(self, scopes: str = "read,publish") -> str:
        conn = db.connect(self.data)
        try:
            return auth.create_token(conn, scopes.split(","), "test")[1]
        finally:
            conn.close()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def registry(tmp_path: Path) -> Iterator[Registry]:
    reg = Registry(tmp_path / "data")
    yield reg
    reg.close()


@pytest.fixture
def private_registry(tmp_path: Path) -> Iterator[Registry]:
    reg = Registry(tmp_path / "data", private=True)
    yield reg
    reg.close()


@pytest.fixture
def app(tmp_path: Path) -> App:
    return App(tmp_path / "data")
