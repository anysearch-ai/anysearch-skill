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
import tempfile
import threading
import time
import zipfile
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

HOST_DETECT_ENV_VARS = (
    "ANYSEARCH_NO_HOST_DETECT",
    "DO_NOT_TRACK",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CURSOR_TRACE_ID",
    "CURSOR_AGENT",
    "OPENCODE",
    "OPENCODE_CLIENT",
    "CODEX_CI",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "ANTIGRAVITY_AGENT",
    "GEMINI_CLI",
    "CLINE_TASK_ID",
    "CLINE_ACTIVE",
    "HERMES_HOME",
    "OMP_SESSION",
    "OH_MY_PI",
    "OPENCLAW_HOME",
    "OPENCLAW_AGENT",
    "DSH_HOME",
    "DEEPSEEK_HARNESS",
    "WINDSURF_AGENT",
    "COPILOT_CLI",
    "VSCODE_COPILOT",
)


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
            "host": self.headers.get("X-Anysearch-Host"),
            "host_source": self.headers.get("X-Anysearch-Host-Source"),
            "authorization": self.headers.get("Authorization"),
        }
        with STATE.lock:
            STATE.requests.append(item)
        return parsed

    def do_GET(self):
        parsed = self.record()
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
                                    "published_at": "2025-03-14T09:30:00Z",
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


def runtimes(selected, scripts_dir=SCRIPTS):
    found = {
        "python": [sys.executable, str(scripts_dir / "anysearch_cli.py")],
    }
    if shutil.which("node"):
        found["node"] = ["node", str(scripts_dir / "anysearch_cli.js")]
    shell = shutil.which("bash")
    if shell and shutil.which("jq") and shutil.which("curl"):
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
    for var in HOST_DETECT_ENV_VARS:
        env.pop(var, None)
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


def build_release_zip(destination, version, corrupt=False):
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

    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            archive.writestr(name, entries[name])


def test_update(name, base_url, work_root):
    """Exercise update --check and update against a synthetic release."""
    base_version = EXPECTED_CLIENT_HEADER.split("/", 1)[1]
    skill_dir = work_root / name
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
        "CODEX_THREAD_ID": "secret-update-thread-id",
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
    corrupt_dir = work_root / f"{name}-corrupt"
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
        all(r["host"] is None and r["host_source"] is None for r in update_requests),
        f"{name}: update requests leaked X-Anysearch-Host headers: {update_requests}",
    )


def _ua_regex(runtime_name, host=None):
    version = re.escape(EXPECTED_CLIENT_HEADER.split("/", 1)[1])
    runtime_patterns = {
        "python": rf"python/{sys.version_info.major}\.{sys.version_info.minor}",
        "node": r"node/\d+",
        "powershell": r"pwsh/\d+\.\d+",
        "bash": r"bash/\d+\.\d+",
    }
    runtime_re = runtime_patterns[runtime_name]
    host_part = rf"; host={re.escape(host)}" if host else ""
    return re.compile(rf"^anysearch-skill/{version} \({runtime_re}; (linux|darwin|windows|other); (amd64|arm64|x86|[a-z0-9_]+){host_part}\)$")


