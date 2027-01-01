#!/usr/bin/env python3
"""Run reviewed local checks and preserve an evidence ledger (Python 3.9+)."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

VERSION = "0.1.1"
MAX_CONFIG = 256 * 1024
MAX_TEXT = 1024 * 1024
MAX_HTTP = 256 * 1024
MAX_CHECKS = 80
ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
HINTS = {
    "empty_link": re.compile(r"""\bhref\s*=\s*["']\s*#\s*["']""", re.I),
    "unimplemented": re.compile(r"\b(?:NotImplementedError|TODO\s*:\s*implement|FIXME\s*:\s*implement)\b", re.I),
    "stub_error": re.compile(r"""(?:throw\s+new\s+Error|raise\s+RuntimeError)\s*\(\s*["'](?:not implemented|coming soon)""", re.I),
}
TEXT_EXT = {".html", ".htm", ".js", ".jsx", ".ts", ".tsx", ".py", ".swift", ".cs", ".gd", ".vue", ".svelte", ".rs", ".go"}


class ConfigError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def finite_int(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ConfigError(f"{name} must be an integer in {lo}..{hi}")
    return value


def small_text(value, name, max_length=240):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length or any(ord(c) < 32 for c in value):
        raise ConfigError(f"{name} must be non-empty text (max {max_length}, no control characters)")
    return value


def inside(root, value, *, must_exist=False):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ConfigError("relative path required")
    p = Path(value)
    # Reject portable path traversal, drive letters, UNC and backslashes even on POSIX.
    if p.is_absolute() or re.match(r"^[A-Za-z]:", value) or "\\" in value or ".." in p.parts:
        raise ConfigError("paths must stay inside the selected project")
    candidate = root / p
    # No symlinks in check/config/output paths, even those that currently lead inside.
    for part in (root / Path(*p.parts[:i]) for i in range(1, len(p.parts) + 1)):
        if part.is_symlink():
            raise ConfigError(f"symlinks are not allowed in check paths: {value}")
    resolved = candidate.resolve(strict=must_exist)
    if resolved != root and root not in resolved.parents:
        raise ConfigError("path escapes project")
    return resolved


def read_limited(path, limit):
    if not path.is_file():
        raise ConfigError("expected a regular file")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ConfigError(f"file exceeds {limit} bytes")
    return data


def url_parts(url):
    small_text(url, "url", 1024)
    try:
        p = urlsplit(url)
        port = p.port
    except ValueError as e:
        raise ConfigError("invalid URL") from e
    if p.scheme != "http" or p.hostname not in ("127.0.0.1", "::1", "localhost") or not port:
        raise ConfigError("HTTP checks require an explicit loopback http:// URL and port")
    if p.username is not None or p.password is not None or p.query or p.fragment:
        raise ConfigError("HTTP checks do not accept credentials, query strings or fragments")
    if not p.path.startswith("/") and p.path:
        raise ConfigError("invalid HTTP path")
    return p


def validate_config(obj, root):
    if not isinstance(obj, dict) or set(obj) - {"version", "checks"} or obj.get("version") != 1 or type(obj.get("version")) is not int:
        raise ConfigError("config requires version: 1 and checks")
    checks = obj.get("checks")
    if not isinstance(checks, list) or not 1 <= len(checks) <= MAX_CHECKS:
        raise ConfigError(f"checks must contain 1..{MAX_CHECKS} entries")
    seen = set()
    common = {"id", "title", "type", "required"}
    fields = {
        "command": {"argv", "cwd", "timeout", "expect_exit", "contains", "reject_contains"},
        "file": {"path", "min_bytes", "contains"},
        "http": {"url", "status", "contains", "timeout"},
        "scan": {"paths"},
        "manual": {"procedure"},
    }
    for c in checks:
        if not isinstance(c, dict) or not isinstance(c.get("type"), str) or c["type"] not in fields:
            raise ConfigError("unknown check type")
        kind = c["type"]
        if set(c) - common - fields[kind]:
            raise ConfigError(f"unexpected field in {kind} check")
        ident = c.get("id")
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ident in seen:
            raise ConfigError("check ids must be unique lower-case identifiers")
        seen.add(ident)
        small_text(c.get("title"), "title")
        if type(c.get("required", True)) is not bool:
            raise ConfigError("required must be boolean")
        if "contains" in c:
            small_text(c["contains"], "contains", 4096)
        if kind == "command":
            if "reject_contains" in c:
                small_text(c["reject_contains"],"reject_contains",4096)
            argv = c.get("argv")
            if not isinstance(argv, list) or not 1 <= len(argv) <= 80:
                raise ConfigError("command argv must be a non-empty array")
            for a in argv:
                small_text(a, "argv item", 4096)
            inside(root, c.get("cwd", "."))
            finite_int(c.get("timeout", 120), "timeout", 1, 1800)
            finite_int(c.get("expect_exit", 0), "expect_exit", 0, 255)
        elif kind == "file":
            inside(root, c.get("path"))
            finite_int(c.get("min_bytes", 1), "min_bytes", 0, 1024 * 1024 * 1024)
        elif kind == "http":
            url_parts(c.get("url"))
            finite_int(c.get("status", 200), "status", 100, 599)
            finite_int(c.get("timeout", 5), "timeout", 1, 30)
        elif kind == "scan":
            paths = c.get("paths")
            if not isinstance(paths, list) or not 1 <= len(paths) <= 100:
                raise ConfigError("scan paths must be a list with 1..100 explicit source files")
            for path in paths:
                p = inside(root, path)
                if p.suffix.lower() not in TEXT_EXT:
                    raise ConfigError("scan accepts explicit source files only")
        else:
            small_text(c.get("procedure"), "procedure", 1000)
    return checks


def load_config(root, config):
    path = inside(root, config, must_exist=True)
    raw = read_limited(path, MAX_CONFIG)
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeError) as e:
        raise ConfigError("invalid JSON config") from e
    return validate_config(obj, root), sha(raw)


