"""Headless UE 4.24 FBX/Texture Importer, Cooker, Forbidden-Folder Stripper, and .pak/.sig Packager."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .staging import pack_staging_dir

WORKER_SCRIPT = Path(__file__).resolve().parent / "ue4_editor_import_worker.py"

UPROJECT_TEMPLATE: dict[str, Any] = {
    "FileVersion": 3,
    "EngineAssociation": "4.24",
    "Category": "",
    "Description": "Minimal headless UE 4.24 cook host project for Starlit Season modding.",
    "Plugins": [
        {"Name": "PythonScriptPlugin", "Enabled": True},
        {"Name": "EditorScriptingUtilities", "Enabled": True},
    ],
}

DEFAULT_ENGINE_INI = """[/Script/Engine.RendererSettings]
r.AllowStaticLighting=False

[/Script/UnrealEd.CookerSettings]
bCookOnTheFlyForLaunchOn=False
"""


def _build_ue4_env(ue4_editor_cmd_exe: Path, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Ensure 64-bit DirectX AppLocal DLLs exist in Engine/Binaries/Win64 (UE4 PushDllDirectory ignores PATH)."""
    import struct

    env = os.environ.copy()
    win64_dir = ue4_editor_cmd_exe.resolve().parent
    engine_root = win64_dir.parent.parent
    tp = engine_root / "Binaries" / "ThirdParty"
    cand_dirs = [
        tp / "AppLocalDependencies" / "Win64" / "DirectX",
        tp / "AppLocalDependencies" / "Win64" / "Microsoft.VC.CRT",
        tp / "Windows" / "DirectX" / "x64",
    ]
    for src_dir in cand_dirs:
        if not src_dir.exists():
            continue
        for dll in src_dir.glob("*.dll"):
            dst = win64_dir / dll.name
            if not dst.exists():
                raw = dll.read_bytes()
                pe_off = struct.unpack_from("<I", raw, 0x3C)[0]
                if struct.unpack_from("<H", raw, pe_off + 4)[0] == 0x8664:
                    shutil.copy2(dll, dst)
    env["PATH"] = str(win64_dir) + os.pathsep + env.get("PATH", "")
    if extra_env:
        env.update(extra_env)
    return env


def ensure_starlit_host_project(project_dir: Path) -> Path:
    """Create or verify a minimal StarlitSeason.uproject with PythonScriptPlugin & EditorScriptingUtilities enabled.

    Naming the project `StarlitSeason.uproject` guarantees cooked package paths natively match
    `/StarlitSeason/Content/...` required by THE IDOLM@STER STARLIT SEASON.
    """
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "Content").mkdir(exist_ok=True)
    cfg_dir = project_dir / "Config"
    cfg_dir.mkdir(exist_ok=True)

    uproject_path = project_dir / "StarlitSeason.uproject"
    if not uproject_path.exists():
        uproject_path.write_text(json.dumps(UPROJECT_TEMPLATE, indent=2), encoding="utf-8")

    engine_ini = cfg_dir / "DefaultEngine.ini"
    if not engine_ini.exists():
        engine_ini.write_text(DEFAULT_ENGINE_INI, encoding="utf-8")

    return uproject_path


def harvest_cooked_to_staging(
    cooked_content_dir: Path,
    staging_dir: Path,
    include_subpaths: list[str] | None = None,
    allow_material: bool = False,
) -> list[str]:
    """Copy cooked .uasset/.uexp/.ubulk into <staging_dir>/StarlitSeason/Content/, stripping Base/ and Material/."""
    if not cooked_content_dir.exists():
        raise FileNotFoundError(f"Cooked Content directory not found: {cooked_content_dir}")

    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    dest_content = staging_dir / "StarlitSeason" / "Content"
    dest_content.mkdir(parents=True, exist_ok=True)

    norm_filters = [s.strip("/\\").replace("\\", "/").lower() for s in (include_subpaths or []) if s.strip()]
    copied: list[str] = []

    for src in sorted(cooked_content_dir.rglob("*")):
        if not src.is_file():
            continue
        if src.suffix.lower() not in {".uasset", ".uexp", ".ubulk"}:
            continue

        rel = src.relative_to(cooked_content_dir)
        rel_posix = str(rel).replace("\\", "/")
        rel_low = rel_posix.lower()
        parts_low = [p.lower() for p in rel.parts]

        # Skip engine/project metadata assets outside requested subpaths
        if norm_filters and not any(rel_low.startswith(flt) for flt in norm_filters):
            continue

        # Hard Starlit Season Rule 1: Never ship Base skeleton directory
        if len(parts_low) >= 4 and parts_low[:4] == ["model", "character", "body", "base"]:
            continue

        # Hard Starlit Season Rule 2: Strip costume Material directory unless explicitly allowed
        if (
            not allow_material
            and len(parts_low) >= 6
            and parts_low[:4] == ["model", "character", "body", "cos"]
            and "material" in parts_low[4:]
        ):
            continue

        dst = dest_content / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(rel_posix)

    return copied