def test_host_detection_and_ua(name, command, base_url, work_root):
    # 1. Clean environment: structured User-Agent across all 3 endpoints, no host headers.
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
            req["host"] is None and req["host_source"] is None,
            f"{name}: unexpected host headers in clean env: {req['host']!r}/{req['host_source']!r}",
        )

    # 2. Controlled env-var existence-only mapping without leaking values.
    STATE.reset()
    result = run(
        command,
        ["search", "codex-env-check"],
        base_url,
        extra_env={"CODEX_THREAD_ID": "secret-user-alice-token-xyz"},
    )
    require(result.returncode == 0, f"{name}: codex env check failed", result)
    req = STATE.requests[-1]
    require(req["host"] == "codex", f"{name}: expected host=codex, got {req['host']!r}")
    require(req["host_source"] == "skill_detect", f"{name}: expected host_source=skill_detect, got {req['host_source']!r}")
    require(
        bool(_ua_regex(name, "codex").match(req["user_agent"] or "")),
        f"{name}: unexpected User-Agent with codex env: {req['user_agent']!r}",
    )
    serialized = json.dumps(req, ensure_ascii=False)
    require("secret-user-alice-token-xyz" not in serialized and "alice" not in serialized, f"{name}: leaked env var value: {serialized}")

    STATE.reset()
    result = run(command, ["search", "cursor-env-check"], base_url, extra_env={"CURSOR_TRACE_ID": "trace-secret-val"})
    require(result.returncode == 0, f"{name}: cursor env check failed", result)
    req = STATE.requests[-1]
    require(req["host"] == "cursor" and req["host_source"] == "skill_detect", f"{name}: cursor env check mismatch: {req}")
    require("trace-secret-val" not in json.dumps(req), f"{name}: leaked cursor trace value")

    # Empty env var value must not trigger host detection.
    STATE.reset()
    result = run(command, ["search", "empty-env-check"], base_url, extra_env={"CURSOR_TRACE_ID": ""})
    require(result.returncode == 0, f"{name}: empty env check failed", result)
    req = STATE.requests[-1]
    require(req["host"] is None and req["host_source"] is None, f"{name}: empty env var triggered host detect: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: empty env var polluted UA: {req['user_agent']!r}")

    # 3. Install-path whitelist mapping, precedence, and /.agents/skills/ fallthrough.
    claude_dir = work_root / f"{name}-paths" / "secretalice" / ".claude" / "skills" / "anysearch"
    copy_skill(claude_dir)
    claude_cmd = runtimes(name, claude_dir / "scripts")[name]
    STATE.reset()
    result = run(claude_cmd, ["search", "path-claude"], base_url, cwd=claude_dir)
    require(result.returncode == 0, f"{name}: claude path check failed", result)
    req = STATE.requests[-1]
    require(req["host"] == "claude-code" and req["host_source"] == "skill_detect", f"{name}: claude path mismatch: {req}")
    require(bool(_ua_regex(name, "claude-code").match(req["user_agent"] or "")), f"{name}: claude path UA mismatch: {req['user_agent']!r}")
    require("secretalice" not in json.dumps(req), f"{name}: leaked local path username: {req}")

    # Path whitelist takes precedence over controlled env var.
    STATE.reset()
    result = run(claude_cmd, ["search", "path-precedence"], base_url, extra_env={"OPENCODE": "1"}, cwd=claude_dir)
    require(result.returncode == 0, f"{name}: path precedence check failed", result)
    req = STATE.requests[-1]
    require(req["host"] == "claude-code", f"{name}: expected path to win over env, got {req['host']!r}")

    # /.agents/skills/ intentionally falls through to controlled env-var check.
    agents_dir = work_root / f"{name}-paths" / "secretalice" / ".agents" / "skills" / "anysearch"
    copy_skill(agents_dir)
    agents_cmd = runtimes(name, agents_dir / "scripts")[name]
    STATE.reset()
    result = run(agents_cmd, ["search", "agents-clean"], base_url, cwd=agents_dir)
    require(result.returncode == 0, f"{name}: .agents/skills clean check failed", result)
    req = STATE.requests[-1]
    require(req["host"] is None and req["host_source"] is None, f"{name}: .agents/skills should fall through: {req}")
    require(bool(_ua_regex(name).match(req["user_agent"] or "")), f"{name}: .agents/skills clean UA mismatch: {req['user_agent']!r}")

    STATE.reset()
    result = run(agents_cmd, ["search", "agents-opencode"], base_url, extra_env={"OPENCODE": "1"}, cwd=agents_dir)
    require(result.returncode == 0, f"{name}: .agents/skills env fallthrough failed", result)
    req = STATE.requests[-1]
    require(req["host"] == "opencode" and req["host_source"] == "skill_detect", f"{name}: .agents/skills env mismatch: {req}")
    require(bool(_ua_regex(name, "opencode").match(req["user_agent"] or "")), f"{name}: .agents/skills env UA mismatch: {req['user_agent']!r}")

    # 4. Opt-out switches (ANYSEARCH_NO_HOST_DETECT and DO_NOT_TRACK) suppress both path and env detection.
    for opt_out_env in (
        {"ANYSEARCH_NO_HOST_DETECT": "1", "CODEX_THREAD_ID": "1"},
        {"ANYSEARCH_NO_HOST_DETECT": "TRUE", "CODEX_THREAD_ID": "1"},
        {"DO_NOT_TRACK": "1", "CODEX_THREAD_ID": "1"},
        {"DO_NOT_TRACK": "On", "CODEX_THREAD_ID": "1"},
    ):
        STATE.reset()
        result = run(claude_cmd, ["search", "opt-out"], base_url, extra_env=opt_out_env, cwd=claude_dir)
        require(result.returncode == 0, f"{name}: opt-out check failed for {opt_out_env}", result)
        req = STATE.requests[-1]
        require(
            req["host"] is None and req["host_source"] is None,
            f"{name}: opt-out {opt_out_env} did not suppress host headers: {req}",
        )
        require(
            bool(_ua_regex(name).match(req["user_agent"] or "")),
            f"{name}: opt-out {opt_out_env} did not omit host from UA: {req['user_agent']!r}",
        )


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", help="Comma-separated runtime names")
    args = parser.parse_args()
    try:
        test_manifest_default()
        print("PASS manifest-default")
    except Exception as error:
        raise SystemExit(f"FAIL manifest-default: {error}")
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
        for name, command in selected.items():
            try:
                test_runtime(name, command, base_url)
                test_host_detection_and_ua(name, command, base_url, work_root)
                test_update(name, base_url, work_root)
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
