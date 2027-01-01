# ProofRun

<img src="assets/logo.svg" alt="ProofRun logo" width="90">

[![Tests](https://github.com/refonzy/proofrun/actions/workflows/tests.yml/badge.svg)](https://github.com/refonzy/proofrun/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Make "it works" mean something.**

ProofRun is an Agent Skill for coding assistants, with a dependency-free Python runner that records real checks. It helps you catch broken entry points, empty test suites, incomplete requirements and misleading completion claims before handoff.

<img src="assets/workflow.svg" alt="Four steps: define acceptance checks, run real tests, fix and retest, save the evidence" width="100%">

## Install the skill

Download the latest release or clone the repo, then install into a project where you want the skill available. Python 3.9 or later is required for the runner and installer. No API key or package installation is needed.

```sh
git clone https://github.com/refonzy/proofrun.git
cd proofrun

# Preview the destination (does not change files).
python3 install.py --agent codex --project /path/to/your/project

# Copy the skill into that project.
python3 install.py --agent codex --project /path/to/your/project --apply
```

| Client | Installer flag | Project skill folder |
| --- | --- | --- |
| [OpenAI Codex](https://developers.openai.com/codex/skills/) | `codex` | `.agents/skills/proofrun` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `claude` | `.claude/skills/proofrun` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `gemini` | `.gemini/skills/proofrun` |
| [Cursor](https://cursor.com/blog/agent-best-practices) | `cursor` | `.cursor/skills/proofrun` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/customizations/agent-skills) | `copilot` | `.github/skills/proofrun` |
| [OpenCode](https://opencode.ai/docs/skills/) | `opencode` | `.opencode/skills/proofrun` |
| Other [Agent Skills](https://agentskills.io/) clients | `universal` | `.agents/skills/proofrun` |

You can also copy the entire `skills/proofrun` directory manually to the appropriate skills directory. The installer is optional, never overwrites existing skills and makes no network requests. Restart/reload your agent if it doesn't discover the skill. For other assistants without skill support, copy the contents of [SKILL.md](skills/proofrun/SKILL.md) as project guidance and run the CLI manually.

This is a portable skill, not an official integration with each product. The folder conventions are documented; live client activation on every listed product has not been tested. Windows users can substitute `py -3` for `python3`.

### Ask your agent

> Use ProofRun to verify the changes against my requirements. Run the real entry point, fix in-scope failures, retest, and tell me exactly what you verified and what remains untested.

The agent can use the runner for repeatable checks and its own runtime tools for interactive tests. ProofRun does not give an agent extra permissions.

## Run without an AI

From this repository, try a small, real CLI fixture:

```sh
python3 skills/proofrun/scripts/proofrun.py --root examples/demo plan
python3 skills/proofrun/scripts/proofrun.py --root examples/demo run --execute
python3 skills/proofrun/scripts/proofrun.py --root examples/demo status
```

Expected result (from the included fixture):

```text
add: pass
invalid: pass
source: pass
PASS  .proofrun/<run-id>/report.json
```

For your own project, point `--root` at it and run `init` to create a **draft** `proofrun.json`. Review and edit the checks, run `plan`, then use `run --execute` when you trust the commands. See the [configuration reference](skills/proofrun/references/config.md).

### What the runner verifies

| Check | Evidence |
| --- | --- |
| Command | Exit code, elapsed time, expected/rejected output markers, output digest |
| File | Existence, size, optional expected content, bounded SHA-256 |
| Local HTTP | Actual loopback response status and optional body marker |
| Source scan | A few suspicious placeholder patterns, with file and line number |
| Manual | Explicitly unverified here; use agent/UI tools for real observations |

Every run writes independent JSON and Markdown reports to `.proofrun/<run-id>/`. It checkpoints after each check, so another agent can inspect the record without repeating the whole run. The exit codes are **0** required checks passed, **1** required check failed, and **2** incomplete/blocked/config error. Optional findings remain visible. A reported pass is not evidence of anything outside the specified checks.

## Safety and limitations

- Nothing runs on installation. Commands run **only** with `--execute`; review the exact plan first.
- No telemetry or hosted service. HTTP checks are restricted to loopback; arbitrary user-reviewed commands can still perform network or filesystem operations. ProofRun is not a sandbox.
- Reports omit raw command output, page bodies and absolute project paths. Check titles, filenames and metadata before sharing, and never put credentials in a check.
- Placeholder scans are deliberately conservative heuristics, not an AI-powered code audit. Real browser/native/game interaction is required when verifying those behaviors. Manual checks do not magically pass, and no test suite can prove a product has no bugs.
- No automatic code edits, downloads, extra permissions, background services or privileged actions. The **agent** may repair and retest within the user's authorized scope.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Core tests exercise real process execution, expected failure, timeout, output markers, bounded local HTTP, path validation, scan hints, report generation and non-overwriting installation. CI covers macOS, Windows and Linux with Python 3.9 and 3.12. The older Python release uses Ubuntu 22.04 because Ubuntu 26.04 has no Python 3.9 runner build. Tests run on main and pull requests; check the Actions tab for actual results.

MIT licensed. Initial development used AI coding assistance. Bug reports and small, reproducible improvements are welcome.
