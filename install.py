#!/usr/bin/env python3
"""Copy the portable skill to a selected project directory; no network or overwrite."""
import argparse
import shutil
import sys
from pathlib import Path

TARGETS = {
    "universal": ".agents/skills",
    "codex": ".agents/skills",
    "claude": ".claude/skills",
    "gemini": ".gemini/skills",
    "cursor": ".cursor/skills",
    "copilot": ".github/skills",
    "opencode": ".opencode/skills",
}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--agent", choices=TARGETS, default="universal")
    p.add_argument("--project", default=".", help="existing project directory")
    p.add_argument("--apply", action="store_true", help="copy skill; without this flag, preview only")
    args = p.parse_args(argv)
    try:
        root = Path(args.project).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("project is not a directory")
        relative = Path(TARGETS[args.agent]) / "proofrun"
        target = root / relative
        for i in range(1, len(relative.parts)+1):
            if (root / Path(*relative.parts[:i])).is_symlink():
                raise ValueError("refusing a symlink in the install path")
        if target.exists():
            raise ValueError("skill already exists; review/update it manually")
        source = Path(__file__).resolve().parent / "skills" / "proofrun"
        if not (source / "SKILL.md").is_file():
            raise ValueError("skill directory missing from this distribution")
        print(f"{'Install' if args.apply else 'Would install'}: {target}")
        if args.apply:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            print("Add --apply to copy. No files changed.")
        return 0
    except (OSError, ValueError) as e:
        print(f"ProofRun install: {e}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