def dump_json(obj):
    return json.dumps(obj, ensure_ascii=True, indent=2) + "\n"


def init_config(root):
    checks = []
    try:
        p = inside(root, "package.json")
        if p.is_file():
            data = json.loads(read_limited(p, MAX_CONFIG))
            scripts = data.get("scripts", {})
            if isinstance(scripts, dict):
                for name in ("test", "lint", "build"):
                    script = scripts.get(name)
                    if isinstance(script, str) and script.strip() and not re.search(r"no test specified|echo\s+['\"]?todo", script, re.I):
                        checks.append({"id": f"npm-{name}", "title": f"Run npm {name}", "type": "command",
                                       "argv": ["npm", "run", name], "timeout": 180})
    except (ConfigError, ValueError, OSError, AttributeError):
        pass
    if not checks and (root / "tests").is_dir() and not (root / "tests").is_symlink() and any((root/"tests").glob("test*.py")):
        checks.append({"id": "python-tests", "title": "Run repository unit tests", "type": "command",
                       "argv": ["@python", "-m", "unittest", "discover", "-s", "tests"], "timeout": 120, "contains": "Ran ", "reject_contains": "Ran 0 tests"})
    checks.append({"id": "entry-point", "title": "Verify the real user-facing entry point",
                   "type": "manual", "procedure": "Launch the deliverable normally and exercise the requested behavior and one failure case; capture actual observations. A build or static inspection alone does not satisfy this."})
    return {"version": 1, "checks": checks}


def command_result(c, root):
    cwd = inside(root, c.get("cwd", "."), must_exist=True)
    if not cwd.is_dir():
        raise ConfigError("command cwd is not a directory")
    argv = list(c["argv"])
    if argv[0] == "@python":
        argv[0] = sys.executable
    # Resolve PATH commands without invoking a shell or searching project cwd.
    if not Path(argv[0]).is_absolute() and "/" not in argv[0] and "\\" not in argv[0]:
        resolved = shutil.which(argv[0])
        if not resolved:
            return {"status": "unverified", "detail": "Executable not found on PATH"}
        argv[0] = resolved
    marker = c.get("contains", "").encode("utf-8")
    reject = c.get("reject_contains", "").encode("utf-8")
    digest = hashlib.sha256()
    output = {"bytes": 0, "matched": not marker, "rejected": False}
    reader_error = []
    opts = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, shell=False, **opts)
    except (OSError, ValueError):
        return {"status": "unverified", "detail": "Could not start command"}
    def consume():
        carry = b""
        try:
            while True:
                chunk = p.stdout.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
                output["bytes"] += len(chunk)
                if marker or reject:
                    joined = carry + chunk
                    if marker:
                        output["matched"] = output["matched"] or marker in joined
                    if reject:
                        output["rejected"] = output["rejected"] or reject in joined
                    n = max(len(marker),len(reject))-1
                    carry = joined[-n:] if n > 0 else b""
        except (OSError, ValueError) as e:
            reader_error.append(type(e).__name__)
    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    def stop():
        try:
            if os.name != "nt":
                os.killpg(p.pid, signal.SIGKILL)
            elif p.poll() is None:
                p.kill()
        except (OSError, ProcessLookupError):
            pass
    timed_out = False
    abandoned = False
    try:
        p.wait(timeout=c.get("timeout", 120))
        thread.join(timeout=1)
        if thread.is_alive():
            abandoned = True
            stop()
    except subprocess.TimeoutExpired:
        timed_out = True
        stop()
    except KeyboardInterrupt:
        stop()
        raise
    finally:
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        thread.join(timeout=2)
        if not thread.is_alive() and p.stdout:
            p.stdout.close()
    complete = not thread.is_alive() and not reader_error
    base = {"exit_code": p.poll(), "output_bytes": output["bytes"],
            "output_sha256": digest.hexdigest() if complete else None,
            "output_complete": complete, "marker_checked": bool(marker), "reject_marker_checked": bool(reject)}
    if timed_out:
        return dict(base, status="fail", detail="Command timed out")
    if abandoned or not complete:
        return dict(base, status="unverified", detail="Output stream did not close cleanly")
    if p.returncode != c.get("expect_exit", 0):
        return dict(base, status="fail", detail="Unexpected exit code")
    if output["rejected"]:
        return dict(base, status="fail", detail="Rejected output marker found")
    if not output["matched"]:
        return dict(base, status="fail", detail="Expected output marker not found")
    return dict(base, status="pass", detail="Expected exit code and configured output marker matched" if marker else "Expected exit code matched")


