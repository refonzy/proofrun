# Evidence configuration

Use JSON version 1 in `proofrun.json` (or choose a project-relative path with `--config`). Every check has a unique lowercase `id`, a concise `title`, a `type`, and optionally `required` (default true).

```json
{
  "version": 1,
  "checks": [
    {
      "id": "tests", "title": "Run the real unit suite", "type": "command",
      "argv": ["@python", "-m", "unittest", "discover", "-s", "tests"],
      "timeout": 120, "contains": "Ran ", "reject_contains": "Ran 0 tests"
    },
    {
      "id": "build", "title": "Verify built artifact", "type": "file",
      "path": "dist/index.html", "min_bytes": 100
    },
    {
      "id": "server", "title": "Verify local endpoint", "type": "http",
      "url": "http://127.0.0.1:8000/health", "status": 200, "contains": "ok"
    },
    {
      "id": "hints", "title": "Review possible UI stubs", "type": "scan",
      "paths": ["src/index.html", "src/app.js"], "required": false
    },
    {
      "id": "interaction", "title": "Exercise the actual UI", "type": "manual",
      "procedure": "Click the Save button with valid and invalid input; observe the visible result and persistence."
    }
  ]
}
```

- **command:** `argv` is an array, not a shell string; optional `cwd` relative to root (defaults to `.`), `timeout` 1–1800 seconds (default 120), `expect_exit` 0–255 (default 0), `contains`/ `reject_contains` literal, case-sensitive UTF-8 output markers (max 4096 characters). `@python` substitutes the current Python executable. Commands execute with the invoking user's permissions; the runner is not a sandbox and does not make a project trustworthy. Do not place secrets on the command line. It does not run installations or start servers automatically. A Windows batch shim may be interpreted by Windows itself despite shell=False. Review commands before running.
- **file:** nonempty regular file by default (`min_bytes`, default 1), optional literal `contains` marker (only files up to 1 MiB). File SHA-256 is recorded for files up to 64 MiB.
- **http:** GET to explicit loopback HTTP URL/port only; no redirects, proxies, credentials or query strings. Optional expected `status` (default 200), `contains`, `timeout` (default 5 seconds; socket timeout). The response is bounded to 256 KiB; a missing marker in a truncated body is unverified. This isn't a substitute for real user interactions.
- **scan:** list of up to 100 explicit source-file paths, max 1 MiB each. Finds a few strong markers (`href="#"`, explicit unimplemented errors and TODO/FIXME implement markers). Reports path, line, rule only; false positives and false negatives are expected. A finding is review, not proof of defect.
- **manual:** procedure written in plain English, always unverified by the CLI. The agent must verify it with the available runtime/UI tools and record what actually happened separately, or state that it couldn't.

All paths are relative to the project; symlinks and traversal are rejected. Keep config and generated reports private unless you review the metadata. Raw stdout, stderr, response bodies, and file contents are never saved in reports. Evidence includes status, durations, byte counts, and relevant hashes; hashes don't prove correctness. Review `plan` before `run --execute`. The runner does not auto-execute anything upon installation. POSIX timed-out command process groups are cleaned up; Windows terminates the immediate process, not guaranteed descendants. Do not use checks that spawn long-lived background processes.

## Exit codes

| Action / result | Code |
| --- | --- |
| Plan validation or draft creation succeeded | 0 |
| All required automated checks pass | 0 |
| Any required check fails | 1 |
| Required manual/unavailable/review check, no required checks, invalid config, interruption or missing explicit execution consent | 2 |

Optional checks remain visible and never turn a required failure into success. Reports are independent run directories, checkpoints are refreshed after each check; completed reports are not overwritten across runs. Reports are evidence claims by this tool, not tamper-proof attestations. `status` only reads the most recent report.
