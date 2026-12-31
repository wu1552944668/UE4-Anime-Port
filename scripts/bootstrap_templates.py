#!/usr/bin/env python3
"""Bootstrap local_assets/base_templates/ from local game/mod paks (never stored in Git)."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def find_first_pak(search_roots: list[Path], filename_substring: str) -> Path | None:
    sub = filename_substring.lower()
    for root in search_roots:
        if not root.exists():
            continue
        for p in root.rglob("*.pak"):
            if sub in p.name.lower():
                return p
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract base parameter templates from local mods into local_assets/base_templates/.")
    parser.add_argument("--config", default="ue4port.config.json")
    args = parser.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"Config not found: {cfg_path}")
        return 1

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    repak = Path(cfg["tools"]["repak_exe"])
    uagui = Path(cfg["tools"]["uassetgui_cli_exe"])
    mods_dir = Path(cfg["game"]["mods_dir"])
    lib_dir = REPO_ROOT / "local_assets" / "asset_library"
    tpl_root = REPO_ROOT / "local_assets" / "base_templates"
    tpl_root.mkdir(parents=True, exist_ok=True)

    roots = [mods_dir, lib_dir]
    json_targets = [
        ("camera", "LowAngleCamera_Loose", "S4UPhotoModeConfig.uasset"),
        ("camera", "CCat_Fancam_TurnLeft", "S4UPhotoModeConfig.uasset"),
        ("bust_physics", "CCat_BustPhysics", "MD_PhysicsCharaBustParam.uasset"),
        ("body_type", "RE_body", "MD_BodyType.uasset"),
    ]

    tmp = tpl_root / "_bootstrap_tmp"
    done_tags: set[str] = set()
    for tag, pak_hint, uasset_name in json_targets:
        if tag in done_tags:
            continue
        pak = find_first_pak(roots, pak_hint)
        if not pak:
            continue
        unp = tmp / tag
        if unp.exists():
            shutil.rmtree(unp)
        unp.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(repak), "unpack", str(pak), "-o", str(unp)], check=True, capture_output=True)
        matches = list(unp.rglob(uasset_name))
        if not matches:
            continue
        src_u = matches[0]
        dst_dir = tpl_root / tag
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_u, dst_dir / src_u.name)
        if src_u.with_suffix(".uexp").exists():
            shutil.copy2(src_u.with_suffix(".uexp"), dst_dir / src_u.with_suffix(".uexp").name)
        subprocess.run(
            [str(uagui), "tojson", str(dst_dir / src_u.name), str(dst_dir / f"{src_u.stem}.json"), "VER_UE4_24"],
            check=True,
        )
        print(f"[OK] Bootstrapped {tag} -> {dst_dir / (src_u.stem + '.json')} (from {pak.name})")
        done_tags.add(tag)

    sys_targets = [
        ("skip_logo", "skipHeadsUpAndLogo"),
        ("unlock_stage", "Zpunlockmedleystages"),
        ("extra_options", "addOptionParameter"),
    ]
    for sub_tag, pak_hint in sys_targets:
        pak = find_first_pak(roots, pak_hint)
        if not pak:
            continue
        dst_dir = tpl_root / "system_ui" / sub_tag
        if dst_dir.exists():
            shutil.rmtree(dst_dir)
        dst_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(repak), "unpack", str(pak), "-o", str(dst_dir)], check=True, capture_output=True)
        print(f"[OK] Bootstrapped system_ui/{sub_tag} (from {pak.name})")

    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
