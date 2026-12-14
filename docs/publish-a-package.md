# How do I publish a .skill or zip package?

Point `publish` at the skill folder. The client zips it for you, under one folder named after the skill:

```bash
skillreg publish ./skills/pdf --version 1.0.0 --tag stable
```

Or upload a zip yourself. A `.skill` file is a zip. It must contain exactly one top-level folder named like the skill, with `SKILL.md` inside:

```bash
curl -X POST -H "Authorization: Bearer $SKILLREG_TOKEN" --data-binary @pdf.skill \
  "$SKILLREG_URL/api/v1/skills/pdf/1.0.0"
```

The version must be SemVer (`1.0.0`, `1.0.0-beta.1`). `SKILL.md` needs a `name` equal to the folder and a `description` of at most 1,024 characters.
