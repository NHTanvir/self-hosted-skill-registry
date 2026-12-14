"""Small HTML pages. Every value that comes from a publisher is escaped."""

from __future__ import annotations

from html import escape
from typing import Any

STYLE = (
    "body{font:16px/1.5 system-ui,sans-serif;max-width:56rem;margin:2rem auto;padding:0 1rem}"
    "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #8884;padding:.4rem;text-align:left}"
    "code{background:#8882;padding:.1rem .3rem;border-radius:3px}.warn{color:#b45309}.yanked{opacity:.55}"
)


def _page(title: str, body: str) -> bytes:
    html = (
        f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{STYLE}</style><body>{body}</body></html>"
    )
    return html.encode()


def index_page(skills: list[dict[str, Any]], query: str) -> bytes:
    rows = "".join(
        f"<tr><td><a href='/skills/{escape(s['name'], quote=True)}'>{escape(s['name'])}</a></td>"
        f"<td>{escape(str(s['description'] or ''))}</td><td>{escape(str(s['latest'] or '-'))}</td></tr>"
        for s in skills
    )
    body = (
        "<h1>Skills</h1><form method=get action=/><input name=q value='"
        + escape(query, quote=True)
        + "' placeholder=search><button>Search</button></form>"
        + (
            f"<table><tr><th>Skill</th><th>Description</th><th>Latest</th></tr>{rows}</table>"
            if skills
            else "<p>No skills found.</p>"
        )
    )
    return _page("Skills", body)


def skill_page(skill: dict[str, Any]) -> bytes:
    name = escape(skill["name"])
    rows = []
    for v in skill["versions"]:
        warnings = "".join(f"<li class=warn>{escape(w)}</li>" for w in v["warnings"])
        cls = " class=yanked" if v["yanked"] else ""
        label = escape(v["version"]) + (" (yanked)" if v["yanked"] else "")
        rows.append(
            f"<tr{cls}><td>{label}</td><td><code>{escape(v['sha256'][:16])}</code></td>"
            f"<td>{escape(str(v['published_at']))}</td><td><ul>{warnings}</ul></td></tr>"
        )
    tags = ", ".join(f"{escape(t)} → {escape(v)}" for t, v in skill["tags"].items())
    latest = escape(str(skill["latest"] or "none"))
    body = (
        f"<p><a href=/>All skills</a></p><h1>{name}</h1><p>{escape(str(skill['description'] or ''))}</p>"
        f"<p>Latest: <code>{latest}</code>{' · Tags: ' + tags if tags else ''}</p>"
        f"<p>Install: <code>skillreg install {name}@{latest}</code></p>"
        f"<table><tr><th>Version</th><th>sha256</th><th>Published</th><th>Warnings</th></tr>{''.join(rows)}</table>"
    )
    return _page(skill["name"], body)
