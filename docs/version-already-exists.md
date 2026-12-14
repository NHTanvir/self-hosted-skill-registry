# "version 1.2.0 already exists (versions are immutable)": what now?

A published version can never be replaced, so everyone who installed it has exactly what the registry holds. Publish your change as a new version:

```bash
skillreg publish ./skills/pdf --version 1.2.1
```

If a version was published by mistake, `skillreg yank pdf@1.2.0` stops it from being chosen as `latest`. It stays downloadable by exact version so existing installs can still be reproduced.
