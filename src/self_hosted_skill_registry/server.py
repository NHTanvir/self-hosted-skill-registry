"""The HTTP server: JSON API v1 and two HTML pages, on the standard library only."""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import auth, db, semver
from .archive import MAX_ARCHIVE, ArchiveError, inspect
from .checks import check_package, skill_description
from .pages import index_page, skill_page

Response = tuple[int, dict[str, str], bytes]
NAME = r"(?P<name>[a-z][a-z0-9-]{0,63})"
REF = r"(?P<ref>[0-9A-Za-z.+-]{1,64})"
ROUTES = (
    ("GET", re.compile(r"^/healthz$"), "health"),
    ("GET", re.compile(r"^/api/v1/skills$"), "search"),
    ("GET", re.compile(rf"^/api/v1/skills/{NAME}$"), "info"),
    ("GET", re.compile(rf"^/api/v1/skills/{NAME}/{REF}/download$"), "download"),
    ("POST", re.compile(rf"^/api/v1/skills/{NAME}/{REF}$"), "publish"),
    ("POST", re.compile(rf"^/api/v1/skills/{NAME}/{REF}/yank$"), "yank"),
    ("GET", re.compile(r"^/$"), "page_index"),
    ("GET", re.compile(rf"^/skills/{NAME}$"), "page_skill"),
)
SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
}


def _json(status: int, payload: Any, extra: dict[str, str] | None = None) -> Response:
    headers = {**SECURITY, "Content-Type": "application/json", **(extra or {})}
    return status, headers, json.dumps(payload).encode()


def _error(status: int, message: str, extra: dict[str, str] | None = None) -> Response:
    return _json(status, {"error": message}, extra)


class App:
    def __init__(self, data_dir: Path, private: bool = False) -> None:
        self.data_dir = data_dir
        self.private = private
        db.connect(data_dir).close()

    def handle(
        self, method: str, target: str, headers: dict[str, str], body: bytes | None
    ) -> Response:
        url = urlsplit(target)
        query = parse_qs(url.query)
        for route_method, pattern, handler in ROUTES:
            match = pattern.match(url.path)
            if match and route_method == method:
                conn = db.connect(self.data_dir)
                try:
                    response: Response = getattr(self, f"_{handler}")(
                        conn, match.groupdict(), query, headers, body
                    )
                    return response
                finally:
                    conn.close()
        if any(p.match(url.path) for _, p, _ in ROUTES):
            return _error(405, "method not allowed")
        return _error(404, "not found")

    def _token(self, conn: Any, headers: dict[str, str]) -> auth.Token | None:
        value = headers.get("authorization", "")
        return auth.authenticate(conn, value[7:] if value.lower().startswith("bearer ") else None)

    def _need(self, conn: Any, headers: dict[str, str], scope: str) -> auth.Token | Response:
        token = self._token(conn, headers)
        if token is None:
            return _error(401, "a valid token is required", {"WWW-Authenticate": "Bearer"})
        if not token.allows(scope):
            return _error(403, f"the token needs the '{scope}' scope")
        return token

    def _read_gate(self, conn: Any, headers: dict[str, str]) -> Response | None:
        if not self.private:
            return None
        outcome = self._need(conn, headers, "read")
        return outcome if isinstance(outcome, tuple) else None

    def _health(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        return _json(200, {"status": "ok"})

    def _search(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        denied = self._read_gate(conn, headers)
        return denied or _json(200, {"skills": db.search(conn, query.get("q", [""])[0])})

    def _info(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        denied = self._read_gate(conn, headers)
        if denied:
            return denied
        skill = db.get_skill(conn, groups["name"])
        return _json(200, skill) if skill else _error(404, "no such skill")

    def _download(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        denied = self._read_gate(conn, headers)
        if denied:
            return denied
        record = db.resolve(conn, groups["name"], groups["ref"])
        if record is None:
            return _error(404, "no such version")
        data = db.read_blob(self.data_dir, record["sha256"])
        extra = {
            "Content-Type": "application/zip",
            "X-Content-SHA256": record["sha256"],
            "X-Skill-Version": record["version"],
        }
        return 200, {**SECURITY, **extra}, data

    def _publish(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: bytes | None
    ) -> Response:
        outcome = self._need(conn, headers, "publish")
        if isinstance(outcome, tuple):
            return outcome
        name, version = groups["name"], groups["ref"]
        try:
            semver.parse(version)
        except semver.VersionError as exc:
            return _error(400, str(exc))
        tags = [t for value in query.get("tag", []) for t in value.split(",") if t]
        bad = [t for t in tags if not db.TAG.match(t) or t == "latest" or _is_version(t)]
        if bad:
            return _error(400, f"invalid tag: {', '.join(bad)}")
        try:
            package = inspect(body or b"")
        except ArchiveError as exc:
            return _error(400, str(exc))
        errors, warnings = check_package(package, name)
        if errors:
            return _json(400, {"error": "; ".join(errors), "errors": errors})
        data = body or b""
        digest = db.store_blob(self.data_dir, data)
        try:
            db.add_version(
                conn,
                name,
                version,
                skill_description(package),
                digest,
                len(data),
                warnings,
                outcome.id,
                tags,
            )
        except db.Conflict as exc:
            return _error(409, str(exc))
        return _json(
            201, {"name": name, "version": version, "sha256": digest, "warnings": warnings}
        )

    def _yank(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        outcome = self._need(conn, headers, "publish")
        if isinstance(outcome, tuple):
            return outcome
        if not db.yank(conn, groups["name"], groups["ref"], outcome.id):
            return _error(404, "no such version")
        return _json(200, {"name": groups["name"], "version": groups["ref"], "yanked": True})

    def _page_index(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        denied = self._read_gate(conn, headers)
        if denied:
            return denied
        q = query.get("q", [""])[0]
        return (
            200,
            {**SECURITY, "Content-Type": "text/html; charset=utf-8"},
            index_page(db.search(conn, q), q),
        )

    def _page_skill(
        self, conn: Any, groups: dict[str, str], query: Any, headers: Any, body: Any
    ) -> Response:
        denied = self._read_gate(conn, headers)
        if denied:
            return denied
        skill = db.get_skill(conn, groups["name"])
        if skill is None:
            return _error(404, "no such skill")
        return 200, {**SECURITY, "Content-Type": "text/html; charset=utf-8"}, skill_page(skill)


def _is_version(text: str) -> bool:
    try:
        semver.parse(text)
    except semver.VersionError:
        return False
    return True


def make_server(app: App, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "skillreg"

        def _serve(self) -> None:
            headers = {k.lower(): v for k, v in self.headers.items()}
            body: bytes | None = None
            if self.command == "POST":
                try:
                    length = int(headers.get("content-length", "-1"))
                except ValueError:
                    length = -1
                if length < 0 or length > MAX_ARCHIVE:
                    status, message = (
                        (411, "Content-Length is required")
                        if length < 0
                        else (413, "request body is too large")
                    )
                    status, response_headers, payload = _error(
                        status, message, {"Connection": "close"}
                    )
                    self.close_connection = True
                    self._send(status, response_headers, payload)
                    return
                body = self.rfile.read(length)
            self._send(*app.handle(self.command, self.path, headers, body))

        def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        do_GET = _serve  # noqa: N815
        do_POST = _serve  # noqa: N815

        def log_message(self, format: str, *args: Any) -> None:
            pass

    return ThreadingHTTPServer((host, port), Handler)