def file_result(c, root):
    p = inside(root, c["path"])
    if not p.is_file():
        return {"status": "fail", "detail": "Required file missing"}
    size = p.stat().st_size
    if size < c.get("min_bytes", 1):
        return {"status": "fail", "detail": "File too small", "bytes": size}
    if "contains" in c:
        if size > MAX_TEXT:
            return {"status": "unverified", "detail": "File marker check exceeds 1 MiB read limit", "bytes": size}
        data = read_limited(p, MAX_TEXT)
        if c["contains"].encode("utf-8") not in data:
            return {"status": "fail", "detail": "Expected file marker not found", "bytes": size}
    h = hashlib.sha256()
    # Bound hashing work for huge artifacts; size-only evidence is explicit.
    if size <= 64 * 1024 * 1024:
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        digest = h.hexdigest()
    else:
        digest = None
    return {"status": "pass", "detail": "Configured file checks passed", "bytes": size, "file_sha256": digest}


def http_result(c):
    p = url_parts(c["url"])
    # Explicit loopback numeric IP even for localhost; no proxies, no redirects.
    host = "127.0.0.1" if p.hostname == "localhost" else p.hostname
    conn = http.client.HTTPConnection(host, p.port, timeout=c.get("timeout", 5))
    try:
        conn.request("GET", p.path or "/", headers={"Accept-Encoding": "identity"})
        res = conn.getresponse()
        if res.status != c.get("status", 200):
            return {"status": "fail", "detail": "Unexpected HTTP status (redirects are not followed)", "http_status": res.status}
        # Read only enough to check the marker; ensure bounded response.
        data = res.read(MAX_HTTP + 1)
        complete = len(data) <= MAX_HTTP
        if "contains" in c and c["contains"].encode("utf-8") not in data[:MAX_HTTP]:
            return {"status": "fail" if complete else "unverified", "detail": "HTTP marker missing in captured response", "http_status": res.status, "body_complete": complete}
        return {"status": "pass", "detail": "HTTP status and configured marker checked; not a browser interaction",
                "http_status": res.status, "body_complete": complete, "body_sha256": sha(data[:MAX_HTTP]) if complete else None}
    except (OSError, http.client.HTTPException):
        return {"status": "fail", "detail": "Loopback HTTP request failed"}
    finally:
        conn.close()


def scan_result(c, root):
    findings = []
    skipped = []
    for name in c["paths"]:
        try:
            p = inside(root, name, must_exist=True)
            data = read_limited(p, MAX_TEXT).decode("utf-8")
        except (ConfigError, OSError, UnicodeError):
            skipped.append(name)
            continue
        for line, text in enumerate(data.splitlines(), 1):
            for rule, regex in HINTS.items():
                if regex.search(text):
                    findings.append({"path": name, "line": line, "rule": rule})
                    if len(findings) >= 200:
                        return {"status": "review", "detail": "Placeholder hints found; capped at 200. These may be intentional.", "findings": findings, "skipped": skipped}
    if findings:
        return {"status": "review", "detail": "Potential placeholders require human or agent inspection", "findings": findings, "skipped": skipped}
    if skipped:
        return {"status": "unverified", "detail": "One or more selected source files could not be inspected", "findings": [], "skipped": skipped}
    return {"status": "pass", "detail": "No configured placeholder patterns detected; this does not establish feature completeness", "findings": []}


def run_one(c, root):
    start = time.monotonic()
    try:
        kind = c["type"]
        if kind == "command":
            result = command_result(c, root)
        elif kind == "file":
            result = file_result(c, root)
        elif kind == "http":
            result = http_result(c)
        elif kind == "scan":
            result = scan_result(c, root)
        else:
            result = {"status": "unverified", "detail": "Requires actual user-facing observation"}
    except (OSError, ConfigError, ValueError):
        result = {"status": "unverified", "detail": "Check could not be completed"}
    return {"id": c["id"], "title": c["title"], "type": c["type"], "required": c.get("required", True),
            "elapsed_ms": round((time.monotonic()-start)*1000), **result}


