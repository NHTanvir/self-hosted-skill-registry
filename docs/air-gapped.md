# How do I move skills into an air-gapped network?

The registry never connects out, so you move a file.

On the connected side:

```bash
skillreg export --data ./data --out skills-2026-12.tar
```

Carry the tar across, then on the isolated side:

```bash
skillreg import skills-2026-12.tar --data ./data
```

The tar holds the package rows and every archive plus a manifest. Import checks each archive against its sha256 and refuses a version that already exists with different content. Tokens and the audit log are not exported.
