# self-hosted-skill-registry vs SkillHub

[iflytek/skillhub](https://github.com/iflytek/skillhub) is an enterprise registry. This one is for a small team that wants something running in minutes.

| | self-hosted-skill-registry | SkillHub |
|---|---|---|
| Runs as | One Python process and one SQLite file | Java and React app, Docker Compose or Kubernetes, object storage |
| Air-gapped | Built in: `export` and `import` | Requested in an open issue |
| Versions | Immutable SemVer 2.0 with pre-releases and tags | Versioning improvements requested |
| Integrity | sha256 on every download, verified by the client | n/a here |
| Publish checks | SKILL.md rules, script warnings, archive hardening | Scanning requested |
| Access control | Tokens with read, publish, admin scopes | Namespaces, roles, reviews, OAuth |
| Social features | None | Stars and ratings |

Use this when a small team wants a private registry on one VM, a laptop or an air-gapped box. Use SkillHub for enterprise namespaces, review workflows, OAuth, ratings and Kubernetes scale.
