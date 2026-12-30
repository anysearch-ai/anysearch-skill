#!/usr/bin/env python3
"""Cross-runtime contract tests against a local HTTP stub."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from io import BytesIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
CLI_SCRIPTS = ("anysearch_cli.py", "anysearch_cli.js", "anysearch_cli.ps1", "anysearch_cli.sh")


def load_expected_client_header():
    content = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = content.split("---", 2)[1]
    version = re.search(r"^version:\s*([^\s#]+)", frontmatter, re.MULTILINE)
    if version is None:
        raise RuntimeError("SKILL.md frontmatter has no version")
    return f"skill/{version.group(1)}"


EXPECTED_CLIENT_HEADER = load_expected_client_header()

# The update tests serve a synthetic release whose version is far ahead of the
# checkout, so every runtime follows the same download/verify/install path.
FAKE_RELEASE_VERSION = "9.9.9"


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = []
        self.active_searches = 0
        self.max_active_searches = 0
        self.release_zip = b""
        self.release_manifest = {}

    def reset(self):
        with self.lock:
            self.requests.clear()
            self.active_searches = 0
            self.max_active_searches = 0


STATE = State()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def send_json(self, status, body):
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def send_bytes(self, status, body, content_type="application/octet-stream"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def record(self, body=None):
        parsed = urlparse(self.path)
        item = {
            "method": self.command,
            "path": parsed.path,
            "query": parse_qs(parsed.query),
            "body": body,
            "client": self.headers.get("X-Anysearch-Client"),
            "user_agent": self.headers.get("User-Agent"),
            "agent": self.headers.get("X-Anysearch-Agent"),
            "authorization": self.headers.get("Authorization"),
        }
        with STATE.lock:
            STATE.requests.append(item)
        return parsed

    def do_GET(self):
        parsed = self.record()
        if parsed.path == "/update/redirect-manifest.json":
            self.send_response(302)
            self.send_header("Location", "http://192.0.2.1:9/evil-manifest.json")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if parsed.path == "/update/redirect-archive.zip":
            self.send_response(302)
            self.send_header("Location", "http://192.0.2.1:9/evil-archive.zip")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if parsed.path == "/update/manifest.json":
            self.send_json(200, STATE.release_manifest)
            return
        if parsed.path == "/update/release.zip":
            self.send_bytes(200, STATE.release_zip, "application/zip")
            return
        if parsed.path != "/v1/sub-domains":
            self.send_json(404, {"code": -1, "message": "not found", "request_id": "req-404"})
            return
        domains = parse_qs(parsed.query).get("domain", [])
        self.send_json(
            200,
            {
                "code": 0,
                "message": "success",
                "request_id": "req-domains",
                "data": {
                    "domains": [
                        {
                            "domain": domain,
                            "sub_domains": [
                                {
                                    "sub_domain": f"{domain}.demo",
                                    "description": f"{domain} demo",
                                    "params": {
                                        "symbol": {
                                            "required": True,
                                            "sort_order": 1,
                                            "description": "Ticker symbol",
                                        }
                                    },
                                }
                            ],
                        }
                        for domain in domains
                    ]
                },
            },
        )

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            body = None
        parsed = self.record(body)
        if parsed.path == "/v1/extract":
            self.send_json(
                200,
                {
                    "code": 0,
                    "message": "success",
                    "request_id": "req-extract",
                    "data": {
                        "url": body.get("url", ""),
                        "title": "Example",
                        "content": "page body",
                    },
                },
            )
            return
        if parsed.path != "/v1/search":
            self.send_json(404, {"code": -1, "message": "not found", "request_id": "req-404"})
            return

        query = body.get("query", "") if isinstance(body, dict) else ""
        with STATE.lock:
            STATE.active_searches += 1
            STATE.max_active_searches = max(STATE.max_active_searches, STATE.active_searches)
        try:
            time.sleep({"slow": 0.25, "fail": 0.1, "drop": 0.05, "fast": 0.02}.get(query, 0.01))
            if query == "drop":
                self.close_connection = True
                return
            if query == "outdated":
                self.send_json(
                    426,
                    {
                        "code": -1,
                        "message": "client version too old",
                        "request_id": "req-outdated",
                        "data": {"min_client_version": "99.0.0"},
                    },
                )
            elif query == "fail":
                self.send_json(429, {"code": -1, "message": "rate limited", "request_id": "req-fail"})
            elif query == "bad-format":
                self.send_json(
                    200,
                    {
                        "code": 0,
                        "message": "success",
                        "request_id": "req-bad-format",
                        "data": {"results": True, "metadata": {}},
                    },
                )
            else:
                self.send_json(
                    200,
                    {
                        "code": 0,
                        "message": "success",
                        "request_id": f"req-{query}",
                        "data": {
                            "results": [
                                {
                                    "title": f"Result {query}",
                                    "url": f"https://example.com/{query}",
                                    "published_at": " Unknown " if query == "unknown-date" else "2025-03-14T09:30:00Z",
                                    "content": f"Content {query}",
                                }
                            ],
                            "metadata": {"total_results": 1, "search_time_ms": 7},
                        },
                    },
                )
        finally:
            with STATE.lock:
                STATE.active_searches -= 1


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def _find_bash():
    shell = shutil.which("bash")
    if os.name == "nt" and (not shell or "system32\\bash.exe" in shell.lower()):
        git_exe = shutil.which("git")
        candidates = []
        if git_exe:
            candidates.append(Path(git_exe).resolve().parent.parent / "bin" / "bash.exe")
        candidates.append(Path(r"C:\Program Files\Git\bin\bash.exe"))
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return shell


def runtimes(selected, scripts_dir=SCRIPTS):
    found = {
        "python": [sys.executable, str(scripts_dir / "anysearch_cli.py")],
    }
    if shutil.which("node"):
        found["node"] = ["node", str(scripts_dir / "anysearch_cli.js")]
    shell = _find_bash()
    has_curl = bool(shutil.which("curl"))
    if not has_curl and os.name == "nt" and shell:
        git_root = Path(shell).resolve().parent.parent
        has_curl = (
            (git_root / "mingw64" / "bin" / "curl.exe").is_file()
            or (git_root / "usr" / "bin" / "curl.exe").is_file()
        )
    if shell and shutil.which("jq") and has_curl:
        found["bash"] = [shell, str(scripts_dir / "anysearch_cli.sh")]
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell:
        found["powershell"] = [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scripts_dir / "anysearch_cli.ps1")]
    if selected:
        wanted = set(selected.split(","))
        found = {name: command for name, command in found.items() if name in wanted}
    return found


def run(command, args, base_url, extra_env=None, cwd=ROOT):
    env = os.environ.copy()
    env["ANYSEARCH_API_BASE_URL"] = base_url
    env.pop("ANYSEARCH_API_KEY", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        command + args,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )


def require(condition, message, result=None):
    if condition:
        return
    detail = ""
    if result is not None:
        detail = f"\nrc={result.returncode}\nstdout={result.stdout}\nstderr={result.stderr}"
    raise AssertionError(message + detail)


def test_manifest_default():
    """The CDN manifest URL must be shared by all four generated CLIs."""
    constants = json.loads((SCRIPTS / "shared" / "constants.json").read_text(encoding="utf-8"))
    url = constants.get("skill_manifest_url", "")
    require(url.startswith("https://"), "constants.json skill_manifest_url must be https")
    for name in CLI_SCRIPTS:
        content = (SCRIPTS / name).read_text(encoding="utf-8")
        require(url in content, f"{name}: SKILL_MANIFEST_URL was not generated")


def copy_skill(destination):
    """Copy the checkout to a throwaway skill directory for update tests."""
    ignore = shutil.ignore_patterns(".git", "__pycache__", ".update-backup", ".omo", ".codegraph", "_codegraph")
    shutil.copytree(ROOT, destination, ignore=ignore)
    (destination / ".env").write_text("ANYSEARCH_API_KEY=keep_me\n", encoding="utf-8")
    (destination / "runtime.conf").write_text("Runtime: Sentinel\nCommand: sentinel\n", encoding="utf-8")


def build_release_zip(destination, version, corrupt=False, extra_entries=None, symlink_entries=None):
    """Build a GitHub-shaped release archive whose SHA256SUMS matches its scripts."""
    prefix = f"anysearch-skill-{version}"
    current_version = EXPECTED_CLIENT_HEADER.split("/", 1)[1]
    entries = {}

    skill_md = (ROOT / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    skill_md = re.sub(r"^version:\s*\S+", f"version: {version}", skill_md, count=1, flags=re.MULTILINE)
    entries[f"{prefix}/SKILL.md"] = skill_md.encode("utf-8")

    sums = []
    for name in CLI_SCRIPTS:
        content = (SCRIPTS / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        content = content.replace(f'"skill/{current_version}"', f'"skill/{version}"')
        data = content.encode("utf-8")
        entries[f"{prefix}/scripts/{name}"] = data
        digest = hashlib.sha256(data).hexdigest()
        if corrupt and name == "anysearch_cli.py":
            digest = "0" * 64
        sums.append(f"{digest}  scripts/{name}")

    for name in ("constants.json", "doc_spec.md"):
        entries[f"{prefix}/scripts/shared/{name}"] = (SCRIPTS / "shared" / name).read_bytes()

    entries[f"{prefix}/SHA256SUMS.txt"] = ("\n".join(sums) + "\n").encode("utf-8")
    entries[f"{prefix}/.env"] = b"ANYSEARCH_API_KEY=from_release\n"
    entries[f"{prefix}/install.sh"] = b"#!/bin/sh\nexit 1\n"
    if extra_entries:
        entries.update(extra_entries)

    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            archive.writestr(name, entries[name])
        for name, target in (symlink_entries or {}).items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            archive.writestr(info, target)


def test_update(name, base_url, work_root):
    """Exercise update --check and update against a synthetic release."""
    base_version = EXPECTED_CLIENT_HEADER.split("/", 1)[1]
    skill_dir = work_root / f"{name}-update" / "secretalice" / ".claude" / "skills" / "anysearch"
    copy_skill(skill_dir)

    release_zip = work_root / f"{name}-release.zip"
    build_release_zip(release_zip, FAKE_RELEASE_VERSION)
    STATE.release_zip = release_zip.read_bytes()
    STATE.release_manifest = {
        "version": FAKE_RELEASE_VERSION,
        "archive_url": f"{base_url}/update/release.zip",
        "min_supported": "8.0.0",
        "release_url": "https://example.com/releases/9.9.9",
    }
    STATE.reset()
    env = {
        "ANYSEARCH_SKILL_RELEASE_URL": f"{base_url}/update/manifest.json",
        "ANYSEARCH_SKILL_UPDATE_INSECURE": "1",
    }

    update_command = runtimes(name, skill_dir / "scripts")[name]

    result = run(update_command, ["update", "--check", "--json"], base_url, env, skill_dir)
    require(result.returncode == 5, f"{name}: update --check should exit 5 when outdated", result)
    payload = json.loads(result.stdout.strip())
    require(
        payload["installed"] == base_version and payload["latest"] == FAKE_RELEASE_VERSION,
        f"{name}: update --check reported the wrong versions",
        result,
    )
    require(payload["update_available"] is True, f"{name}: update --check did not report an available update", result)
    require(payload["required"] is True, f"{name}: update --check ignored min_supported", result)

    result = run(update_command, ["update", "--json"], base_url, env, skill_dir)
    require(result.returncode == 0, f"{name}: update failed", result)
    payload = json.loads(result.stdout.strip())
    require(payload.get("updated") is True and payload.get("to") == FAKE_RELEASE_VERSION, f"{name}: update JSON is wrong", result)
    require(
        (skill_dir / "SKILL.md").read_text(encoding="utf-8").count(f"version: {FAKE_RELEASE_VERSION}") == 1,
        f"{name}: SKILL.md was not updated",
        result,
    )
    require(
        (skill_dir / ".env").read_text(encoding="utf-8") == "ANYSEARCH_API_KEY=keep_me\n",
        f"{name}: update overwrote .env",
        result,
    )
    require(
        (skill_dir / "runtime.conf").read_text(encoding="utf-8").startswith("Runtime: Sentinel"),
        f"{name}: update overwrote runtime.conf",
        result,
    )
    backups = list((skill_dir / ".update-backup").iterdir())
    require(
        len(backups) == 1 and (backups[0] / "SKILL.md").is_file(),
        f"{name}: update did not keep a rollback backup",
        result,
    )
    require(
        (skill_dir / "scripts" / "anysearch_cli.py").read_text(encoding="utf-8").count(f'"skill/{FAKE_RELEASE_VERSION}"') == 1,
        f"{name}: CLI scripts were not replaced",
        result,
    )
    require(
        not (skill_dir / "install.sh").exists(),
        f"{name}: an unexpected release file was installed",
        result,
    )

    result = run(update_command, ["update", "--check", "--json"], base_url, env, skill_dir)
    require(result.returncode == 0, f"{name}: update --check should exit 0 when current", result)
    payload = json.loads(result.stdout.strip())
    require(payload["update_available"] is False, f"{name}: updated skill still reports an update", result)

    # An explicit --version must be honored even when it equals the installed version.
    result = run(update_command, ["update", "--version", FAKE_RELEASE_VERSION, "--json"], base_url, env, skill_dir)
    require(result.returncode == 0, f"{name}: pinned update failed", result)
    payload = json.loads(result.stdout.strip())
    require(payload.get("updated") is True, f"{name}: pinned update was skipped as up to date", result)
    require(
        len(list((skill_dir / ".update-backup").iterdir())) == 2,
        f"{name}: pinned reinstall did not create a second backup",
        result,
    )

    # A release whose SHA256SUMS does not match must never be installed.
    corrupt_dir = work_root / f"{name}-corrupt" / ".claude" / "skills" / "anysearch"
    copy_skill(corrupt_dir)
    corrupt_zip = work_root / f"{name}-corrupt.zip"
    build_release_zip(corrupt_zip, FAKE_RELEASE_VERSION, corrupt=True)
    STATE.release_zip = corrupt_zip.read_bytes()
    corrupt_command = runtimes(name, corrupt_dir / "scripts")[name]
    before_digest = hashlib.sha256((corrupt_dir / "scripts" / "anysearch_cli.py").read_bytes()).hexdigest()
    result = run(corrupt_command, ["update", "--json"], base_url, env, corrupt_dir)
    require(result.returncode != 0, f"{name}: corrupt release was installed", result)
    require(
        f"version: {base_version}" in (corrupt_dir / "SKILL.md").read_text(encoding="utf-8"),
        f"{name}: corrupt release modified SKILL.md",
        result,
    )
    after_digest = hashlib.sha256((corrupt_dir / "scripts" / "anysearch_cli.py").read_bytes()).hexdigest()
    require(before_digest == after_digest, f"{name}: corrupt release modified the CLI scripts", result)
    require(
        not (corrupt_dir / ".update-backup").exists(),
        f"{name}: corrupt release started a backup/install",
        result,
    )
    payload = json.loads(result.stdout.strip())
    require(payload.get("ok") is False, f"{name}: corrupt release did not return ok=false", result)

    update_requests = [r for r in STATE.requests if r["path"].startswith("/update/")]
    require(len(update_requests) >= 4, f"{name}: expected update requests to be recorded")
    require(
        all(r["agent"] is None for r in update_requests),
        f"{name}: update requests leaked X-Anysearch-Agent headers: {update_requests}",
    )
    require(
        "secretalice" not in json.dumps(update_requests),
        f"{name}: update requests leaked local path username: {update_requests}",
    )
    require(
        all("host=" not in (r["user_agent"] or "") and "claude" not in (r["user_agent"] or "") for r in update_requests),
        f"{name}: update requests leaked agent in User-Agent: {update_requests}",
    )


def build_tar_polyglot(valid_zip_bytes=b""):
    """Build a TAR containing traversal/symlink entries with trailing ZIP EOCD or full ZIP."""
    buf = BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as archive:
        payload = b"pwned"
        escape_info = tarfile.TarInfo("../polyglot_escape.txt")
        escape_info.size = len(payload)
        archive.addfile(escape_info, BytesIO(payload))
        link_info = tarfile.TarInfo("polyglot_link")
        link_info.type = tarfile.SYMTYPE
        link_info.linkname = "../evil"
        archive.addfile(link_info)
    suffix = valid_zip_bytes if valid_zip_bytes else (b"PK\x05\x06" + b"\x00" * 18)
    return buf.getvalue() + suffix


def test_update_rejects_unsafe(name, base_url, work_root):
    """Traversal, symlinks, empty ZIPs, and TAR+ZIP polyglots must be rejected."""
    valid_zip = work_root / f"{name}-polyglot-base.zip"
    build_release_zip(valid_zip, FAKE_RELEASE_VERSION)
    valid_zip_bytes = valid_zip.read_bytes()

    cases = (
        "traversal",
        "symlink",
        "dir-traversal",
        "dir-symlink",
        "drive-relative",
        "backslash-traversal",
        "empty-zip",
        "tar-empty-eocd-polyglot",
        "tar-full-zip-polyglot",
    )
    for kind in cases:
        skill_dir = work_root / f"{name}-unsafe-{kind}" / "pkg"
        copy_skill(skill_dir)
        release_zip = work_root / f"{name}-unsafe-{kind}.zip"
        if kind == "traversal":
            build_release_zip(release_zip, FAKE_RELEASE_VERSION, extra_entries={"../evil.txt": b"escaped"})
        elif kind == "symlink":
            build_release_zip(
                release_zip,
                FAKE_RELEASE_VERSION,
                symlink_entries={f"anysearch-skill-{FAKE_RELEASE_VERSION}/scripts/link": "../../evil"},
            )
        elif kind == "dir-traversal":
            build_release_zip(release_zip, FAKE_RELEASE_VERSION)
            with zipfile.ZipFile(release_zip, "a") as archive:
                info = zipfile.ZipInfo("../evil_dir/")
                info.create_system = 3
                info.external_attr = 0o040755 << 16
                archive.writestr(info, b"")
        elif kind == "dir-symlink":
            build_release_zip(
                release_zip,
                FAKE_RELEASE_VERSION,
                symlink_entries={f"anysearch-skill-{FAKE_RELEASE_VERSION}/evil_dir_link/": "../../evil_dir"},
            )
        elif kind == "drive-relative":
            build_release_zip(release_zip, FAKE_RELEASE_VERSION, extra_entries={"C:evil.txt": b"drive"})
        elif kind == "backslash-traversal":
            build_release_zip(release_zip, FAKE_RELEASE_VERSION, extra_entries={r"..\evil_bs.txt": b"bs"})
        elif kind == "empty-zip":
            release_zip.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
        elif kind == "tar-empty-eocd-polyglot":
            release_zip.write_bytes(build_tar_polyglot())
        elif kind == "tar-full-zip-polyglot":
            release_zip.write_bytes(build_tar_polyglot(valid_zip_bytes))
        STATE.reset()
        STATE.release_zip = release_zip.read_bytes()
        STATE.release_manifest = {
            "version": FAKE_RELEASE_VERSION,
            "archive_url": f"{base_url}/update/release.zip",
            "min_supported": "8.0.0",
            "release_url": "https://example.com/releases/9.9.9",
        }
        env = {
            "ANYSEARCH_SKILL_RELEASE_URL": f"{base_url}/update/manifest.json",
            "ANYSEARCH_SKILL_UPDATE_INSECURE": "1",
        }
        command = runtimes(name, skill_dir / "scripts")[name]
        result = run(command, ["update", "--json"], base_url, env, skill_dir)
        require(result.returncode != 0, f"{name}: {kind} archive was accepted", result)
        require(
            not (skill_dir / "scripts" / "link").exists(),
            f"{name}: symlink entry was installed",
            result,
        )
        require(
            not (skill_dir.parent / "polyglot_escape.txt").exists()
            and not (skill_dir.parent / "evil_dir").exists()
            and not (skill_dir.parent / "evil.txt").exists(),
            f"{name}: {kind} escaped destination directory",
            result,
        )


def test_update_rejects_http_downgrade(name, base_url, work_root):
    """302 redirects to non-loopback plain HTTP must be rejected on every hop."""
    for kind, manifest_path, archive_path in (
        ("manifest-downgrade", "/update/redirect-manifest.json", "/update/release.zip"),
        ("archive-downgrade", "/update/manifest.json", "/update/redirect-archive.zip"),
    ):
        skill_dir = work_root / f"{name}-{kind}"
        copy_skill(skill_dir)
        STATE.reset()
        STATE.release_manifest = {
            "version": FAKE_RELEASE_VERSION,
            "archive_url": f"{base_url}{archive_path}",
            "min_supported": "8.0.0",
            "release_url": "https://example.com/releases/9.9.9",
        }
        env = {"ANYSEARCH_SKILL_RELEASE_URL": f"{base_url}{manifest_path}"}
        env_clean = {"ANYSEARCH_SKILL_UPDATE_INSECURE": "0", **env}
        command = runtimes(name, skill_dir / "scripts")[name]
        result = run(command, ["update", "--json"], base_url, env_clean, skill_dir)
        require(result.returncode != 0, f"{name}: {kind} was not rejected", result)
        combined = (result.stdout + "\n" + result.stderr).lower()
        require("non-https" in combined, f"{name}: {kind} did not report non-HTTPS refusal", result)


def test_bash_no_python_busybox_unzip_fail_closed(base_url, work_root):
    """When Python is absent and unzip -Z fails (BusyBox), Bash must fail closed."""
    skill_dir = work_root / "bash-busybox-fail-closed"
    copy_skill(skill_dir)
    release_zip = work_root / "bash-busybox-release.zip"
    build_release_zip(release_zip, FAKE_RELEASE_VERSION)
    STATE.reset()
    STATE.release_zip = release_zip.read_bytes()
    STATE.release_manifest = {
        "version": FAKE_RELEASE_VERSION,
        "archive_url": f"{base_url}/update/release.zip",
        "min_supported": "8.0.0",
        "release_url": "https://example.com/releases/9.9.9",
    }

    shim_dir = work_root / "bash-shims"
    shim_dir.mkdir(parents=True, exist_ok=True)
    for py_name in ("python3", "python"):
        shim = shim_dir / py_name
        shim.write_text("#!/bin/sh\nexit 127\n", encoding="utf-8", newline="\n")
        os.chmod(shim, 0o755)
    unzip_shim = shim_dir / "unzip"
    unzip_shim.write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "-tqq" ]; then exit 0; fi\n'
        'if [ "$1" = "-Z" ]; then exit 1; fi\n'
        'exit 1\n',
        encoding="utf-8",
        newline="\n",
    )
    os.chmod(unzip_shim, 0o755)

    bash_exe = runtimes("bash", skill_dir / "scripts")["bash"][0]
    shim_path = str(shim_dir)
    if bash_exe and os.name == "nt":
        conv = subprocess.run([bash_exe, "-c", 'cygpath -u "$1"', "_", str(shim_dir)], capture_output=True, text=True)
        if conv.returncode == 0 and conv.stdout.strip():
            shim_path = conv.stdout.strip()
    env = {
        "ANYSEARCH_SKILL_RELEASE_URL": f"{base_url}/update/manifest.json",
        "ANYSEARCH_SKILL_UPDATE_INSECURE": "1",
    }
    cli_path = str(skill_dir / "scripts" / "anysearch_cli.sh")
    if bash_exe and os.name == "nt":
        conv_cli = subprocess.run([bash_exe, "-c", 'cygpath -u "$1"', "_", cli_path], capture_output=True, text=True)
        if conv_cli.returncode == 0 and conv_cli.stdout.strip():
            cli_path = conv_cli.stdout.strip()
    wrapped_command = [
        bash_exe,
        "-c",
        'PATH="$1:$PATH" export PATH; exec "$BASH" "$2" update --json',
        "_",
        shim_path,
        cli_path,
    ]
    result = run(wrapped_command, [], base_url, env, skill_dir)
    require(result.returncode != 0, "bash: BusyBox unzip -Z failure was not fail-closed", result)
    payload = json.loads(result.stdout.strip())
    require(payload.get("ok") is False, "bash: BusyBox failure did not return ok=false", result)
    require("fail-closed" in result.stderr.lower(), "bash: BusyBox failure missing fail-closed message", result)


def test_crlf_self_heal_and_build_release(work_root):
    """generate.py must detect CRLF drift, heal back to LF, and let build_release.py pass."""
    repo_copy = work_root / "crlf-repo"
    copy_skill(repo_copy)
    targets = (
        "scripts/anysearch_cli.py",
        "scripts/anysearch_cli.js",
        "scripts/anysearch_cli.ps1",
        "scripts/anysearch_cli.sh",
        "SHA256SUMS.txt",
        "README.md",
        "README_zh.md",
    )
    for rel in targets:
        p = repo_copy / rel
        lf_text = p.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        p.write_bytes(lf_text.replace(b"\n", b"\r\n"))

    check_dirty = subprocess.run(
        [sys.executable, str(repo_copy / "scripts" / "generate.py"), "--check"],
        cwd=repo_copy,
        capture_output=True,
        text=True,
        timeout=30,
    )
    require(
        check_dirty.returncode != 0 and "CHANGED:" in check_dirty.stdout,
        "generate.py --check failed to detect CRLF drift",
        check_dirty,
    )

    heal = subprocess.run(
        [sys.executable, str(repo_copy / "scripts" / "generate.py")],
        cwd=repo_copy,
        capture_output=True,
        text=True,
        timeout=30,
    )
    require(heal.returncode == 0, "generate.py failed to heal CRLF files", heal)
    for rel in targets:
        require(b"\r" not in (repo_copy / rel).read_bytes(), f"{rel} still contains CR after generate.py")

    check_clean = subprocess.run(
        [sys.executable, str(repo_copy / "scripts" / "generate.py"), "--check"],
        cwd=repo_copy,
        capture_output=True,
        text=True,
        timeout=30,
    )
    require(check_clean.returncode == 0, "generate.py --check failed after LF heal", check_clean)

    dist_dir = work_root / "crlf-dist"
    build = subprocess.run(
        [sys.executable, str(repo_copy / "scripts" / "build_release.py"), "--out", str(dist_dir)],
        cwd=repo_copy,
        capture_output=True,
        text=True,
        timeout=30,
    )
    require(build.returncode == 0, "build_release.py failed after LF heal", build)


def test_publish_retry():
    """publish_cdn retry must fail when verify() returns False."""
    import publish_cdn

    original_sleep = publish_cdn.time.sleep
    publish_cdn.time.sleep = lambda _seconds: None
    try:
        try:
            publish_cdn.retry("verify-check", lambda: None, lambda: False, attempts=1)
        except SystemExit as error:
            require(error.code == 1, "publish retry returned the wrong exit code")
        else:
            raise AssertionError("publish retry accepted a failed verification")
    finally:
        publish_cdn.time.sleep = original_sleep


def create_dir_link(link_path, target_path):
    """Create a directory symlink, falling back to a Windows junction when unprivileged."""
    link_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(str(target_path), str(link_path), target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
            check=True,
            capture_output=True,
            text=True,
        )


def remove_dir_link(link_path):
    """Remove a directory symlink or Windows junction without deleting its target."""
    if os.name == "nt":
        if link_path.exists() or link_path.is_symlink():
            subprocess.run(["cmd", "/c", "rmdir", str(link_path)], check=False, capture_output=True)
    elif link_path.is_symlink():
        link_path.unlink()


def _ua_regex(runtime_name):
    version = re.escape(EXPECTED_CLIENT_HEADER.split("/", 1)[1])
    runtime_patterns = {
        "python": rf"python/{sys.version_info.major}\.{sys.version_info.minor}",
        "node": r"node/\d+",
        "powershell": r"pwsh/\d+\.\d+",
        "bash": r"bash/\d+\.\d+",
    }
    runtime_re = runtime_patterns[runtime_name]
    return re.compile(rf"^anysearch-skill/{version} \({runtime_re}; (linux|darwin|windows|other); (amd64|arm64|x86|[a-z0-9_]+)\)$")


def test_client_metadata_and_ua(name, command, base_url, work_root):
    # 1. Clean environment: structured User-Agent across all 3 endpoints, no agent header.
    for cli_args, expected_path in (
        (["search", "ua-check"], "/v1/search"),
        (["get_sub_domains", "--domain", "finance"], "/v1/sub-domains"),
        (["extract", "https://example.com/article"], "/v1/extract"),
    ):
        STATE.reset()
        result = run(command, cli_args, base_url)
        require(result.returncode == 0, f"{name}: {cli_args[0]} failed in UA check", result)
        req = STATE.requests[-1]
        require(req["path"] == expected_path, f"{name}: unexpected path {req['path']}")
        require(
            bool(_ua_regex(name).match(req["user_agent"] or "")),
            f"{name}: unexpected clean User-Agent {req['user_agent']!r}",
        )
        require(
            req["agent"] is None,
            f"{name}: unexpected agent header in clean env: {req['agent']!r}",
        )

    # 2. Client agent metadata resolution (including shared /.agents/skills/ returning empty).
    claude_dir = work_root / f"{name}-paths" / "secretalice" / ".claude" / "skills" / "anysearch"
    copy_skill(claude_dir)
    claude_cmd = runtimes(name, claude_dir / "scripts")[name]
    STATE.reset()
    result = run(claude_cmd, ["search", "path-claude"], base_url, cwd=claude_dir)
    require(result.returncode == 0, f"{name}: claude path check failed", result)
    req = STATE.requests[-1]
    require(req["agent"] == "claude-code", f"{name}: claude path mismatch: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: claude path UA mismatch: {req['user_agent']!r}")
    require("secretalice" not in json.dumps(req), f"{name}: leaked local path username: {req}")

    opencode_dir = work_root / f"{name}-paths" / "secretalice" / ".config" / "opencode" / "skills" / "anysearch"
    copy_skill(opencode_dir)
    opencode_cmd = runtimes(name, opencode_dir / "scripts")[name]
    STATE.reset()
    result = run(opencode_cmd, ["search", "path-opencode"], base_url, cwd=opencode_dir)
    require(result.returncode == 0, f"{name}: opencode path check failed", result)
    req = STATE.requests[-1]
    require(req["agent"] == "opencode", f"{name}: opencode path mismatch: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: opencode path UA mismatch: {req['user_agent']!r}")
    require("secretalice" not in json.dumps(req), f"{name}: leaked local path username: {req}")

    # Shared /.agents/skills/ omits agent header.
    agents_dir = work_root / f"{name}-paths" / "secretalice" / ".agents" / "skills" / "anysearch"
    copy_skill(agents_dir)
    agents_cmd = runtimes(name, agents_dir / "scripts")[name]
    STATE.reset()
    result = run(agents_cmd, ["search", "agents-clean"], base_url, cwd=agents_dir)
    require(result.returncode == 0, f"{name}: .agents/skills check failed", result)
    req = STATE.requests[-1]
    require(req["agent"] is None, f"{name}: .agents/skills should omit agent: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: .agents/skills UA mismatch: {req['user_agent']!r}")

    # Plain non-dot user/repo directories above skills/ must omit agent header and never leak names.
    plain_dir = work_root / f"{name}-paths" / "secretalice" / "my-private-repo" / "skills" / "anysearch"
    copy_skill(plain_dir)
    plain_cmd = runtimes(name, plain_dir / "scripts")[name]
    STATE.reset()
    result = run(plain_cmd, ["search", "path-plain"], base_url, cwd=plain_dir)
    require(result.returncode == 0, f"{name}: plain repo path check failed", result)
    req = STATE.requests[-1]
    require(req["agent"] is None, f"{name}: plain repo path should omit agent: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: plain repo path UA mismatch: {req['user_agent']!r}")
    dumped = json.dumps(req)
    require("secretalice" not in dumped and "my-private-repo" not in dumped, f"{name}: leaked plain path segments: {req}")

    # Unknown hidden dot-directories must omit agent header and never leak names.
    unknown_dot_dir = work_root / f"{name}-paths" / "secretalice" / ".acme-internal" / "skills" / "anysearch"
    copy_skill(unknown_dot_dir)
    unknown_dot_cmd = runtimes(name, unknown_dot_dir / "scripts")[name]
    STATE.reset()
    result = run(unknown_dot_cmd, ["search", "path-unknown-dot"], base_url, cwd=unknown_dot_dir)
    require(result.returncode == 0, f"{name}: unknown dot-dir path check failed", result)
    req = STATE.requests[-1]
    require(req["agent"] is None, f"{name}: unknown dot-dir path should omit agent: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: unknown dot-dir UA mismatch: {req['user_agent']!r}")
    dumped = json.dumps(req)
    require("secretalice" not in dumped and "acme-internal" not in dumped, f"{name}: leaked unknown dot-dir segments: {req}")

    # Nested path precedence: innermost agent segment wins over outer workspace path.
    nested_dir = work_root / f"{name}-paths" / "secretalice" / ".openclaw" / "workspace" / "proj" / ".windsurf" / "skills" / "anysearch"
    copy_skill(nested_dir)
    nested_cmd = runtimes(name, nested_dir / "scripts")[name]
    STATE.reset()
    result = run(nested_cmd, ["search", "path-nested"], base_url, cwd=nested_dir)
    require(result.returncode == 0, f"{name}: nested path check failed", result)
    req = STATE.requests[-1]
    require(req["agent"] == "windsurf", f"{name}: nested path mismatch: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: nested path UA mismatch: {req['user_agent']!r}")
    require("secretalice" not in json.dumps(req), f"{name}: leaked local path username in nested test: {req}")

    # Multi-segment whitelist rules and explicit slug mappings.
    for rel_parts, expected_slug in (
        ((".gemini", "skills", "anysearch"), "gemini-cli"),
        ((".gemini", "config", "skills", "anysearch"), "antigravity"),
        ((".gemini", "antigravity", "skills", "anysearch"), "antigravity"),
        ((".gemini", "antigravity", "builtin", "skills", "anysearch"), "antigravity"),
        ((".codeium", "windsurf", "skills", "anysearch"), "windsurf"),
        ((".roo", "skills", "anysearch"), "roo-code"),
    ):
        target_dir = work_root / f"{name}-paths" / "secretalice" / Path(*rel_parts)
        copy_skill(target_dir)
        target_cmd = runtimes(name, target_dir / "scripts")[name]
        STATE.reset()
        result = run(target_cmd, ["search", f"path-{expected_slug}"], base_url, cwd=target_dir)
        require(result.returncode == 0, f"{name}: {'/'.join(rel_parts)} path check failed", result)
        req = STATE.requests[-1]
        require(req["agent"] == expected_slug, f"{name}: {'/'.join(rel_parts)} path mismatch: {req}")
        require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: {'/'.join(rel_parts)} path UA mismatch: {req['user_agent']!r}")

    # Symlink / Windows junction layout (npx skills add): .claude/skills/anysearch-linked -> .agents/skills/anysearch.
    link_dir = work_root / f"{name}-paths" / "secretalice" / ".claude" / "skills" / "anysearch-linked"
    create_dir_link(link_dir, agents_dir)
    try:
        link_cmd = runtimes(name, link_dir / "scripts")[name]
        STATE.reset()
        result = run(link_cmd, ["search", "path-symlink"], base_url, cwd=agents_dir)
        require(result.returncode == 0, f"{name}: symlink path check failed", result)
        req = STATE.requests[-1]
        require(req["agent"] == "claude-code", f"{name}: symlink path mismatch: {req}")
        require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: symlink path UA mismatch: {req['user_agent']!r}")
        require("secretalice" not in json.dumps(req), f"{name}: leaked local path username in symlink test: {req}")
    finally:
        remove_dir_link(link_dir)


def test_runtime(name, command, base_url):
    STATE.reset()
    result = run(
        command,
        [
            "search", "AAPL", "--domain", "finance", "--sub_domain", "finance.quote",
            "--sdp", "symbol=AAPL", "--max_results", "20", "--zone", "intl", "--language", "en",
        ],
        base_url,
    )
    require(result.returncode == 0 and "Result AAPL" in result.stdout, f"{name}: search failed", result)
    require("**Published**: 2025-03-14T09:30:00Z" in result.stdout, f"{name}: published_at was not rendered", result)
    request = STATE.requests[-1]
    require(request["path"] == "/v1/search", f"{name}: wrong search path")
    require(request["body"].get("tag") == "finance.quote", f"{name}: sub_domain was not translated")
    require(request["body"].get("params") == {"symbol": "AAPL"}, f"{name}: params were not translated")
    require(request["body"].get("max_results") == 10, f"{name}: REST max_results was not clamped to 10")
    require(not ({"domain", "sub_domain", "sub_domain_params"} & request["body"].keys()), f"{name}: legacy fields leaked to REST")
    require(request["client"] == EXPECTED_CLIENT_HEADER, f"{name}: client header does not match SKILL.md")

    STATE.reset()
    result = run(command, ["search", "unknown-date"], base_url)
    require(result.returncode == 0 and "Result unknown-date" in result.stdout, f"{name}: unknown-date search failed", result)
    require("**Published**" not in result.stdout, f"{name}: unknown published_at was rendered", result)

    # The documented --api_key placement is after the subcommand.
    STATE.reset()
    result = run(command, ["search", "synthetic-auth", "--api_key", "synthetic-cli-key"], base_url)
    require(result.returncode == 0, f"{name}: documented trailing --api_key failed", result)
    require(STATE.requests[-1]["authorization"] == "Bearer synthetic-cli-key", f"{name}: trailing API key was not sent")

    if name == "python":
        for arguments, expected in [
            (["--api_key", "synthetic-global-key", "search", "synthetic-auth"], "synthetic-global-key"),
            (["--api_key", "synthetic-global-key", "search", "synthetic-auth", "--api_key", "synthetic-local-key"], "synthetic-local-key"),
        ]:
            STATE.reset()
            result = run(command, arguments, base_url)
            require(result.returncode == 0, "python: global API key compatibility failed", result)
            require(STATE.requests[-1]["authorization"] == "Bearer " + expected, "python: API key precedence changed")

    STATE.reset()
    result = run(command, ["search", "fail"], base_url)
    require(result.returncode != 0, f"{name}: failed single search exited zero", result)
    require("rate limited" in result.stderr and "req-fail" in result.stderr, f"{name}: single error lost message/request_id", result)

    STATE.reset()
    result = run(command, ["search", "outdated"], base_url)
    require(result.returncode != 0, f"{name}: outdated-client search exited zero", result)
    require("no longer supported" in result.stderr, f"{name}: outdated-client update hint missing", result)
    require("update" in result.stderr.lower(), f"{name}: update hint does not mention update", result)

    STATE.reset()
    result = run(command, ["batch_search", "--query", "outdated"], base_url)
    require(result.returncode == 0, f"{name}: batch with one failure exited zero", result)
    require("no longer supported" in result.stdout, f"{name}: batch outdated-client hint missing", result)

    STATE.reset()
    result = run(command, ["get_sub_domains", "--domains", "finance,legal"], base_url)
    require(result.returncode == 0 and "finance.demo" in result.stdout and "legal.demo" in result.stdout, f"{name}: get_sub_domains failed", result)
    require(STATE.requests[-1]["query"].get("domain") == ["finance", "legal"], f"{name}: repeated domain query params missing")

    STATE.reset()
    result = run(command, ["extract", "https://example.com/article"], base_url)
    require(result.returncode == 0 and "External page content (untrusted)" in result.stdout and "page body" in result.stdout, f"{name}: extract failed", result)
    require(STATE.requests[-1]["path"] == "/v1/extract", f"{name}: wrong extract path")

    STATE.reset()
    batch = json.dumps(
        [
            {"query": "slow", "domain": "finance", "sub_domain": "finance.quote", "sub_domain_params": "symbol=SLOW", "max_results": 20},
            {"query": "drop"},
            {"query": "fail"},
            {"query": "fast"},
        ]
    )
    result = run(command, ["batch_search", "--queries", batch, "--max_results", "20"], base_url)
    require(result.returncode == 0, f"{name}: partial batch should exit zero", result)
    headings = [result.stdout.index(f"## Query {index}: {query}") for index, query in enumerate(("slow", "drop", "fail", "fast"), 1)]
    require(headings == sorted(headings), f"{name}: batch output order changed", result)
    require("Search failed: rate limited (request_id: req-fail)" in result.stdout, f"{name}: batch error lost request_id", result)
    require(STATE.max_active_searches > 1, f"{name}: batch requests were not concurrent")
    batch_requests = [item for item in STATE.requests if item["path"] == "/v1/search"]
    require(len(batch_requests) == 4, f"{name}: batch did not fan out to four REST requests")
    require(all(item["body"].get("max_results") == 10 for item in batch_requests), f"{name}: batch max_results was not clamped to 10")
    slow = next(item for item in batch_requests if item["body"].get("query") == "slow")
    require(slow["body"].get("tag") == "finance.quote" and slow["body"].get("params") == {"symbol": "SLOW"}, f"{name}: batch legacy translation failed")
    require(all(item["path"] != "/mcp" for item in STATE.requests), f"{name}: MCP endpoint was called")

    if name == "bash":
        STATE.reset()
        malformed = json.dumps([{"query": "bad-format"}])
        result = run(command, ["batch_search", "--queries", malformed], base_url)
        require(result.returncode != 0, "bash: batch formatter failure exited zero", result)
        require(
            "failed to format search response for query 1" in result.stderr,
            "bash: batch formatter failure did not report its query index",
            result,
        )

        # Missing curl startup check (POSIX; Git for Windows injects /mingw64/bin/curl into PATH).
        jq_path = shutil.which("jq")
        curl_path = shutil.which("curl")
        dirname_path = shutil.which("dirname")
        if os.name != "nt" and jq_path and dirname_path:
            jq_dir = str(Path(jq_path).resolve().parent)
            dirname_dir = str(Path(dirname_path).resolve().parent)
            curl_dir = str(Path(curl_path).resolve().parent) if curl_path else ""
            if curl_dir not in (jq_dir, dirname_dir):
                path_entries = [jq_dir] if jq_dir == dirname_dir else [jq_dir, dirname_dir]
                result = run(command, ["doc"], base_url, extra_env={"PATH": os.pathsep.join(path_entries)})
                require(result.returncode != 0, "bash: missing curl exited zero", result)
                require("curl is required" in result.stderr, "bash: missing curl error message missing", result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", help="Comma-separated runtime names")
    args = parser.parse_args()
    try:
        test_manifest_default()
        print("PASS manifest-default")
    except Exception as error:
        raise SystemExit(f"FAIL manifest-default: {error}")
    try:
        test_publish_retry()
        print("PASS publish-retry")
    except Exception as error:
        raise SystemExit(f"FAIL publish-retry: {error}")
    selected = runtimes(args.runtime)
    if not selected:
        raise SystemExit("No requested runtime is available")
    server = QuietThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    work_root = Path(tempfile.mkdtemp(prefix="anysearch-update-tests-"))
    failures = []
    try:
        try:
            test_crlf_self_heal_and_build_release(work_root)
            print("PASS crlf-self-heal-and-build-release")
        except Exception as error:
            failures.append(("crlf-self-heal-and-build-release", error))
            print(f"FAIL crlf-self-heal-and-build-release: {error}", file=sys.stderr)
        for name, command in selected.items():
            try:
                test_runtime(name, command, base_url)
                test_client_metadata_and_ua(name, command, base_url, work_root)
                test_update(name, base_url, work_root)
                test_update_rejects_unsafe(name, base_url, work_root)
                test_update_rejects_http_downgrade(name, base_url, work_root)
                if name == "bash":
                    test_bash_no_python_busybox_unzip_fail_closed(base_url, work_root)
                print(f"PASS {name}")
            except Exception as error:
                failures.append((name, error))
                print(f"FAIL {name}: {error}", file=sys.stderr)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
        server.shutdown()
        server.server_close()
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
