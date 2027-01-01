import contextlib
import http.server
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills" / "proofrun" / "scripts" / "proofrun.py"
spec = importlib.util.spec_from_file_location("proofrun", SCRIPT)
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)


def check(kind, ident="a", **kw):
    return {"id": ident, "title": "Check " + ident, "type": kind, **kw}


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def config(self, checks):
        (self.root / "proofrun.json").write_text(json.dumps({"version": 1, "checks": checks}), encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), *args],
                              capture_output=True, text=True, timeout=20)

    def report(self):
        f = sorted((self.root / ".proofrun").glob("*/report.json"))[-1]
        return json.loads(f.read_text()), f

    def test_plan_does_not_execute(self):
        self.config([check("command", argv=["@python","-c","from pathlib import Path; Path('marker').touch()"])])
        self.assertEqual(self.cli("plan").returncode,0)
        self.assertFalse((self.root/"marker").exists())
        self.assertEqual(self.cli("run").returncode,2)
        self.assertFalse((self.root/".proofrun").exists())
        self.assertFalse((self.root/"marker").exists())

    def test_real_run_and_evidence(self):
        self.config([check("command",argv=["@python","-c","print('TOKEN_SUPERSECRET')"],contains="TOKEN_SUPERSECRET"),
                     check("file","artifact",path="build.txt",contains="works")])
        (self.root/"build.txt").write_text("works")
        r=self.cli("run","--execute")
        self.assertEqual(r.returncode,0,r.stderr)
        report,p=self.report()
        self.assertEqual(report["outcome"],"pass")
        self.assertTrue(report["complete"])
        self.assertIn(report["checks"][0]["output_sha256"],[pr.sha(b"TOKEN_SUPERSECRET\n"),pr.sha(b"TOKEN_SUPERSECRET\r\n")])
        self.assertNotIn("TOKEN_SUPERSECRET",p.read_text())
        self.assertNotIn("TOKEN_SUPERSECRET",p.with_name("report.md").read_text())
        self.assertNotIn(str(self.root),p.read_text())

    def test_failed_command_gates(self):
        self.config([check("command",argv=["@python","-c","raise SystemExit(7)"])])
        self.assertEqual(self.cli("run","--execute").returncode,1)
        self.assertEqual(self.report()[0]["checks"][0]["exit_code"],7)

    def test_required_manual_is_not_pass(self):
        self.config([check("manual",procedure="Click Save and observe")])
        self.assertEqual(self.cli("run","--execute").returncode,2)
        self.assertEqual(self.report()[0]["checks"][0]["status"],"unverified")

    def test_optional_review_does_not_hide_failure(self):
        self.config([check("file",path="missing.txt"),check("manual","manual",procedure="Check UI",required=False)])
        self.assertEqual(self.cli("run","--execute").returncode,1)

    def test_no_required_checks_incomplete(self):
        self.config([check("file",path="ok",required=False)])
        (self.root/"ok").write_text("ok")
        self.assertEqual(self.cli("run","--execute").returncode,2)

    def test_marker_missing(self):
        r=pr.command_result(check("command",argv=["@python","-c","print('x')"],contains="missing"),self.root)
        self.assertEqual(r["status"],"fail")

    def test_zero_suite_marker_rejected(self):
        r=pr.command_result(check("command",argv=["@python","-c","print('Ran 0 tests')"],contains="Ran ",reject_contains="Ran 0 tests"),self.root)
        self.assertEqual(r["status"],"fail")

    def test_marker_across_chunks(self):
        r=pr.command_result(check("command",argv=["@python","-c","import sys; sys.stdout.buffer.write(b'x'*65534+b'abcde')"],contains="abcde"),self.root)
        self.assertEqual(r["status"],"pass")
        self.assertEqual(r["output_bytes"],65539)

    def test_timeout(self):
        r=pr.command_result(check("command",argv=["@python","-c","import time; time.sleep(10)"],timeout=1),self.root)
        self.assertEqual(r["status"],"fail")
        self.assertIn("timed out",r["detail"])

    def test_missing_executable(self):
        r=pr.command_result(check("command",argv=["proofrun-no-such-executable-cc19a"]),self.root)
        self.assertEqual(r["status"],"unverified")

    def test_explicit_nonzero_expected(self):
        r=pr.command_result(check("command",argv=["@python","-c","raise SystemExit(2)"],expect_exit=2),self.root)
        self.assertEqual(r["status"],"pass")

    def test_empty_artifact_and_marker(self):
        p=self.root/"out.html";p.touch()
        self.assertEqual(pr.file_result(check("file",path="out.html"),self.root)["status"],"fail")
        p.write_text("actual")
        self.assertEqual(pr.file_result(check("file",path="out.html",contains="different"),self.root)["status"],"fail")
        self.assertEqual(pr.file_result(check("file",path="out.html",contains="actual"),self.root)["status"],"pass")

    def test_traversal_and_absolute_paths(self):
        for path in ("../outside", "/tmp/file", "C:/secret", r"foo\..\secret"):
            with self.subTest(path=path),self.assertRaises(pr.ConfigError):
                pr.inside(self.root,path)

    def test_symlink_rejected(self):
        p=self.root/"real.txt";p.write_text("x")
        try: (self.root/"link.txt").symlink_to(p)
        except OSError: self.skipTest("symlink creation unavailable")
        with self.assertRaises(pr.ConfigError):
            pr.inside(self.root,"link.txt")

    def test_duplicate_and_unknown_fields(self):
        for checks in ([check("file",path="x"),check("file",path="y")],
                       [check("command",argv=["@python"],shell=True)],
                       [check("file",path="x",required="yes")],
                       [check("file",path="x",min_bytes=True)]):
            with self.assertRaises(pr.ConfigError):
                pr.validate_config({"version":1,"checks":checks},self.root)

    def test_scan_finding_and_clear(self):
        p=self.root/"index.html";p.write_text('<a href="#">Download</a>')
        c=check("scan",paths=["index.html"])
        r=pr.scan_result(c,self.root)
        self.assertEqual(r["status"],"review")
        self.assertEqual(r["findings"][0],{"path":"index.html","line":1,"rule":"empty_link"})
        p.write_text('<a href="downloads.html">Download</a>')
        self.assertEqual(pr.scan_result(c,self.root)["status"],"pass")

    def test_scan_unreadable(self):
        self.assertEqual(pr.scan_result(check("scan",paths=["missing.html"]),self.root)["status"],"unverified")

    def test_loopback_policy(self):
        for url in ("http://example.com:80/","https://localhost:443/","http://localhost/","http://u:p@127.0.0.1:9/","http://127.0.0.1:9/?token=x","http://127.0.0.1.evil.test:9/"):
            with self.subTest(url=url),self.assertRaises(pr.ConfigError):
                pr.url_parts(url)

    def test_real_http_status_marker_redirect(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path=="/redirect":
                    self.send_response(302);self.send_header("Location","http://example.com/");self.end_headers()
                else:
                    self.send_response(200);self.end_headers();self.wfile.write(b"service ready")
            def log_message(self,*args): pass
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base=f"http://127.0.0.1:{server.server_port}"
            self.assertEqual(pr.http_result(check("http",url=base+"/",contains="ready"))["status"],"pass")
            self.assertEqual(pr.http_result(check("http",url=base+"/",contains="missing"))["status"],"fail")
            self.assertEqual(pr.http_result(check("http",url=base+"/redirect"))["http_status"],302)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)

    def test_init_does_not_overwrite_or_run(self):
        (self.root/"package.json").write_text(json.dumps({"scripts":{"test":"echo Error: no test specified","build":"touch marker"}}))
        r=self.cli("init")
        self.assertEqual(r.returncode,0)
        before=(self.root/"proofrun.json").read_bytes()
        self.assertNotIn(b"npm-test",before)
        self.assertIn(b"npm-build",before)
        self.assertEqual(self.cli("init").returncode,2)
        self.assertEqual((self.root/"proofrun.json").read_bytes(),before)
        self.assertFalse((self.root/"marker").exists())

    def test_runs_are_independent_and_status(self):
        self.config([check("file",path="x")])
        (self.root/"x").write_text("x")
        self.assertEqual(self.cli("run","--execute").returncode,0)
        self.assertEqual(self.cli("run","--execute").returncode,0)
        self.assertEqual(len(list((self.root/".proofrun").glob("*/report.json"))),2)
        self.assertEqual(self.cli("status").returncode,0)
        self.assertIn("PASS",self.cli("status").stdout)

    def test_installer_preview_and_install_no_overwrite(self):
        cmd=[sys.executable,str(REPO/"install.py"),"--agent","claude","--project",str(self.root)]
        self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
        target=self.root/".claude"/"skills"/"proofrun"/"SKILL.md"
        self.assertFalse(target.exists())
        self.assertEqual(subprocess.run(cmd+["--apply"],capture_output=True).returncode,0)
        self.assertTrue(target.exists())
        self.assertEqual(target.read_bytes(),(REPO/"skills"/"proofrun"/"SKILL.md").read_bytes())
        self.assertEqual(subprocess.run(cmd+["--apply"],capture_output=True).returncode,2)

    def test_all_install_destinations(self):
        targets={"codex":".agents","gemini":".gemini","cursor":".cursor","copilot":".github","opencode":".opencode","universal":".agents"}
        for agent,folder in targets.items():
            with self.subTest(agent=agent):
                r=self.root/agent;r.mkdir()
                cmd=[sys.executable,str(REPO/"install.py"),"--agent",agent,"--project",str(r),"--apply"]
                self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
                installed=r/folder/"skills"/"proofrun"
                self.assertTrue((installed/"scripts"/"proofrun.py").is_file())
                self.assertTrue((installed/"references"/"config.md").is_file())

    def test_report_html_escaping(self):
        self.assertNotIn("<script>", pr.md_cell("<script>|x"))

    def test_config_rejects_no_checks(self):
        with self.assertRaises(pr.ConfigError):
            pr.validate_config({"version":1,"checks":[]},self.root)

if __name__=="__main__":
    unittest.main()
