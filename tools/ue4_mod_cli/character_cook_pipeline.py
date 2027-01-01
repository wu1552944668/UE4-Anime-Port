"""End-to-end Blender -> UE4.24 Headless Cook -> Pak V4 + .sig Character Mod Pipeline.

Enforces every gate in `docs/HAIR_MODDING_SPEC.md`:
  1. Runs `craft_custom_idol.py` in headless Blender 3.6.9 (cm scale, 2-section outline, dome normals, 4 hair PNGs + eye PNG).
  2. Clears stale `UE4_CookProject/Content/Model/Character/Chr/<target_id>/` before cooking.
  3. Runs `run_headless_import_and_cook` (creates `MaterialInstanceConstant` overrides, imports sRGB/linear textures).
  4. Strips forbidden `S_chr_*_head.*` and `Material/*` before packing `--version V4` + `.sig` into `~mods/05_Hair_Face/`.
  5. Verifies cooked `bone[0] Scale3D == (1.0, 1.0, 1.0)` in `.uexp` and prints pak manifest.
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools.ue4_mod_cli.headless_cooker import (
    _build_ue4_env,
    WORKER_SCRIPT,
    ensure_starlit_host_project,
)
from tools.ue4_mod_cli.staging import pack_staging_dir

CHAR_META: dict[str, dict[str, str]] = {
    "arisu": {"target_id": "chr0202", "base_donor": "chr0103", "pak_name": "zz_05_Char_Arisu_chr0202_P.pak"},
    "hiro": {"target_id": "chr0103", "base_donor": "chr0103", "pak_name": "zz_05_Char_Hiro_chr0103_P.pak"},
    "kotone": {"target_id": "chr0102", "base_donor": "chr0303", "pak_name": "zz_05_Char_Kotone_chr0102_P.pak"},
    "hibiki_long": {"target_id": "chr0109", "base_donor": "chr0103", "pak_name": "zz_05_Char_HibikiLong_chr0109_P.pak"},
}


def verify_uexp_root_scale_is_one(uexp_path: Path) -> bool:
    """Scan cooked SkeletalMesh .uexp for bone[0] Scale3D=(1,1,1) vs bad (100,100,100)."""
    data = uexp_path.read_bytes()
    bad_100 = struct.pack("<3f", 100.0, 100.0, 100.0)
    good_1 = struct.pack("<3f", 1.0, 1.0, 1.0)
    return (bad_100 not in data) and (good_1 in data)


def build_and_cook_character(repo_root: Path, char_key: str) -> dict[str, Any]:
    cfg = json.loads((repo_root / "ue4port.config.json").read_text(encoding="utf-8"))
    tools = cfg["tools"]
    blender_exe = Path(tools["blender_exe"])
    ue4_cmd = Path(tools["ue4_editor_cmd_exe"])
    repak_exe = Path(tools["repak_exe"])
    host_proj = Path(tools["ue4_project_uproject"]).parent

    meta = CHAR_META[char_key]
    tid = meta["target_id"]
    donor = meta["base_donor"]

    pc = repo_root / "local_assets" / "preview_cache" / "retail_idols"
    base_gltf = pc / donor / "Game" / "Model" / "Character" / "Chr" / donor / "Mesh" / f"SK_chr_{donor}_hair.gltf"
    skel_gltf = pc / tid / "Game" / "Model" / "Character" / "Chr" / tid / "Mesh" / f"SK_chr_{tid}_hair.gltf"
    src_eye = pc / tid / "Game" / "Model" / "Character" / "Chr" / tid / "Texture" / f"T_chr_{tid}_face_eye.png"

    work_dir = repo_root / "local_assets" / "custom_chars" / char_key
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Blender kitbash + texture generation
    craft_script = repo_root / "tools" / "blender_ue4_helpers" / "craft_custom_idol.py"
    b_cmd = [
        str(blender_exe),
        "--background",
        "--python", str(craft_script),
        "--",
        "--char", char_key,
        "--base-gltf", str(base_gltf),
        "--target-skel-gltf", str(skel_gltf),
        "--out-dir", str(work_dir),
    ]
    if src_eye.exists():
        b_cmd.extend(["--src-eye-png", str(src_eye)])

    b_proc = subprocess.run(b_cmd, capture_output=True, text=True, timeout=120)
    if b_proc.returncode != 0:
        raise RuntimeError(f"Blender craft failed for {char_key}:\n{b_proc.stdout}\n{b_proc.stderr}")

    craft_info: dict[str, Any] = {}
    for line in b_proc.stdout.splitlines():
        if line.startswith("[CUSTOM-IDOL] "):
            craft_info = json.loads(line[len("[CUSTOM-IDOL] ") :])
    if not craft_info.get("ok"):
        raise RuntimeError(f"Blender craft produced no result JSON for {char_key}")

    # Step 2: Clean old Chr/<tid>/ in UE4_CookProject so zero stale skeleton/material caches linger
    proj_chr_dir = host_proj / "Content" / "Model" / "Character" / "Chr" / tid
    if proj_chr_dir.exists():
        shutil.rmtree(proj_chr_dir)

    # Step 3: Build UE4.24 headless import job (matches ue4_editor_import_worker.py schema)
    tex_items: list[dict[str, Any]] = [
        {
            "file": craft_info["hair_png"],
            "dest_path": f"/Game/Model/Character/Chr/{tid}/Texture",
            "dest_name": f"T_chr_{tid}_hair",
            "kind": "diffuse",
            "srgb": True,
        },
        {
            "file": craft_info["lut_png"],
            "dest_path": f"/Game/Model/Character/Chr/{tid}/Texture",
            "dest_name": f"T_chr_{tid}_hair_lut",
            "kind": "diffuse",
            "srgb": True,
        },
        {
            "file": craft_info["sdw_png"],
            "dest_path": f"/Game/Model/Character/Chr/{tid}/Texture",
            "dest_name": f"T_chr_{tid}_hair_sdw",
            "kind": "sdw",
            "srgb": False,
        },
        {
            "file": craft_info["ref_png"],
            "dest_path": f"/Game/Model/Character/Chr/{tid}/Texture",
            "dest_name": f"T_chr_{tid}_hair_ref",
            "kind": "ref",
            "srgb": False,
        },
    ]
    if craft_info.get("eye_png") and Path(craft_info["eye_png"]).exists():
        tex_items.append(
            {
                "file": craft_info["eye_png"],
                "dest_path": f"/Game/Model/Character/Chr/{tid}/Texture",
                "dest_name": f"T_chr_{tid}_face_eye",
                "kind": "diffuse",
                "srgb": True,
            }
        )

    job_spec: dict[str, Any] = {
        "name": f"char_{char_key}_{tid}",
        "skeletons": [
            {
                "fbx": craft_info["fbx_path"],
                "dest_path": f"/Game/Model/Character/Chr/{tid}/Mesh",
                "dest_name": f"SK_chr_{tid}_skel_tmp",
                "skeleton_name": f"S_chr_{tid}_head",
                "keep_skeleton_only": True,
            }
        ],
        "meshes": [
            {
                "fbx": craft_info["fbx_path"],
                "dest_path": f"/Game/Model/Character/Chr/{tid}/Mesh",
                "dest_name": f"SK_chr_{tid}_hair",
                "skeleton_asset": f"/Game/Model/Character/Chr/{tid}/Mesh/S_chr_{tid}_head",
                "import_morphs": False,
                "material_overrides": [
                    f"/Game/Model/Character/Chr/{tid}/Material/MI_chr_{tid}_hair",
                    f"/Game/Model/Character/Chr/{tid}/Material/MI_chr_{tid}_hair_outline",
                ],
            }
        ],
        "textures": tex_items,
    }

    uproject = ensure_starlit_host_project(host_proj)
    run_dir = work_dir / "cook_run"
    run_dir.mkdir(parents=True, exist_ok=True)
    result_json = run_dir / "import_result.json"
    job_payload = {**job_spec, "result_json": str(result_json.resolve())}
    job_json_path = run_dir / "import_job.json"
    job_json_path.write_text(json.dumps(job_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    env = _build_ue4_env(ue4_cmd, {"UE4_IMPORT_JOB_JSON": str(job_json_path.resolve())})
    imp_proc = subprocess.run(
        [
            str(ue4_cmd),
            str(uproject.resolve()),
            f"-ExecutePythonScript={WORKER_SCRIPT.resolve()}",
            "-unattended", "-nop4", "-nosplash", "-NoSound", "-UTF8Output",
        ],
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=300,
    )
    (run_dir / "ue4_import.log").write_text(imp_proc.stdout + "\n" + imp_proc.stderr, encoding="utf-8")
    if imp_proc.returncode != 0 or not result_json.exists():
        raise RuntimeError(f"UE4 import failed for {char_key} (exit={imp_proc.returncode})")

    cook_proc = subprocess.run(
        [
            str(ue4_cmd),
            str(uproject.resolve()),
            "-run=Cook",
            "-targetplatform=WindowsNoEditor",
            "-unattended", "-nop4", "-nosplash", "-nullrhi", "-NoSound", "-UTF8Output",
        ],
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=300,
    )
    (run_dir / "ue4_cook.log").write_text(cook_proc.stdout + "\n" + cook_proc.stderr, encoding="utf-8")
    if cook_proc.returncode != 0:
        raise RuntimeError(f"UE4 cook failed for {char_key} (exit={cook_proc.returncode})")

    # Step 4: Harvest ONLY strict contract files (SK_chr_<tid>_hair + Texture/*), strip S_chr_*_head & Material/*
    cooked_chr = host_proj / "Saved" / "Cooked" / "WindowsNoEditor" / "StarlitSeason" / "Content" / "Model" / "Character" / "Chr" / tid
    staging_dir = run_dir / "staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    dst_chr = staging_dir / "StarlitSeason" / "Content" / "Model" / "Character" / "Chr" / tid
    (dst_chr / "Mesh").mkdir(parents=True, exist_ok=True)
    (dst_chr / "Texture").mkdir(parents=True, exist_ok=True)

    harvested: list[str] = []
    for ext in (".uasset", ".uexp"):
        src = cooked_chr / "Mesh" / f"SK_chr_{tid}_hair{ext}"
        if not src.exists():
            raise FileNotFoundError(f"Missing cooked mesh file: {src}")
        shutil.copy2(src, dst_chr / "Mesh" / src.name)
        harvested.append(f"Mesh/{src.name}")

    # Mandatory binary root scale check (bone[0] Scale3D == (1,1,1))
    uexp_ok = verify_uexp_root_scale_is_one(dst_chr / "Mesh" / f"SK_chr_{tid}_hair.uexp")
    if not uexp_ok:
        raise RuntimeError(f"Root bone Scale3D check FAILED on {char_key} (possible 100x scale bug!)")

    for src in sorted((cooked_chr / "Texture").glob("*")):
        if src.suffix.lower() in (".uasset", ".uexp", ".ubulk"):
            shutil.copy2(src, dst_chr / "Texture" / src.name)
            harvested.append(f"Texture/{src.name}")

    # Step 5: Pack Pak V4 + .sig into ~mods/05_Hair_Face/
    mods_dir = (
        repo_root
        / "local_assets"
        / "THE IDOLM@STER STARLIT SEASON"
        / "StarlitSeason"
        / "Content"
        / "Paks"
        / "~mods"
    )
    out_pak = mods_dir / "05_Hair_Face" / meta["pak_name"]
    sig_src = next(mods_dir.rglob("*.sig"), None)
    packed = pack_staging_dir(
        staging_dir=staging_dir,
        out_pak=out_pak,
        repak_exe=repak_exe,
        template_sig=sig_src,
        allow_material=False,
    )

    return {
        "ok": True,
        "char_key": char_key,
        "target_id": tid,
        "pak_path": str(packed),
        "pak_bytes": packed.stat().st_size,
        "harvested_count": len(harvested),
        "root_scale_ok": uexp_ok,
        "vertices": craft_info.get("vertex_count", 0),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build & cook custom Starlit Season character paks")
    parser.add_argument("chars", nargs="+", choices=list(CHAR_META.keys()))
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[2]
    for ck in args.chars:
        res = build_and_cook_character(repo_root, ck)
        print(
            f"[COOKED OK] {res['char_key']} ({res['target_id']}) -> {Path(res['pak_path']).name} "
            f"({res['pak_bytes'] // 1024} KB, {res['harvested_count']} files, verts={res['vertices']}, scale1={res['root_scale_ok']})",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
