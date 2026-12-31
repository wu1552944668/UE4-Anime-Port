"""Python runner wrapping headless Blender invocations for auto-prep and 4-grid visual QA gates."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .starlit_visual_gate import stitch_four_grid_png

AUTO_PIPELINE_SCRIPT = Path(__file__).resolve().parent / "starlit_auto_pipeline.py"
VISUAL_GATE_SCRIPT = Path(__file__).resolve().parent / "starlit_visual_gate.py"


def invoke_blender_auto_prep(
    blender_exe: Path,
    job_spec: dict[str, Any],
    work_dir: Path,
    blend_file: Path | None = None,
) -> dict[str, Any]:
    """Run starlit_auto_pipeline.py headlessly inside Blender and return the structured preflight/export report."""
    if not blender_exe.exists():
        raise FileNotFoundError(f"Blender executable not found: {blender_exe}")

    job_name = str(job_spec.get("name") or "blender_prep").strip()
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in job_name) or "blender_prep"
    run_dir = work_dir / "blender_runs" / safe_name
    run_dir.mkdir(parents=True, exist_ok=True)

    report_json = run_dir / "prep_report.json"
    payload = {**job_spec, "report_json": str(report_json.resolve())}
    if not blend_file:
        payload.setdefault("reset_scene", True)
    job_file = run_dir / "prep_job.json"
    job_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    cmd = [str(blender_exe), "--background", "--factory-startup"]
    if blend_file and blend_file.exists():
        cmd.append(str(blend_file))
    cmd.extend(["--python", str(AUTO_PIPELINE_SCRIPT.resolve()), "--", "--job", str(job_file.resolve())])

    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    (run_dir / "blender_prep.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
    if proc.returncode != 0 or not report_json.exists():
        raise RuntimeError(
            f"Blender auto-prep failed (exit={proc.returncode}). Log: {run_dir / 'blender_prep.log'}"
        )
    return json.loads(report_json.read_text(encoding="utf-8"))


def invoke_blender_visual_gate(
    blender_exe: Path,
    out_board_png: Path,
    work_dir: Path,
    blend_file: Path | None = None,
    import_gltf: Path | None = None,
    import_fbx: Path | None = None,
    cell_size: int = 600,
) -> dict[str, Any]:
    """Render 4 semantic layer-color inspection views in headless Blender and stitch a 2x2 QA board PNG."""
    if not blender_exe.exists():
        raise FileNotFoundError(f"Blender executable not found: {blender_exe}")

    run_dir = work_dir / "visual_gates" / out_board_png.stem
    run_dir.mkdir(parents=True, exist_ok=True)
    report_json = run_dir / "tiles_report.json"

    cmd = [str(blender_exe), "--background", "--factory-startup"]
    if blend_file and blend_file.exists():
        cmd.append(str(blend_file))
    cmd.extend(
        [
            "--python",
            str(VISUAL_GATE_SCRIPT.resolve()),
            "--",
            "--out",
            str(out_board_png.resolve()),
            "--report",
            str(report_json.resolve()),
        ]
    )
    if import_gltf:
        cmd.extend(["--gltf", str(import_gltf.resolve())])
    if import_fbx:
        cmd.extend(["--fbx", str(import_fbx.resolve())])

    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    (run_dir / "blender_visual_gate.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
    if proc.returncode != 0 or not report_json.exists():
        raise RuntimeError(
            f"Blender visual gate failed (exit={proc.returncode}). Log: {run_dir / 'blender_visual_gate.log'}"
        )

    data = json.loads(report_json.read_text(encoding="utf-8"))
    tiles = [(lbl, Path(p)) for lbl, p in data["tiles"]]
    stitched = stitch_four_grid_png(tiles, out_board_png.resolve(), cell_size=cell_size)

    # Clean intermediate tiles folder
    tiles_dir = out_board_png.resolve().parent / "_qa_tiles"
    if tiles_dir.exists():
        shutil.rmtree(tiles_dir, ignore_errors=True)

    return {
        "status": "ok",
        "board_png": str(stitched),
        "bbox_height": data.get("bbox_height"),
        "views": [lbl for lbl, _ in tiles],
    }
