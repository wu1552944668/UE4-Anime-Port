#!/usr/bin/env python3
"""Verify local environment and external tool paths for UE4-Anime-Port."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


def check_path(label: str, raw_path: str, required: bool = False) -> tuple[bool, str]:
    if not raw_path:
        status = "MISSING (required)" if required else "UNSET (optional)"
        return (not required), f"  [{status:18}] {label}"
    p = Path(raw_path)
    if p.exists():
        return True, f"  [{'OK':18}] {label} -> {p}"
    status = "NOT FOUND (req)" if required else "NOT FOUND (opt)"
    return (not required), f"  [{status:18}] {label} -> {p}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check UE4-Anime-Port environment prerequisites.")
    parser.add_argument(
        "--config",
        default="ue4port.config.json",
        help="Path to local config JSON (defaults to ue4port.config.json).",
    )
    args = parser.parse_args()

    print(f"Python: {sys.version.split()[0]}")
    git_bin = shutil.which("git")
    print(f"Git:    {git_bin or 'NOT FOUND'}")

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        fallback = Path("ue4port.config.example.json")
        print(f"\nConfig '{cfg_path}' not found.")
        if fallback.exists():
            print(f"Copy '{fallback}' to '{cfg_path}' and fill in your local tool paths.")
        return 1

    with cfg_path.open("r", encoding="utf-8") as f:
        cfg = json.load(f)

    all_ok = True
    print("\n=== Game Paths ===")
    game = cfg.get("game", {})
    for key, req in [("game_root", False), ("paks_dir", False), ("mods_dir", False), ("template_sig_path", False)]:
        ok, line = check_path(f"game.{key}", str(game.get(key, "")), required=req)
        print(line)
        all_ok = all_ok and ok

    print("\n=== External Tools ===")
    tools = cfg.get("tools", {})
    for key in [
        "blender_exe",
        "ue4_editor_cmd_exe",
        "ue4_project_uproject",
        "repak_exe",
        "unrealpak_exe",
        "uassetgui_cli_exe",
        "umodel_exe",
        "ue4ss_dir",
    ]:
        ok, line = check_path(f"tools.{key}", str(tools.get(key, "")), required=False)
        print(line)
        all_ok = all_ok and ok

    print("\n=== MCP Queue ===")
    mcp = cfg.get("mcp", {})
    _, line = check_path("mcp.queue_dir", str(mcp.get("queue_dir", "")), required=False)
    print(line)

    print("\nEnvironment check complete.")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
