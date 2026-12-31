"""Compile Maker parameters (Camera, Bust Physics, BodyType) into a real Starlit Season .pak + .sig."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .staging import deploy_mod, pack_staging_dir
from .uasset_patcher import apply_patch_ops, json_to_uasset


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
    """Compile real S4UPhotoModeConfig, MD_PhysicsCharaBustParam, and MD_BodyType into one .pak + .sig."""
    if not uassetgui_exe.exists():
        raise FileNotFoundError(f"UAssetGUI.exe not found: {uassetgui_exe}")
    if not repak_exe.exists():
        raise FileNotFoundError(f"repak.exe not found: {repak_exe}")
    if not template_sig.exists():
        raise FileNotFoundError(f"Template .sig not found: {template_sig}")

    raw_name = str(params.get("name") or "MakerCustom").strip()
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in raw_name) or "MakerCustom"
    pak_filename = f"zz_UE4AnimePort_{safe_name}.pak"

    build_root = work_dir / "builds" / safe_name
    stage_root = build_root / "stage"
    if stage_root.exists():
        shutil.rmtree(stage_root)
    (stage_root / "StarlitSeason" / "Content").mkdir(parents=True, exist_ok=True)

    summary_changes: dict[str, list[str]] = {}
    built_assets: list[str] = []

    # 1. Camera (S4UPhotoModeConfig)
    cam = params.get("camera") or {}
    cam_tpl = base_templates_dir / "camera" / "S4UPhotoModeConfig.json"
    if cam.get("enabled", True) and cam_tpl.exists():
        ops = [
            {"op": "set_property", "name": "LimitPitchDown", "value": float(cam.get("limit_pitch_down", -100.0))},
            {"op": "set_property", "name": "LimitPitchUp", "value": float(cam.get("limit_pitch_up", 100.0))},
            {"op": "set_property", "name": "LimitYaw", "value": float(cam.get("limit_yaw", 360.0))},
            {"op": "set_property", "name": "LimitZoomMax", "value": float(cam.get("limit_zoom_max", 250.0))},
            {
                "op": "set_property",
                "name": "CameraLocationLimitBottom",
                "value": float(cam.get("bottom_limit", -100.0)),
            },
            {
                "op": "set_property",
                "name": "CameraTargetLimitBottom",
                "value": float(cam.get("bottom_limit", -100.0)),
            },
            {
                "op": "set_property",
                "name": "FreeMoveLimitDistanceXY",
                "value": float(cam.get("free_move_xy", 500.0)),
            },
            {
                "op": "set_property",
                "name": "FreeMoveLimitHeight",
                "value": float(cam.get("free_move_height", 500.0)),
            },
            {
                "op": "set_property",
                "name": "DefaultFreeFocalLength",
                "value": float(cam.get("focal_length", 50.0)),
            },
        ]
        doc = json.loads(cam_tpl.read_text(encoding="utf-8"))
        patched, log = apply_patch_ops(doc, ops)
        patched_json = build_root / "S4UPhotoModeConfig.patched.json"
        patched_json.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        out_uasset = stage_root / "StarlitSeason" / "Content" / "Config" / "S4U" / "S4UPhotoModeConfig.uasset"
        json_to_uasset(uassetgui_exe, patched_json, out_uasset)
        summary_changes["S4UPhotoModeConfig"] = log
        built_assets.append("Config/S4U/S4UPhotoModeConfig.uasset")

    # 2. Bust Physics (MD_PhysicsCharaBustParam)
    phys = params.get("physics") or {}
    phys_tpl = base_templates_dir / "bust_physics" / "MD_PhysicsCharaBustParam.json"
    if phys.get("enabled", True) and phys_tpl.exists():
        mass_scale = float(phys.get("mass_scale", 1.0))
        damp_scale = float(phys.get("damping_scale", 1.0))
        vel_scale = float(phys.get("max_velocity_scale", 1.0))
        ops = [
            {"op": "scale_property", "name": "Mass", "factor": mass_scale},
            {"op": "scale_property", "name": "LinearDamping", "factor": damp_scale},
            {"op": "scale_property", "name": "MaxLinearVelocity", "factor": vel_scale},
        ]
        doc = json.loads(phys_tpl.read_text(encoding="utf-8"))
        patched, log = apply_patch_ops(doc, ops)
        patched_json = build_root / "MD_PhysicsCharaBustParam.patched.json"
        patched_json.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        out_uasset = stage_root / "StarlitSeason" / "Content" / "MD" / "Physics" / "MD_PhysicsCharaBustParam.uasset"
        json_to_uasset(uassetgui_exe, patched_json, out_uasset)
        summary_changes["MD_PhysicsCharaBustParam"] = log[:12]
        built_assets.append("MD/Physics/MD_PhysicsCharaBustParam.uasset")

    # 3. Body Type (MD_BodyType -> glamor)
    body = params.get("body") or {}
    body_tpl = base_templates_dir / "body_type" / "MD_BodyType.json"
    if body.get("enabled", True) and body_tpl.exists():
        glamor_scale = float(body.get("glamor_scale", 1.0))
        ops = [{"op": "scale_property", "name": "glamor", "factor": glamor_scale}]
        doc = json.loads(body_tpl.read_text(encoding="utf-8"))
        patched, log = apply_patch_ops(doc, ops)
        patched_json = build_root / "MD_BodyType.patched.json"
        patched_json.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
        out_uasset = stage_root / "StarlitSeason" / "Content" / "MD" / "Animation" / "MD_BodyType.uasset"
        json_to_uasset(uassetgui_exe, patched_json, out_uasset)
        summary_changes["MD_BodyType"] = log[:12]
        built_assets.append("MD/Animation/MD_BodyType.uasset")

    if not built_assets:
        raise ValueError("No parameter modules enabled or base templates missing under local_assets/base_templates/.")

    out_pak = build_root / pak_filename
    pack_staging_dir(
        staging_dir=stage_root,
        out_pak=out_pak,
        repak_exe=repak_exe,
        template_sig=template_sig,
    )

    deployed_files: list[str] = []
    if deploy and mods_dir:
        deployed_files = [str(p) for p in deploy_mod(out_pak, mods_dir, template_sig=template_sig)]

    return {
        "status": "ok",
        "pak_path": str(out_pak),
        "sig_path": str(out_pak.with_suffix(".sig")),
        "pak_size_bytes": out_pak.stat().st_size,
        "built_assets": built_assets,
        "deployed_files": deployed_files,
        "change_counts": {k: len(v) for k, v in summary_changes.items()},
    }
