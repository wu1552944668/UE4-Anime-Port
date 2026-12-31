#!/usr/bin/env python3
"""Audit repository open-source hygiene before committing or pushing.

Ensures no game archives, UE4 binary assets (.pak/.sig/.uasset/.uexp),
third-party executables, or oversized files are tracked or unstaged in git.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

AES_HEX_KEY_RE = re.compile(r"0x[0-9a-fA-F]{64}")

FORBIDDEN_EXTENSIONS = {
    ".pak",
    ".sig",
    ".ucas",
    ".utoc",
    ".uasset",
    ".uexp",
    ".ubulk",
    ".umap",
    ".rar",
    ".zip",
    ".7z",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".blend",
    ".fbx",
    ".psk",
    ".psa",
    ".pmx",
    ".vrm",
    ".hca",
    ".awb",
    ".acb",
    ".docx",
    ".xlsx",
}

FORBIDDEN_PREFIXES = (
    "THE IDOLM@STER STARLIT SEASON/",
    "待移除/",
    "game/",
    "games/",
    "local_assets/",
    "runs/",
)

MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB


def list_candidate_files(repo_root: Path) -> list[str]:
    """List tracked + untracked (non-ignored) files via git."""
    res = subprocess.run(
        ["git", "-C", str(repo_root), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


def audit_repo(repo_root: Path) -> list[str]:
    violations: list[str] = []
    for rel in list_candidate_files(repo_root):
        norm = rel.replace("\\", "/")
        if norm == "ue4port.config.json":
            violations.append(f"Local machine config should not be tracked: {norm}")
        for prefix in FORBIDDEN_PREFIXES:
            if norm.startswith(prefix):
                violations.append(f"Forbidden directory exposed to git: {norm}")
        p = repo_root / rel
        ext = p.suffix.lower()
        if ext in FORBIDDEN_EXTENSIONS:
            violations.append(f"Forbidden extension ({ext}): {norm}")
        if p.exists() and p.is_file():
            size = p.stat().st_size
            if size > MAX_FILE_BYTES:
                violations.append(f"File exceeds {MAX_FILE_BYTES} bytes ({size}): {norm}")
            elif ext in {".py", ".json", ".md", ".txt", ".lua", ".bat", ".sh", ".yml", ".yaml"}:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                if AES_HEX_KEY_RE.search(txt):
                    violations.append(f"Potential 256-bit AES hex key leaked in tracked file: {norm}")
    return violations


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    violations = audit_repo(repo_root)
    if violations:
        print("HYGIENE AUDIT FAILED:")
        for v in violations:
            print(f"  - {v}")
        return 1
    print("HYGIENE AUDIT PASSED: zero forbidden assets, binaries, or oversized files exposed to git.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
