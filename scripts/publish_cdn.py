#!/usr/bin/env python3
"""Publish a built AnySearch skill release to AWS S3 for cdn.anysearch.com.

The CloudFront distribution in front of the bucket is expected to map
`/anysearch-skill/*` to the `anysearch-skill/` prefix in the bucket.

Credentials are read from environment variables only (normally GitHub
Environment secrets or an AWS OIDC session); they are never written to disk or
printed.

Required:
    CDN_PUBLIC_BASE_URL   default https://cdn.anysearch.com/anysearch-skill
    CDN_OBJECT_PREFIX     default anysearch-skill/
    AWS_S3_BUCKET, AWS_S3_REGION (required), AWS_S3_ENDPOINT (optional)
    AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY, or an OIDC session

Usage:
    python scripts/publish_cdn.py --dist dist
    python scripts/publish_cdn.py --dist dist --dry-run
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

DEFAULT_PUBLIC_BASE = "https://cdn.anysearch.com/anysearch-skill"
DEFAULT_PREFIX = "anysearch-skill/"
ZIP_CACHE_CONTROL = "public, max-age=31536000, immutable"
JSON_CACHE_CONTROL = "no-cache, max-age=0, must-revalidate"
JSON_CONTENT_TYPE = "application/json; charset=utf-8"


def config(name, default="", required=False):
    value = (os.environ.get(name) or default).strip()
    if required and not value:
        fail(f"missing required environment variable {name}")
    return value


def scrub(message):
    text = str(message)
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        value = os.environ.get(name)
        if value:
            text = text.replace(value, "[REDACTED]")
    return text


def fail(message):
    print(f"publish_cdn: {scrub(message)}", file=sys.stderr)
    raise SystemExit(1)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def retry(label, action, verify, attempts=3):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            action()
            if not verify():
                raise RuntimeError(f"verification failed for {label}")
            print(f"OK {label}")
            return
        except Exception as error:  # provider errors are reported and retried
            last = error
            print(f"retry {attempt}/{attempts} {label}: {scrub(error)}", file=sys.stderr)
            time.sleep(2 * attempt)
    fail(f"{label} failed after {attempts} attempts: {last}")


class S3Target:
    name = "s3"

    def __init__(self):
        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            fail("boto3 is required for the S3 backend (pip install -r requirements-release.txt)")
        self.bucket = config("AWS_S3_BUCKET", required=True)
        self.prefix = config("CDN_OBJECT_PREFIX", DEFAULT_PREFIX).strip("/")
        endpoint = config("AWS_S3_ENDPOINT")
        if endpoint and "://" not in endpoint:
            endpoint = f"https://{endpoint}"
        self.client = boto3.client(
            "s3",
            region_name=config("AWS_S3_REGION", required=True),
            endpoint_url=endpoint or None,
            config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
        )

    def key(self, name):
        return f"{self.prefix}/{name}" if self.prefix else name

    def put(self, name, data, content_type, cache_control):
        self.client.put_object(
            Bucket=self.bucket,
            Key=self.key(name),
            Body=data,
            ContentType=content_type,
            CacheControl=cache_control,
        )

    def get(self, name):
        return self.client.get_object(Bucket=self.bucket, Key=self.key(name))["Body"].read()


def load_release(dist):
    manifest_path = dist / "latest.json"
    if not manifest_path.is_file():
        fail(f"missing {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    version = str(manifest.get("version") or "").strip().lstrip("vV")
    if not version:
        fail("latest.json has no version")
    zip_path = dist / f"anysearch-skill-{version}.zip"
    if not zip_path.is_file():
        fail(f"missing {zip_path}")
    zip_bytes = zip_path.read_bytes()
    if sha256_bytes(zip_bytes) != str(manifest.get("sha256") or "").lower():
        fail("latest.json sha256 does not match the zip")

    base_url = config("CDN_PUBLIC_BASE_URL", DEFAULT_PUBLIC_BASE).rstrip("/")
    expected_url = f"{base_url}/{zip_path.name}"
    if manifest.get("archive_url") != expected_url:
        fail(
            f"latest.json archive_url {manifest.get('archive_url')!r} "
            f"does not match {expected_url!r}"
        )
    return manifest, zip_path.name, zip_bytes, manifest_path.read_bytes(), base_url


def main():
    parser = argparse.ArgumentParser(description="Publish the AnySearch skill release to AWS S3")
    parser.add_argument("--dist", default="dist", help="Directory containing latest.json and the zip")
    parser.add_argument("--dry-run", action="store_true", help="Print planned uploads without credentials or network")
    args = parser.parse_args()

    dist = Path(args.dist).resolve()
    manifest, zip_name, zip_bytes, latest_bytes, base_url = load_release(dist)
    prefix = config("CDN_OBJECT_PREFIX", DEFAULT_PREFIX).strip("/")
    key_prefix = f"{prefix}/" if prefix else ""

    print(f"Release v{manifest['version']}: {zip_name} ({len(zip_bytes)} bytes, sha256 {manifest['sha256']})")
    print(f"Manifest: {base_url}/latest.json")

    if args.dry_run:
        print(f"[dry-run] s3: {key_prefix}{zip_name} -> {base_url}/{zip_name}")
        print(f"[dry-run] s3: {key_prefix}latest.json -> {base_url}/latest.json")
        return

    target = S3Target()

    # Versioned zip first; publish the mutable pointer only after it verifies.
    retry(
        f"{target.name} {key_prefix}{zip_name}",
        lambda: target.put(zip_name, zip_bytes, "application/zip", ZIP_CACHE_CONTROL),
        lambda: target.get(zip_name) == zip_bytes,
    )
    retry(
        f"{target.name} {key_prefix}latest.json",
        lambda: target.put("latest.json", latest_bytes, JSON_CONTENT_TYPE, JSON_CACHE_CONTROL),
        lambda: target.get("latest.json") == latest_bytes,
    )

    print(f"Published v{manifest['version']} to {target.name}")
    print(f"Download: {base_url}/{zip_name}")
    print(f"Manifest: {base_url}/latest.json")


if __name__ == "__main__":
    main()