def outcome(results):
    required = [r for r in results if r["required"]]
    if any(r["status"] == "fail" for r in required):
        return "fail", 1
    if not required or any(r["status"] != "pass" for r in required):
        return "incomplete", 2
    return "pass", 0


def md_cell(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "&#124;").replace("\n", " ").replace("\r", " ")


def markdown(report):
    lines = ["# ProofRun evidence", "", f"**Result: {report['outcome'].upper()}**",
             "", f"Started: {report['started']} · Complete: {report['complete']}",
             f"Config SHA-256: `{report['config_sha256']}`", "",
             "| Check | Required | Status | Evidence |", "| --- | --- | --- | --- |"]
    for r in report["checks"]:
        lines.append("| " + " | ".join(md_cell(v) for v in (r["id"], r["required"], r["status"], r["detail"])) + " |")
    lines += ["", "A pass means only that the configured checks passed. Manual checks never become automated passes. This is not a security audit or a guarantee of feature completeness.", "",
              "Raw stdout, stderr, page contents and absolute project paths are not stored. Review report metadata before sharing.", ""]
    return "\n".join(lines)


def atomic_write(path, text):
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def save_report(directory, report):
    atomic_write(directory / "report.json", dump_json(report))
    atomic_write(directory / "report.md", markdown(report))


def execute(root, checks, config_hash, output):
    parent = inside(root, output)
    parent.mkdir(parents=True, exist_ok=True)
    # One new directory per run; never overwrite earlier evidence.
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    run_dir = parent / run_id
    run_dir.mkdir()
    report = {"schema_version": 1, "proofrun_version": VERSION, "run_id": run_id,
              "started": now(), "complete": False, "config_sha256": config_hash,
              "outcome": "incomplete", "checks": [
                  {"id": c["id"], "title": c["title"], "type": c["type"], "required": c.get("required", True),
                   "status": "unverified", "detail": "Not run"} for c in checks]}
    save_report(run_dir, report)
    try:
        for i, c in enumerate(checks):
            report["checks"][i] = run_one(c, root)
            print(f"{c['id']}: {report['checks'][i]['status']}", flush=True)
            save_report(run_dir, report)
    except KeyboardInterrupt:
        print("Interrupted. Partial evidence saved.", file=sys.stderr)
        return 2
    report["complete"] = True
    report["finished"] = now()
    report["outcome"], code = outcome(report["checks"])
    save_report(run_dir, report)
    print(f"{report['outcome'].upper()}  {run_dir.relative_to(root) / 'report.json'}")
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--root", default=".", help="project directory")
    parser.add_argument("--config", default="proofrun.json", help="project-relative config")
    parser.add_argument("--output", default=".proofrun", help="project-relative evidence directory")
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("init", help="write a non-executing draft config without overwriting")
    subs.add_parser("plan", help="validate and print the exact configured checks without running them")
    run = subs.add_parser("run", help="run explicitly reviewed checks")
    run.add_argument("--execute", action="store_true", help="acknowledge that configured commands execute with your permissions")
    subs.add_parser("status", help="print the latest locally stored run summary; do not rerun")
    args = parser.parse_args(argv)
    try:
        root = Path(args.root).resolve(strict=True)
        if not root.is_dir():
            raise ConfigError("root must be a directory")
        if args.action == "init":
            path = inside(root, args.config)
            with path.open("x", encoding="utf-8", newline="\n") as f:
                f.write(dump_json(init_config(root)))
            print(f"Draft written: {path.relative_to(root)}. Review before executing.")
            return 0
        if args.action == "status":
            parent = inside(root, args.output)
            if not parent.is_dir():
                raise ConfigError("no evidence runs found")
            dirs = sorted((p for p in parent.iterdir() if p.is_dir() and not p.is_symlink() and re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{8}", p.name)), key=lambda p:(p.stat().st_mtime_ns,p.name), reverse=True)
            if not dirs:
                raise ConfigError("no evidence runs found")
            selected = inside(root, (dirs[0]/"report.json").relative_to(root).as_posix())
            r = json.loads(read_limited(selected, 16 * 1024 * 1024))
            if not isinstance(r, dict) or r.get("schema_version") != 1:
                raise ConfigError("invalid evidence report")
            print(markdown(r))
            return 0
        checks, config_hash = load_config(root, args.config)
        if args.action == "plan":
            print(dump_json({"config_sha256": config_hash, "checks": checks}))
            return 0
        if not args.execute:
            print("Review the plan, then run with --execute. No checks executed.", file=sys.stderr)
            return 2
        return execute(root, checks, config_hash, args.output)
    except (ConfigError, OSError, ValueError, KeyError, TypeError) as e:
        print(f"ProofRun: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
