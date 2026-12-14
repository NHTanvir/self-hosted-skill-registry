"""Command line: serve, token, publish, install, search, info, yank, export, import."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from . import auth, db
from .bundle import BundleError, export_bundle, import_bundle
from .client import Client, RegistryError
from .server import App, make_server

DEFAULT_URL = "http://127.0.0.1:8080"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="skillreg", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def remote(p: argparse.ArgumentParser) -> None:
        p.add_argument("--registry", default=os.environ.get("SKILLREG_URL", DEFAULT_URL))
        p.add_argument("--token", default=os.environ.get("SKILLREG_TOKEN"))

    serve = sub.add_parser("serve", help="run the registry")
    serve.add_argument("--data", default="./data", type=Path)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=8080, type=int)
    serve.add_argument(
        "--private", action="store_true", help="every read needs a token with the read scope"
    )

    token = sub.add_parser("token", help="manage API tokens (works on the data folder directly)")
    token_sub = token.add_subparsers(dest="action", required=True)
    create = token_sub.add_parser("create")
    create.add_argument("--data", default="./data", type=Path)
    create.add_argument(
        "--scopes", default="read,publish", help="comma list of read, publish, admin"
    )
    create.add_argument("--label", default="")
    revoke = token_sub.add_parser("revoke")
    revoke.add_argument("id")
    revoke.add_argument("--data", default="./data", type=Path)
    token_list = token_sub.add_parser("list")
    token_list.add_argument("--data", default="./data", type=Path)

    publish = sub.add_parser("publish", help="publish a skill folder")
    publish.add_argument("folder", type=Path)
    publish.add_argument("--version", required=True)
    publish.add_argument("--tag", action="append", default=[])
    remote(publish)

    install = sub.add_parser("install", help="install name[@version|@tag] after a hash check")
    install.add_argument("spec")
    install.add_argument("--to", default=".agents/skills", type=Path)
    remote(install)

    search = sub.add_parser("search")
    search.add_argument("query", nargs="?", default="")
    remote(search)

    info = sub.add_parser("info")
    info.add_argument("name")
    remote(info)

    yank = sub.add_parser("yank", help="stop a version from being chosen as latest")
    yank.add_argument("spec", help="name@version")
    remote(yank)

    export = sub.add_parser("export", help="write a bundle for an air-gapped registry")
    export.add_argument("--data", default="./data", type=Path)
    export.add_argument("--out", required=True, type=Path)

    imp = sub.add_parser("import", help="load a bundle")
    imp.add_argument("bundle", type=Path)
    imp.add_argument("--data", default="./data", type=Path)
    return parser


def _split(spec: str) -> tuple[str, str]:
    name, _, ref = spec.partition("@")
    return name, ref or "latest"


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except (RegistryError, BundleError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace) -> int:
    command = args.command
    if command == "serve":
        app = App(args.data, private=args.private)
        server = make_server(app, args.host, args.port)
        print(
            f"serving {args.data} on http://{args.host}:{server.server_port} (private={args.private})",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.server_close()
        return 0
    if command == "token":
        conn = db.connect(args.data)
        try:
            if args.action == "create":
                token_id, secret = auth.create_token(conn, args.scopes.split(","), args.label)
                db.audit(conn, "cli", "token-create", token_id)
                conn.commit()
                print(f"token id: {token_id}\nsecret (shown once): {secret}")
            elif args.action == "revoke":
                ok = auth.revoke_token(conn, args.id)
                db.audit(conn, "cli", "token-revoke", args.id)
                conn.commit()
                print("revoked" if ok else "no active token with that id")
                return 0 if ok else 1
            else:
                for row in conn.execute(
                    "SELECT id, scopes, label, revoked FROM tokens ORDER BY id"
                ):
                    state = "revoked" if row["revoked"] else "active"
                    print(f"{row['id']}  {row['scopes']:<22} {state:<8} {row['label']}")
        finally:
            conn.close()
        return 0
    if command == "export":
        count = export_bundle(args.data, args.out)
        print(f"exported {count} versions to {args.out}")
        return 0
    if command == "import":
        added = import_bundle(args.data, args.bundle)
        print(f"imported {added} new versions")
        return 0
    client = Client(args.registry, args.token)
    if command == "publish":
        result = client.publish(args.folder.resolve(), args.version, args.tag)
        print(f"published {result['name']}@{result['version']} sha256 {result['sha256']}")
        for warning in result["warnings"]:
            print(f"warning: {warning}")
    elif command == "install":
        name, ref = _split(args.spec)
        installed = client.install(name, ref, args.to)
        print(f"installed {installed['name']}@{installed['version']} to {installed['path']}")
    elif command == "search":
        for skill in client.search(args.query):
            print(f"{skill['name']:<28} {skill['latest'] or '-':<12} {skill['description'] or ''}")
    elif command == "info":
        skill = client.info(args.name)
        print(f"{skill['name']}  latest {skill['latest']}")
        for version in skill["versions"]:
            flag = " (yanked)" if version["yanked"] else ""
            print(f"  {version['version']}{flag}  {version['sha256'][:16]}")
            for warning in version["warnings"]:
                print(f"    warning: {warning}")
    elif command == "yank":
        name, ref = _split(args.spec)
        client.yank(name, ref)
        print(f"yanked {name}@{ref}")
    return 0
