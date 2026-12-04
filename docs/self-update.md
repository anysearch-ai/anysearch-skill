# Skill Self-Update Contract

All four bundled CLIs (`anysearch_cli.py`, `.js`, `.ps1`, `.sh`) implement the same `update` command. Keep this contract in sync when editing any of them; `scripts/test_cli.py` runs the full flow against every available runtime.

## Command surface

| Command | Behavior |
|---------|----------|
| `update --check` | Resolve the latest release, print a report, make no changes. |
| `update` | Download, verify, and install the latest release unless already current. |
| `update --json` | Same, but print one compact JSON object (also valid with `--check`). |
| `update --version X.Y.Z` | Install a pinned tag. |
| `update --force` | Reinstall even when the installed version is current. |

Exit codes:

| Code | Meaning |
|------|---------|
| `0` | Up to date, or update completed. |
| `5` | `--check` only: a newer release is available (or the server minimum is higher). |
| `1` | Check/download/verification/install failed; the installed tree is unchanged or rolled back. |

## Distribution channels

`cdn.anysearch.com` is served by the official CDN in front of an object-storage origin. The concrete bucket, region, endpoint, and distribution IDs are configured in the `cdn-production` Environment and documented in the internal runbook; they are intentionally not published here.

Object layout under `https://cdn.anysearch.com/anysearch-skill/`:

| Object | Purpose | Cache-Control |
|--------|---------|---------------|
| `latest.json` | Mutable version pointer read by `update --check` | `no-cache, max-age=0, must-revalidate` |
| `anysearch-skill-<version>.zip` | Immutable release archive | `public, max-age=31536000, immutable` |

The zip is built by `scripts/build_release.py`, not downloaded from GitHub's on-the-fly archive (those bytes are not stable). It contains one top-level `anysearch-skill-<version>/` directory and the release `SHA256SUMS.txt`.

## Version resolution

1. `ANYSEARCH_SKILL_RELEASE_URL`, when set, is authoritative. Fetch failures are errors; there is no fallback.
2. Otherwise fetch `SKILL_MANIFEST_URL` (default `https://cdn.anysearch.com/anysearch-skill/latest.json`). If the CDN is unreachable or returns an invalid manifest, fall back to GitHub.
3. GitHub fallback: request `https://github.com/<repo>/releases/latest` **without following the redirect** and parse the tag from the `Location` header (`/tag/vX.Y.Z`).
4. `ANYSEARCH_SKILL_REPO` overrides `anysearch-ai/anysearch-skill` for the fallback.
5. `--version` uses the manifest's `archive_url` when the manifest version matches; otherwise it builds the GitHub tag archive URL.

A manifest is authoritative for `version`, `archive_url`, `sha256`, and `min_supported`. `ANYSEARCH_SKILL_UPDATE_INSECURE=1` allows plain HTTP for tests; without it only HTTPS (or loopback) is accepted.

## Publishing

Build (no credentials needed):

```bash
python scripts/build_release.py --out dist --min-supported 3.0.0
```

`build_release.py` runs `generate.py --check`, stages the distribution tree, verifies `SHA256SUMS.txt`, writes a deterministic zip, verifies the zip again, and writes `dist/latest.json`.

Publish to S3:

```bash
python scripts/publish_cdn.py --dist dist
```

Upload order is part of the contract:

1. Upload the versioned zip to the S3 bucket.
2. Download and compare the stored object byte-for-byte with the local zip.
3. Only then upload `latest.json` and verify its bytes.

If zip verification fails, the script aborts before changing the mutable pointer. The release workflow additionally verifies the public CDN edge, including the zip SHA-256.

Configure CloudFront to honor the origin `Cache-Control` headers (or invalidate `latest.json` after publishing). The versioned zip is immutable; caching it for a year is safe. `latest.json` must not be cached for long, otherwise clients keep seeing the previous version.

### GitHub Actions

`.github/workflows/release-cdn.yml` runs on `release: published`, in the `cdn-production` Environment. Configure required reviewers and restrict deployment tags to `v*`. Credentials live in **Environment secrets**, never in repository variables, workflow files, or logs. The workflow can also be dispatched manually with an existing tag to seed or repair the CDN.

