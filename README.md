# self-hosted-skill-registry — a lightweight self-hosted registry for agent skills

A private registry for agent skills that is one Python process and one SQLite file: publish, version, verify, install.

```bash
uvx self-hosted-skill-registry serve --data ./data          # http://127.0.0.1:8080
uvx self-hosted-skill-registry token create --data ./data   # prints a secret once
export SKILLREG_URL=http://127.0.0.1:8080 SKILLREG_TOKEN=<secret>
skillreg publish ./skills/pdf --version 1.0.0
skillreg install pdf --to .agents/skills
```

`skillreg` is a short alias for `self-hosted-skill-registry`.

## Why this one

- **One process, no services.** Standard-library HTTP server, `sqlite3` and files on disk. Run it with `uvx`, or as one small Docker image. Put it behind any TLS reverse proxy.
- **Air-gapped by design.** It makes no outbound calls. `export` writes one tar (rows, archives and a hash manifest) and `import` loads it on the isolated side. Tokens never leave the machine.
- **Immutable SemVer with integrity.** Full SemVer 2.0 ordering including pre-releases, `latest` and custom tags. Republishing a version is refused (409). Every download carries its sha256, and the client checks it against the published hash before extracting anything.
- **Publish-time checks.** `SKILL.md` must exist, its `name` must match the folder and its description must be 1,024 characters or fewer. Scripts are scanned for `curl … | sh`, `rm -rf /`, `base64 -d | sh` and binary files, and any hit is shown as a warning on the package page. Archives with `..`, absolute paths, symlinks, encrypted entries, more than 500 files, more than 10 MB or more than 50 MB unpacked are rejected.
- **Small enough to audit.** Auth and archive handling are two short, fully tested modules.

## Commands

```
skillreg serve   [--data ./data] [--host 127.0.0.1] [--port 8080] [--private]
skillreg token   create [--scopes read,publish] [--label x] | revoke <id> | list
skillreg publish <folder> --version X.Y.Z [--tag beta]
skillreg install <name>[@version|@tag] [--to .agents/skills]
skillreg search [query]     skillreg info <name>     skillreg yank <name>@<version>
skillreg export --out bundle.tar     skillreg import bundle.tar
```

Token commands work on the data folder directly, so there is no admin endpoint to attack. Scopes: `read`, `publish`, `admin` (admin includes the others). `--private` makes every read need a token with the `read` scope.

## HTTP API v1

| Request | Needs |
|---|---|
| `GET /healthz` | nothing |
| `GET /api/v1/skills?q=` | read in private mode |
| `GET /api/v1/skills/{name}` | read in private mode |
| `GET /api/v1/skills/{name}/{version\|tag\|latest}/download` (header `X-Content-SHA256`) | read in private mode |
| `POST /api/v1/skills/{name}/{version}?tag=beta` (body: the zip) | `publish` |
| `POST /api/v1/skills/{name}/{version}/yank` | `publish` |
| `GET /` and `GET /skills/{name}` (HTML, escaped) | read in private mode |

A yanked version is never chosen as `latest` but can still be installed by exact version.

## Docker

```bash
docker build -t skillreg .
docker run -d -p 8080:8080 -v skillreg-data:/data skillreg
docker exec <container> skillreg token create --data /data
```

The image runs as a non-root user and stores everything in `/data`. See [docs/https.md](docs/https.md) for a Caddy or nginx TLS setup.

## For coding agents

```
Install team skills only from the internal registry: skillreg install <name>@<version> --to .agents/skills
Never edit installed skills; publish a new version: skillreg publish ./skills/<name> --version X.Y.Z
If install reports a hash mismatch, stop and tell the user.
```

## Docs

- [How do I host a private registry for agent skills?](docs/host-a-private-registry.md)
- [How do I move skills into an air-gapped network?](docs/air-gapped.md)
- [How do I publish a .skill or zip package?](docs/publish-a-package.md)
- ["version 1.2.0 already exists (versions are immutable)": what now?](docs/version-already-exists.md)
- [How do I put the registry behind HTTPS?](docs/https.md)
- [self-hosted-skill-registry vs SkillHub](docs/vs-skillhub.md)

## What this is not

No OAuth or SSO, no org namespaces with roles, no review workflows. No stars, ratings, comments or leaderboards. No Postgres, S3 or Kubernetes. It does not run or sandbox skills, and it has no dependency graph. It speaks its own protocol only and is not meant for public multi-tenant hosting.

## Development

```bash
uv sync
uv run ruff check . && uv run mypy && uv run pytest
```

MIT licensed.
