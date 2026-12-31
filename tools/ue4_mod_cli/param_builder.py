"""Compile checked Maker categories into independent per-category Starlit Season .pak + .sig files.

Unified 6-category functional architecture:
  - 01_Camera    -> zz_01_Camera_<name>.pak
  - 02_Body_Skin -> zz_02_Body_Skin_<name>.pak
  - 03_Physics   -> zz_03_Physics_<name>.pak
  - 04_Costumes  -> (costume pack / scaffold workflow)
  - 05_Hair_Face -> (hair/face pack workflow)
  - 06_System_UI -> zz_06_System_UI_<name>.pak
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .staging import deploy_mod, pack_staging_dir
from .uasset_patcher import apply_patch_ops, json_to_uasset


def _finalize_category_pak(
    category: str,
    safe_name: str,
    stage_root: Path,
    build_root: Path,
    repak_exe: Path,
    template_sig: Path,
    mods_dir: Path | None,
    deploy: bool,
    built_assets: list[str],
    allow_orphan_uexp: bool = False,
) -> dict[str, Any]:
    pak_filename = f"zz_{category}_{safe_name}.pak"
    out_pak = build_root / pak_filename
    pack_staging_dir(
        staging_dir=stage_root,
        out_pak=out_pak,
        repak_exe=repak_exe,
        template_sig=template_sig,
        allow_orphan_uexp=allow_orphan_uexp,
    )
    deployed: list[str] = []
    if deploy and mods_dir:
        cat_mods_dir = mods_dir / category
        deployed = [str(p) for p in deploy_mod(out_pak, cat_mods_dir, template_sig=template_sig)]
    return {
        "category": category,
        "pak_name": pak_filename,
        "pak_path": str(out_pak),
        "sig_path": str(out_pak.with_suffix(".sig")),
        "pak_size_bytes": out_pak.stat().st_size,
        "built_assets": built_assets,
        "deployed_files": deployed,
    }


def build_maker_param_pak(
    params: dict[str, Any],
    base_templates_dir: Path,
    work_dir: Path,
    uassetgui_exe: Path,
    repak_exe: Path,
    template_sig: Path,
    mods_dir: Path | None = None,
    deploy: bool = False,
) -> dict[str, Any]:
    """Incrementally build independent .pak + .sig files for each checked Maker category."""
    if not uassetgui_exe.exists():
        raise FileNotFoundError(f"UAssetGUI.exe not found: {uassetgui_exe}")
    if not repak_exe.exists():
        raise FileNotFoundError(f"repak.exe not found: {repak_exe}")
    if not template_sig.exists():
        raise FileNotFoundError(f"Template .sig not found: {template_sig}")

    raw_name = str(params.get("name") or "MakerCustom").strip()
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in raw_name) or "MakerCustom"
    build_root = work_dir / "builds" / safe_name
    build_root.mkdir(parents=True, exist_ok=True)

    packages: list[dict[str, Any]] = []

    # 1. 01_Camera (S4UPhotoModeConfig)
    cam = params.get("camera") or {}
    cam_tpl = base_templates_dir / "camera" / "S4UPhotoModeConfig.json"
    if cam.get("enabled", False) and cam_tpl.exists():
        stage = build_root / "stage_01_Camera"
        if stage.exists():
            shutil.rmtree(stage)
        ops = [
            {"op": "set_property", "name": "LimitPitchDown", "value": float(cam.get("limit_pitch_down", -100.0))},
            {"op": "set_property", "name": "LimitPitchUp", "value": float(cam.get("limit_pitch_up", 100.0))},
            {"op": "set_property", "name": "LimitYaw", "value": float(cam.get("limit_yaw", 360.0))},
            {"op": "set_property", "name": "LimitZoomMax", "value": float(cam.get("limit_zoom_max", 250.0))},
            {"op": "set_property", "name": "CameraLocationLimitBottom", "value": float(cam.get("bottom_limit", -100.0))},
            {"op": "set_property", "name": "CameraTargetLimitBottom", "value": float(cam.get("bottom_limit", -100.0))},
            {"op": "set_property", "name": "FreeMoveLimitDistanceXY", "value": float(cam.get("free_move_xy", 500.0))},
            {"op": "set_property", "name": "FreeMoveLimitHeight", "value": float(cam.get("free_move_height", 500.0))},
            {"op": "set_property", "name": "DefaultFreeFocalLength", "value": float(cam.get("focal_length", 50.0))},
        ]
        doc = json.loads(cam_tpl.read_text(encoding="utf-8"))
        patched, _ = apply_patch_ops(doc, ops)
        pjson = build_root / "S4UPhotoModeConfig.patched.json"
        pjson.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        out_u = stage / "StarlitSeason" / "Content" / "Config" / "S4U" / "S4UPhotoModeConfig.uasset"
        json_to_uasset(uassetgui_exe, pjson, out_u)
        packages.append(
            _finalize_category_pak(
                "01_Camera", safe_name, stage, build_root, repak_exe, template_sig, mods_dir, deploy,
                ["Config/S4U/S4UPhotoModeConfig.uasset"],
            )
        )

    # 2. 02_Body_Skin (MD_BodyType)
    body = params.get("body") or {}
    body_tpl = base_templates_dir / "body_type" / "MD_BodyType.json"
    if body.get("enabled", False) and body_tpl.exists():
        stage = build_root / "stage_02_Body_Skin"
        if stage.exists():
            shutil.rmtree(stage)
        ops = [{"op": "scale_property", "name": "glamor", "factor": float(body.get("glamor_scale", 1.0))}]
        doc = json.loads(body_tpl.read_text(encoding="utf-8"))
        patched, _ = apply_patch_ops(doc, ops)
        pjson = build_root / "MD_BodyType.patched.json"
        pjson.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        out_u = stage / "StarlitSeason" / "Content" / "MD" / "Animation" / "MD_BodyType.uasset"
        json_to_uasset(uassetgui_exe, pjson, out_u)
        packages.append(
            _finalize_category_pak(
                "02_Body_Skin", safe_name, stage, build_root, repak_exe, template_sig, mods_dir, deploy,
                ["MD/Animation/MD_BodyType.uasset"],
            )
        )

    # 3. 03_Physics (MD_PhysicsCharaBustParam)
    phys = params.get("physics") or {}
    phys_tpl = base_templates_dir / "bust_physics" / "MD_PhysicsCharaBustParam.json"
    if phys.get("enabled", False) and phys_tpl.exists():
        stage = build_root / "stage_03_Physics"
        if stage.exists():
            shutil.rmtree(stage)
        ops = [
            {"op": "scale_property", "name": "Mass", "factor": float(phys.get("mass_scale", 1.0))},
            {"op": "scale_property", "name": "LinearDamping", "factor": float(phys.get("damping_scale", 1.0))},
            {"op": "scale_property", "name": "MaxLinearVelocity", "factor": float(phys.get("max_velocity_scale", 1.0))},
        ]
        doc = json.loads(phys_tpl.read_text(encoding="utf-8"))
        patched, _ = apply_patch_ops(doc, ops)
        pjson = build_root / "MD_PhysicsCharaBustParam.patched.json"
        pjson.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        out_u = stage / "StarlitSeason" / "Content" / "MD" / "Physics" / "MD_PhysicsCharaBustParam.uasset"
        json_to_uasset(uassetgui_exe, pjson, out_u)
        packages.append(
            _finalize_category_pak(
                "03_Physics", safe_name, stage, build_root, repak_exe, template_sig, mods_dir, deploy,
                ["MD/Physics/MD_PhysicsCharaBustParam.uasset"],
            )
        )

    # 4. 06_System_UI (skip_logo / unlock_stage / extra_options)
    sys_ui = params.get("system_ui") or {}
    sys_tpl_root = base_templates_dir / "system_ui"
    if sys_ui.get("enabled", False) and sys_tpl_root.exists():
        stage = build_root / "stage_06_System_UI"
        if stage.exists():
            shutil.rmtree(stage)
        copied: list[str] = []
        for flag, sub in [
            ("skip_logo", "skip_logo"),
            ("unlock_stage", "unlock_stage"),
            ("extra_options", "extra_options"),
        ]:
            if not sys_ui.get(flag, False):
                continue
            src_dir = sys_tpl_root / sub
            if not src_dir.exists():
                continue
            for f in src_dir.rglob("*"):
                if f.is_file():
                    rel = f.relative_to(src_dir)
                    dst = stage / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dst)
                    copied.append(str(rel).replace("\\", "/"))
        if copied:
            packages.append(
                _finalize_category_pak(
                    "06_System_UI", safe_name, stage, build_root, repak_exe, template_sig, mods_dir, deploy,
                    copied,
                    allow_orphan_uexp=True,
                )
            )

    if not packages:
        raise ValueError("没有勾选任何可生成的分类模块（请至少开启 镜头 / 身体 / 物理 / 系统 中的一项）。")

    return {
        "status": "ok",
        "package_count": len(packages),
        "packages": packages,
        "build_root": str(build_root),
    }