| Name | Kind | Purpose |
|------|------|---------|
| `AWS_PUBLISH_ROLE_ARN` | secret | AWS OIDC role (preferred; set `AWS_OIDC=true`) |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | secret | Static AWS fallback only |
| `CDN_PUBLIC_BASE_URL` | variable | `https://cdn.anysearch.com/anysearch-skill` |
| `CDN_OBJECT_PREFIX` | variable | `anysearch-skill/` |
| `CDN_MIN_SUPPORTED` | variable | optional minimum supported version written to `latest.json` |
| `AWS_S3_BUCKET`, `AWS_S3_REGION`, `AWS_S3_ENDPOINT` | variable | S3 target |
| `AWS_OIDC` | variable | `true` uses OIDC; otherwise static AWS keys |

Use a dedicated upload-only identity: `s3:PutObject` and `s3:GetObject` on the release prefix in the bucket configured by `AWS_S3_BUCKET`. Do not grant bucket-wide delete or ACL permissions. Rotate credentials on personnel changes and review the environment's deployment history. Restrict the AWS OIDC role trust policy to this repository and the `cdn-production` Environment (the exact subject is maintained in the internal runbook).

Set the secrets without putting values in shell history or chat:

```bash
gh secret set AWS_PUBLISH_ROLE_ARN --env cdn-production
# Only when AWS_OIDC is not "true":
gh secret set AWS_ACCESS_KEY_ID --env cdn-production
gh secret set AWS_SECRET_ACCESS_KEY --env cdn-production
```

Never paste an AKSK into a chat, issue, commit, repository variable, or workflow file. GitHub Environments require the configured reviewers before these secrets are released to a job.

## Verification

Before writing anything:

1. The archive must contain `SKILL.md` and `SHA256SUMS.txt`.
2. The version in the packaged `SKILL.md` must equal the resolved version.
3. Every entry in `SHA256SUMS.txt` must match the extracted file (SHA-256).
4. If the manifest provides `sha256`, the downloaded archive must match it.

After installation, the same checksum verification runs against the installed directory. Any failure restores the backup and exits non-zero.

## Installation

- Replace distribution files only. Never delete files that are absent from the archive.
- Never overwrite `.env`, `runtime.conf`, or anything under `.git/`, `.update-backup/`, `__pycache__/`, `.idea/`.
- Back up every file that will be replaced to `<skill_dir>/.update-backup/<from>-to-<to>-<timestamp>/`; keep the two most recent backups.
- Write each file through a temporary sibling and rename it into place where the platform allows it.
- Refuse to downgrade unless `--version` or `--force` is given.

## Agent behavior (SKILL.md)

- Run `update --check --json` once per session before the first search.
- On exit code 5 / `update_available: true` / `required: true`, run `update` immediately and re-read `SKILL.md` (or run `doc`). Exit code 5 is informational, not a failure.
- On HTTP 426 or `data.min_client_version` above the installed version, run `update` and retry the failed call once.
- Ignore offline check failures; never block a search on an update check.

## Testing

`scripts/test_cli.py` builds a synthetic `9.9.9` release zip, serves it over loopback, and asserts for every runtime:

- `--check` exits `5` and reports the version delta.
- `update` exits `0`, replaces `SKILL.md` and scripts, preserves `.env` / `runtime.conf`, and keeps a backup.
- A second `--check` exits `0`.
- An explicit `--version` reinstall is honored even when it equals the installed version.
- A release with a corrupted `SHA256SUMS.txt` exits non-zero and leaves the install untouched.
- The generated `SKILL_MANIFEST_URL` is present in all four CLIs.

CI also runs `build_release.py` and `publish_cdn.py --dry-run` on every push/PR, so the release tooling is exercised without credentials or network. The release workflow performs the real upload to the CDN's single S3 origin.

CI runs the suite on `ubuntu-latest`; `test_cli.py` exercises every runtime available on the runner (Python, Node.js, Bash, and PowerShell via `pwsh`).

## References

The design follows the common self-update pattern used by agent-first CLIs: content-verified release download, verify-then-swap, an explicit `--check` exit code, and agent-initiated updates. Compare: `npx skills update` (lockfile + content hash), `gh extension upgrade` (release asset + checksum), Claude Code plugin marketplaces (versioned manifest + explicit update), and `cli-update-spec` (verify-then-swap convention).
