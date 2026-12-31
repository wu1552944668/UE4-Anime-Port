#!/usr/bin/env python3
"""Install local Git pre-commit and pre-push hooks enforcing open-source asset hygiene."""

from __future__ import annotations

import stat
from pathlib import Path

HOOK_BODY = """#!/bin/sh
set -e
echo "[UE4-Anime-Port] Running open-source asset hygiene audit..."
python scripts/audit_open_source_hygiene.py
"""


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    hooks_dir = repo_root / ".git" / "hooks"
    if not hooks_dir.exists():
        print(".git/hooks directory not found.")
        return 1

    for hook_name in ("pre-commit", "pre-push"):
        hp = hooks_dir / hook_name
        hp.write_text(HOOK_BODY, encoding="utf-8", newline="\n")
        hp.chmod(hp.stat().st_mode | stat.S_IEXEC)
        print(f"Installed Git hook: {hp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
