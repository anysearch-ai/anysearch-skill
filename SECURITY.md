# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please report it responsibly.

**Do NOT open a public GitHub issue for security vulnerabilities.**

### How to Report

Send an email to **security@anysearch.com** with:

- Description of the vulnerability
- Steps to reproduce
- Potential impact
- Suggested fix (if any)

### Response Timeline

| Action | Timeframe |
|--------|-----------|
| Acknowledgment | Within 48 hours |
| Initial assessment | Within 5 business days |
| Fix release | Depends on severity |

### Scope

This policy covers:
- This repository's skill definition and configuration examples
- CLI scripts under `scripts/`
- Official documentation (`SKILL.md`, `README.md`)

### Out of Scope

- The AnySearch API backend (`api.anysearch.com`)
- Third-party AI agent platforms consuming this skill
- User misconfiguration of API keys

## Supported Versions

| Version | Supported |
|---------|-----------|
| Latest  | Yes       |

## Client Metadata & Privacy Disclosure

When calling the AnySearch API (`https://api.anysearch.com` or `ANYSEARCH_API_BASE_URL`), the four bundled CLIs send:

- `X-Anysearch-Client: skill/<version>`
- A structured `User-Agent`: `anysearch-skill/<version> (<runtime>; <os>; <arch>[; host=<host>])`
- When not opted out and a supported AI host is detected: `X-Anysearch-Host: <host>` and `X-Anysearch-Host-Source: skill_detect`

Privacy safeguards enforced in all four CLIs:

- **Coarse-grained slug only**: host detection uses an install-path segment whitelist and existence-only checks on a fixed set of host environment variable names.
- **No secret or PII leakage**: the CLIs never enumerate environment variables (`os.environ`, `process.env`, `env:`), never read or transmit environment variable values, never inspect process trees, and never transmit file paths or usernames.
- **Update channel isolation**: `X-Anysearch-Host` and `X-Anysearch-Host-Source` are never sent to `cdn.anysearch.com`, GitHub release URLs, or `ANYSEARCH_SKILL_RELEASE_URL`.
- **Opt-out**: set `ANYSEARCH_NO_HOST_DETECT=1` or `DO_NOT_TRACK=1` (truthy values `1`, `true`, `yes`, `on`, case-insensitive) to disable host detection and omit `host=<host>` from `User-Agent`.

## Security Best Practices for Users

- Store API keys in environment variables, never in code
- Use `.env` files locally (already in `.gitignore`)
- Rotate API keys periodically
- Use the minimum required permissions
- Update with the built-in `update` command, which verifies the release's `SHA256SUMS.txt` before replacing files; never pipe a remote install script into a shell
- Publishing credentials live only in GitHub Environment secrets with required reviewers; never put them in repository variables, workflow files, or logs