def run_headless_import_and_cook(
    job_spec: dict[str, Any],
    ue4_editor_cmd_exe: Path,
    host_project_dir: Path,
    work_dir: Path,
    out_pak: Path,
    repak_exe: Path | None = None,
    unrealpak_exe: Path | None = None,
    template_sig: Path | None = None,
    allow_material: bool = False,
) -> dict[str, Any]:
    """End-to-end headless UE 4.24 FBX/TGA import -> Cook -> strip Base/Material -> repak + .sig."""
    if not ue4_editor_cmd_exe.exists():
        raise FileNotFoundError(f"UE4Editor-Cmd.exe not found: {ue4_editor_cmd_exe}")

    uproject = ensure_starlit_host_project(host_project_dir)
    job_name = str(job_spec.get("name") or out_pak.stem).strip() or "cook_job"
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in job_name)
    run_dir = work_dir / "cook_runs" / safe_name
    run_dir.mkdir(parents=True, exist_ok=True)

    result_json = run_dir / "import_result.json"
    job_payload = {**job_spec, "result_json": str(result_json.resolve())}
    job_json_path = run_dir / "import_job.json"
    job_json_path.write_text(json.dumps(job_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Step 1: Headless Editor Python Import
    env = _build_ue4_env(ue4_editor_cmd_exe, {"UE4_IMPORT_JOB_JSON": str(job_json_path.resolve())})
    import_cmd = [
        str(ue4_editor_cmd_exe),
        str(uproject.resolve()),
        f"-ExecutePythonScript={WORKER_SCRIPT.resolve()}",
        "-unattended",
        "-nop4",
        "-nosplash",
        "-NoSound",
        "-UTF8Output",
    ]
    imp_proc = subprocess.run(import_cmd, env=env, capture_output=True, text=True, errors="replace")
    (run_dir / "ue4_import.log").write_text(imp_proc.stdout + "\n" + imp_proc.stderr, encoding="utf-8")
    if imp_proc.returncode != 0 or not result_json.exists():
        raise RuntimeError(
            f"UE4 headless import failed (exit={imp_proc.returncode}). Check log: {run_dir / 'ue4_import.log'}"
        )
    import_report = json.loads(result_json.read_text(encoding="utf-8"))

    # Step 2: Headless Cook for WindowsNoEditor
    cook_cmd = [
        str(ue4_editor_cmd_exe),
        str(uproject.resolve()),
        "-run=Cook",
        "-targetplatform=WindowsNoEditor",
        "-unattended",
        "-nop4",
        "-nosplash",
        "-nullrhi",
        "-NoSound",
        "-UTF8Output",
    ]
    cook_proc = subprocess.run(cook_cmd, env=env, capture_output=True, text=True, errors="replace")
    (run_dir / "ue4_cook.log").write_text(cook_proc.stdout + "\n" + cook_proc.stderr, encoding="utf-8")
    if cook_proc.returncode != 0:
        raise RuntimeError(
            f"UE4 headless Cook failed (exit={cook_proc.returncode}). Check log: {run_dir / 'ue4_cook.log'}"
        )

    # Step 3: Harvest cooked files, strip forbidden directories, validate, and pack .pak + .sig
    cooked_content = host_project_dir / "Saved" / "Cooked" / "WindowsNoEditor" / "StarlitSeason" / "Content"
    include_subpaths = job_spec.get("harvest_subpaths") or []
    staging_dir = run_dir / "staging"
    harvested = harvest_cooked_to_staging(
        cooked_content_dir=cooked_content,
        staging_dir=staging_dir,
        include_subpaths=include_subpaths,
        allow_material=allow_material,
    )

    packed = pack_staging_dir(
        staging_dir=staging_dir,
        out_pak=out_pak,
        repak_exe=repak_exe,
        unrealpak_exe=unrealpak_exe,
        template_sig=template_sig,
        allow_material=allow_material,
    )

    return {
        "status": "ok",
        "uproject": str(uproject),
        "import_report": import_report,
        "harvested_files": harvested,
        "pak_path": str(packed),
        "sig_path": str(packed.with_suffix(".sig")) if template_sig else "",
        "pak_size_bytes": packed.stat().st_size,
        "logs_dir": str(run_dir),
    }
