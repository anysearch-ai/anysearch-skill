#!/usr/bin/env python3
"""Build the CDN release archive and latest.json manifest.

The archive is deterministic (fixed timestamps and modes) and contains a single
top-level directory named anysearch-skill-<version>/, matching the GitHub
archive layout the updater expects. The manifest is the same schema the
`update` command already understands.

Usage:
    python scripts/build_release.py --out dist
    python scripts/build_release.py --out dist --min-supported 3.0.0
    python scripts/build_release.py --out dist --json
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
CONSTANTS = SCRIPTS / "shared" / "constants.json"
SEMVER = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
ZIP_DATE = (1980, 1, 1, 0, 0, 0)

# Only files an installed skill needs at runtime, plus legal/config files.
# Maintainer tools, docs, examples, CI config, and READMEs stay out of the zip.
RUNTIME_FILES = (
    "SKILL.md",
    "SHA256SUMS.txt",
    "requirements.txt",
    ".env.example",
    "LICENSE",
    "NOTICE",
    "scripts/anysearch_cli.py",
    "scripts/anysearch_cli.js",
    "scripts/anysearch_cli.ps1",
    "scripts/anysearch_cli.sh",
    "scripts/shared/constants.json",
    "scripts/shared/doc_spec.md",
)


def fail(message):
    print(f"build_release: {message}", file=sys.stderr)
    raise SystemExit(1)


def read_version():
    content = (ROOT / "SKILL.md").read_text(encoding="utf-8-sig")
    parts = content.split("---", 2)
    if len(parts) < 3:
        fail("SKILL.md must start with YAML frontmatter")
    match = re.search(r"^version:\s*([^\s#]+)\s*(?:#.*)?$", parts[1], re.MULTILINE)
    if not match:
        fail("SKILL.md frontmatter has no version")
    version = match.group(1)
    if not re.fullmatch(SEMVER, version):
        fail(f"invalid SKILL.md version: {version}")
    return version


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_checksums(root):
    sums = root / "SHA256SUMS.txt"
    if not sums.is_file():
        fail(f"{root} has no SHA256SUMS.txt")
    verified = 0
    for line in sums.read_text(encoding="utf-8-sig").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line.strip())
        if not match:
            continue
        expected = match.group(1).lower()
        relative = match.group(2).replace("\\", "/")
        target = root / relative
        if not target.is_file():
            fail(f"missing {relative}")
        if sha256_file(target) != expected:
            fail(f"checksum mismatch for {relative}")
        verified += 1
    if not verified:
        fail("SHA256SUMS.txt has no verifiable entries")


def copy_distribution(staging_root):
    for relative in RUNTIME_FILES:
        source = ROOT / relative
        if not source.is_file():
            fail(f"missing runtime file: {relative}")
        destination = staging_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    if not (staging_root / "SKILL.md").is_file():
        fail("staging tree has no SKILL.md")


def build_zip(staging_root, zip_path):
    base = staging_root.parent
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(staging_root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(base).as_posix()
            info = zipfile.ZipInfo(relative, ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o755 if path.suffix == ".sh" else 0o644) << 16
            archive.writestr(info, path.read_bytes())


def verify_zip(zip_path, version):
    expected_root = f"anysearch-skill-{version}"
    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
        roots = sorted({name.split("/", 1)[0] for name in names if "/" in name})
        if roots != [expected_root]:
            fail(f"unexpected archive roots: {roots}")

        skill = archive.read(f"{expected_root}/SKILL.md").decode("utf-8-sig")
        parts = skill.split("---", 2)
        match = re.search(r"^version:\s*([^\s#]+)", parts[1] if len(parts) > 1 else "", re.MULTILINE)
        if not match or match.group(1) != version:
            fail("archive SKILL.md version does not match")

        sums_name = f"{expected_root}/SHA256SUMS.txt"
        if sums_name not in names:
            fail("archive has no SHA256SUMS.txt")
        verified = 0
        for line in archive.read(sums_name).decode("utf-8-sig").splitlines():
            checksum_match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line.strip())
            if not checksum_match:
                continue
            expected = checksum_match.group(1).lower()
            relative = checksum_match.group(2).replace("\\", "/")
            entry = f"{expected_root}/{relative}"
            if entry not in names:
                fail(f"archive missing {relative}")
            if sha256_bytes(archive.read(entry)) != expected:
                fail(f"archive checksum mismatch for {relative}")
            verified += 1
        if not verified:
            fail("archive SHA256SUMS.txt has no verifiable entries")

        for name in names:
            if name.endswith("/.env") or name.endswith("/runtime.conf"):
                fail(f"archive contains local state: {name}")


def main():
    parser = argparse.ArgumentParser(description="Build the AnySearch CDN release archive")
    parser.add_argument("--out", default="dist", help="Output directory (default: dist)")
    parser.add_argument("--version", help="Expected SKILL.md version (must match)")
    parser.add_argument("--base-url", help="CDN base URL (default: from constants.json)")
    parser.add_argument("--min-supported", help="Minimum supported version recorded in the manifest")
    parser.add_argument("--release-url", help="Release page recorded in the manifest")
    parser.add_argument("--json", action="store_true", help="Print the manifest JSON")
    args = parser.parse_args()

    version = read_version()
    if args.version and args.version.lstrip("vV") != version:
        fail(f"--version {args.version} does not match SKILL.md version {version}")

    constants = json.loads(CONSTANTS.read_text(encoding="utf-8"))
    default_base = str(constants["cdn_public_base_url"]).rstrip("/")
    base_url = (args.base_url or default_base).rstrip("/")
    if base_url != default_base:
        print(
            f"build_release: warning: --base-url {base_url} differs from constants.json base {default_base}",
            file=sys.stderr,
        )

    min_supported = (args.min_supported or os.environ.get("CDN_MIN_SUPPORTED", "")).strip().lstrip("vV")
    if min_supported and not re.fullmatch(SEMVER, min_supported):
        fail(f"invalid --min-supported: {min_supported}")

    release_url = args.release_url or os.environ.get("CDN_RELEASE_URL", "").strip()
    if not release_url:
        release_url = f"https://github.com/anysearch-ai/anysearch-skill/releases/tag/v{version}"

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    check = subprocess.run(
        [sys.executable, str(SCRIPTS / "generate.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if check.returncode != 0:
        fail("generated files are out of date; run python scripts/generate.py")

    zip_name = f"anysearch-skill-{version}.zip"
    zip_path = out_dir / zip_name
    with tempfile.TemporaryDirectory(prefix="anysearch-release-") as workdir:
        staging_root = Path(workdir) / f"anysearch-skill-{version}"
        staging_root.mkdir()
        copy_distribution(staging_root)
        verify_checksums(staging_root)
        build_zip(staging_root, zip_path)

    verify_zip(zip_path, version)
    digest = sha256_file(zip_path)

    manifest = {
        "version": version,
        "archive_url": f"{base_url}/{zip_name}",
        "sha256": digest,
        "release_url": release_url,
        "published_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    if min_supported:
        manifest["min_supported"] = min_supported
    manifest_path = out_dir / "latest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")

    print(f"Built {zip_path}")
    print(f"SHA256 {digest}")
    print(f"Manifest {manifest_path}")
    if args.json:
        print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
