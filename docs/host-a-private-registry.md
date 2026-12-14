# How do I host a private registry for agent skills?

```bash
uvx self-hosted-skill-registry serve --data ./data --private
```

`--private` means every read needs a token. Create tokens in the data folder:

```bash
skillreg token create --data ./data --scopes read --label laptops
skillreg token create --data ./data --scopes read,publish --label ci
```

The secret is printed once and only its hash is stored. Put the server behind a TLS reverse proxy (see [https.md](https.md)), keep `./data` on a persistent disk, and back it up: it is one SQLite file plus a `blobs/` folder.
