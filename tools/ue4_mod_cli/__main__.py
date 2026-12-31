"""CLI entrypoint for `python -m tools.ue4_mod_cli`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .headless_cooker import run_headless_import_and_cook
from .mod_catalog import organize_mods_by_category, scan_mods_dir
from .pak_inspector import inspect_path
from .staging import deploy_mod, pack_staging_dir, validate_staging_dir
from .uasset_patcher import patch_json_file


def _load_config(config_path: str | None) -> dict:
    if not config_path:
        return {}
    p = Path(config_path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def cmd_inspect(args: argparse.Namespace) -> int:
    reports = inspect_path(Path(args.target))
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2, ensure_ascii=False))
        return 0
    for r in reports:
        sig_flag = "sig:OK" if r.has_sig else "sig:MISSING"
        cats = ",".join(r.categories)
        print(f"[{cats}] {r.pak_name} ({r.size_bytes:,} B, {sig_flag}) -> {len(r.assets)} asset refs")
        limit = args.limit
        for a in r.assets[:limit]:
            print(f"    {a}")
        if len(r.assets) > limit:
            print(f"    ... +{len(r.assets) - limit} more")
    return 0


def cmd_stage_check(args: argparse.Namespace) -> int:
    res = validate_staging_dir(Path(args.staging_dir), allow_material=args.allow_material)
    if args.json:
        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
    else:
        status = "PASS" if res.ok else "FAIL"
        print(f"[{status}] {res.staging_dir} ({res.asset_count} files)")
        for w in res.warnings:
            print(f"  WARN:  {w}")
        for e in res.errors:
            print(f"  ERROR: {e}")
    return 0 if res.ok else 1


def cmd_pack(args: argparse.Namespace) -> int:
    cfg = _load_config(args.config)
    tools_cfg = cfg.get("tools", {})
    game_cfg = cfg.get("game", {})

    repak_str = args.repak or tools_cfg.get("repak_exe", "")
    unrealpak_str = args.unrealpak or tools_cfg.get("unrealpak_exe", "")
    sig_str = args.sig or game_cfg.get("template_sig_path", "")

    out = pack_staging_dir(
        staging_dir=Path(args.staging_dir),
        out_pak=Path(args.out),
        repak_exe=Path(repak_str) if repak_str else None,
        unrealpak_exe=Path(unrealpak_str) if unrealpak_str else None,
        template_sig=Path(sig_str) if sig_str else None,
        allow_material=args.allow_material,
    )
    print(f"Packed: {out}")
    if sig_str:
        print(f"Paired sig: {out.with_suffix('.sig')}")
    return 0


def cmd_json_patch(args: argparse.Namespace) -> int:
    out_path = Path(args.out) if args.out else Path(args.input_json)
    changelog = patch_json_file(Path(args.input_json), Path(args.spec), out_path)
    print(f"Patched {out_path} ({len(changelog)} changes):")
    for line in changelog:
        print(f"  - {line}")
    return 0


def cmd_deploy(args: argparse.Namespace) -> int:
    cfg = _load_config(args.config)
    game_cfg = cfg.get("game", {})
    mods_dir_str = args.mods_dir or game_cfg.get("mods_dir", "")
    if not mods_dir_str:
        raise ValueError("Missing --mods-dir and game.mods_dir is not set in config.")
    sig_str = args.sig or game_cfg.get("template_sig_path", "")
    files = deploy_mod(
        source=Path(args.source),
        mods_dir=Path(mods_dir_str),
        template_sig=Path(sig_str) if sig_str else None,
    )
    print(f"Deployed {len(files)} file(s) to {mods_dir_str}:")
    for f in files:
        print(f"  - {f.name}")
    return 0


def cmd_mods_audit(args: argparse.Namespace) -> int:
    cfg = _load_config(args.config)
    mods_dir_str = args.mods_dir or cfg.get("game", {}).get("mods_dir", "")
    if not mods_dir_str:
        raise ValueError("Missing --mods-dir and game.mods_dir is not set in config.")
    data = scan_mods_dir(Path(mods_dir_str))
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    print(f"=== ~mods Audit: {data['mods_dir']} ===")
    print(f"Total: {data['total_mods']} | Enabled: {data['enabled_mods']} | Conflicts: {data['conflict_count']}")
    by_cat: dict[str, list[dict]] = {}
    for m in data["mods"]:
        by_cat.setdefault(m["category"], []).append(m)
    for cat in sorted(by_cat):
        label = data["categories"][cat]["label"]
        print(f"\n[{cat}] {label} ({len(by_cat[cat])})")
        for m in by_cat[cat]:
            st = "ON " if m["enabled"] else "OFF"
            cf = f" [CONFLICT:{len(m['conflicts'])}]" if m["conflicts"] else ""
            print(f"  ({st}) {m['rel_path']} -> {m['summary_zh']}{cf}")
    if data["conflicts"]:
        print("\n=== Top Conflicts (same .uasset modified by multiple enabled paks) ===")
        for c in data["conflicts"][:15]:
            print(f"  * {c['asset_desc_zh']} -> winner: {c['winner']} ({len(c['mod_names'])} mods)")
        if len(data["conflicts"]) > 15:
            print(f"  ... +{len(data['conflicts']) - 15} more asset conflicts")
    return 0


def cmd_toolbox(args: argparse.Namespace) -> int:
    from tools.toolbox_web.app import run_server

    run_server(Path(args.config), host=args.host, port=args.port, open_browser=args.open)
    return 0


def cmd_headless_cook(args: argparse.Namespace) -> int:
    cfg = _load_config(args.config)
    tools_cfg = cfg.get("tools", {})
    game_cfg = cfg.get("game", {})
    work_cfg = cfg.get("workspace", {})

    ue4_cmd = Path(args.ue4_cmd or tools_cfg.get("ue4_editor_cmd_exe", ""))
    uproj_cfg = args.host_dir or tools_cfg.get("ue4_project_uproject", "")
    if uproj_cfg and str(uproj_cfg).lower().endswith(".uproject"):
        host_dir = Path(uproj_cfg).parent
    elif uproj_cfg:
        host_dir = Path(uproj_cfg)
    else:
        host_dir = Path("local_assets/UE4_CookProject")

    repak_str = args.repak or tools_cfg.get("repak_exe", "")
    unrealpak_str = args.unrealpak or tools_cfg.get("unrealpak_exe", "")
    sig_str = args.sig or game_cfg.get("template_sig_path", "")
    work_dir = Path(work_cfg.get("work_dir", "./runs"))

    job_spec = json.loads(Path(args.job).read_text(encoding="utf-8"))
    res = run_headless_import_and_cook(
        job_spec=job_spec,
        ue4_editor_cmd_exe=ue4_cmd,
        host_project_dir=host_dir,
        work_dir=work_dir,
        out_pak=Path(args.out),
        repak_exe=Path(repak_str) if repak_str else None,
        unrealpak_exe=Path(unrealpak_str) if unrealpak_str else None,
        template_sig=Path(sig_str) if sig_str else None,
        allow_material=args.allow_material,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ue4-mod-cli",
        description="UE4-Anime-Port Phase 1 CLI for inspecting, validating, patching, and packing UE4 mods.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect .pak, .zip, or directory of mods.")
    p_ins.add_argument("target", help="Path to .pak, .zip, or directory.")
    p_ins.add_argument("--limit", type=int, default=20, help="Max asset lines per pak (default 20).")
    p_ins.add_argument("--json", action="store_true", help="Output JSON.")
    p_ins.set_defaults(func=cmd_inspect)

    p_chk = sub.add_parser("stage-check", help="Validate Starlit Season staging directory before packing.")
    p_chk.add_argument("staging_dir", help="Staging directory containing StarlitSeason/Content/...")
    p_chk.add_argument("--allow-material", action="store_true", help="Allow Material/ folder inside costume mods.")
    p_chk.add_argument("--json", action="store_true", help="Output JSON.")
    p_chk.set_defaults(func=cmd_stage_check)

    p_pk = sub.add_parser("pack", help="Validate and pack staging directory into .pak + .sig.")
    p_pk.add_argument("staging_dir", help="Staging directory containing StarlitSeason/Content/...")
    p_pk.add_argument("--out", required=True, help="Output .pak file path.")
    p_pk.add_argument("--sig", default="", help="Template .sig file to copy alongside output .pak.")
    p_pk.add_argument("--repak", default="", help="Path to repak.exe.")
    p_pk.add_argument("--unrealpak", default="", help="Path to UnrealPak.exe.")
    p_pk.add_argument("--config", default="ue4port.config.json", help="Optional ue4port.config.json.")
    p_pk.add_argument("--allow-material", action="store_true", help="Allow Material/ folder inside costume mods.")
    p_pk.set_defaults(func=cmd_pack)

    p_jp = sub.add_parser("json-patch", help="Apply declarative patch spec to UAssetGUI-exported JSON.")
    p_jp.add_argument("input_json", help="Input .json exported from UAssetGUI.")
    p_jp.add_argument("--spec", required=True, help="Patch specification JSON file.")
    p_jp.add_argument("--out", default="", help="Output JSON path (defaults to in-place).")
    p_jp.set_defaults(func=cmd_json_patch)

    p_dp = sub.add_parser("deploy", help="Deploy a .pak or .zip mod (+ .sig) into StarlitSeason ~mods.")
    p_dp.add_argument("source", help="Path to .pak or .zip mod archive.")
    p_dp.add_argument("--mods-dir", default="", help="Target ~mods directory (defaults to config game.mods_dir).")
    p_dp.add_argument("--sig", default="", help="Fallback template .sig if missing.")
    p_dp.add_argument("--config", default="ue4port.config.json", help="Optional ue4port.config.json.")
    p_dp.set_defaults(func=cmd_deploy)

    p_au = sub.add_parser("mods-audit", help="Categorize, explain, and detect conflicts in ~mods.")
    p_au.add_argument("--mods-dir", default="", help="Target ~mods directory (defaults to config game.mods_dir).")
    p_au.add_argument("--config", default="ue4port.config.json", help="Optional ue4port.config.json.")
    p_au.add_argument("--json", action="store_true", help="Output JSON.")
    p_au.set_defaults(func=cmd_mods_audit)

    p_tb = sub.add_parser("toolbox", help="Launch local Web Toolbox UI for Mod Management & Parameter Studio.")
    p_tb.add_argument("--config", default="ue4port.config.json", help="Path to ue4port.config.json.")
    p_tb.add_argument("--host", default="127.0.0.1")
    p_tb.add_argument("--port", type=int, default=8765)
    p_tb.add_argument("--open", action="store_true", help="Open in default browser.")
    p_tb.set_defaults(func=cmd_toolbox)

    p_hc = sub.add_parser("headless-cook", help="Headless UE 4.24 FBX/TGA import -> Cook -> strip -> repak + .sig.")
    p_hc.add_argument("--job", required=True, help="Import/Cook job specification JSON.")
    p_hc.add_argument("--out", required=True, help="Output .pak path.")
    p_hc.add_argument("--host-dir", default="", help="Host UE 4.24 project directory (defaults to local_assets/UE4_CookProject).")
    p_hc.add_argument("--ue4-cmd", default="", help="Override UE4Editor-Cmd.exe path.")
    p_hc.add_argument("--repak", default="", help="Override repak.exe path.")
    p_hc.add_argument("--unrealpak", default="", help="Override UnrealPak.exe path.")
    p_hc.add_argument("--sig", default="", help="Override template .sig path.")
    p_hc.add_argument("--config", default="ue4port.config.json", help="Path to ue4port.config.json.")
    p_hc.add_argument("--allow-material", action="store_true", help="Keep costume Material/ directory.")
    p_hc.set_defaults(func=cmd_headless_cook)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
