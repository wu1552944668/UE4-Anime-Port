"""Headless Blender script: combine Koikatsu-style layered 3D clothing parts (base_body +
underwear + tops + outerwear + bottoms + socks_shoes + accessories) into ONE clean,
anti-clipped, Starlit Season UE4.24-ready FBX skeletal mesh.

Usage:
    blender --background --python starlit_part_assembler.py -- --job assembly_job.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def parse_assembly_args(argv: list[str]) -> dict[str, str]:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    out: dict[str, str] = {}
    i = 0
    while i < len(argv):
        if argv[i].startswith("--") and i + 1 < len(argv):
            out[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            i += 1
    return out


def run_blender_assembly(job_path: Path) -> dict[str, Any]:
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore
    from mathutils.bvhtree import BVHTree  # type: ignore

    job = json.loads(job_path.read_text(encoding="utf-8"))
    layers: list[dict[str, Any]] = job.get("layers", [])
    out_fbx = Path(job["output_fbx"])
    out_fbx.parent.mkdir(parents=True, exist_ok=True)
    hidden_mats = {m.lower() for m in job.get("hidden_materials", [])}
    anti_clip_margin = float(job.get("anti_clip_margin", 0.008))

    bpy.ops.wm.read_factory_settings(use_empty=True)

    primary_armature = None
    imported_by_layer: dict[str, list[Any]] = {}

    for layer in layers:
        cat = str(layer["category"])
        gltf_p = Path(layer["gltf_path"])
        if not gltf_p.exists():
            continue
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(gltf_p))
        added = [o for o in bpy.data.objects if o not in before]

        meshes = [o for o in added if o.type == "MESH"]
        arms = [o for o in added if o.type == "ARMATURE"]
        if primary_armature is None and arms:
            primary_armature = arms[0]
        else:
            # Re-bind extra armatures' meshes to primary_armature so final FBX has 1 unified skeleton
            for mobj in meshes:
                for mod in mobj.modifiers:
                    if mod.type == "ARMATURE" and primary_armature is not None:
                        mod.object = primary_armature
                if primary_armature is not None:
                    mobj.parent = primary_armature
            for extra_arm in arms:
                bpy.data.objects.remove(extra_arm, do_unlink=True)

        # Delete any faces belonging to hidden_materials
        for mobj in meshes:
            if not hidden_mats:
                continue
            drop_slots = {
                idx for idx, slot in enumerate(mobj.material_slots)
                if slot.material and slot.material.name.lower() in hidden_mats
            }
            if drop_slots:
                bpy.context.view_layer.objects.active = mobj
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="DESELECT")
                bpy.ops.object.mode_set(mode="OBJECT")
                for poly in mobj.data.polygons:
                    if poly.material_index in drop_slots:
                        poly.select = True
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.delete(type="FACE")
                bpy.ops.object.mode_set(mode="OBJECT")

        imported_by_layer.setdefault(cat, []).extend(meshes)

    # Anti-clipping pass: gently inset inner base_body / underwear vertices tightly covered by outer cloth
    outer_meshes = []
    for cat in ("tops", "outerwear", "bottoms"):
        outer_meshes.extend(imported_by_layer.get(cat, []))

    inner_meshes = []
    for cat in ("base_body", "underwear"):
        inner_meshes.extend(imported_by_layer.get(cat, []))

    if outer_meshes and inner_meshes and anti_clip_margin > 0:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        outer_bvhs = [BVHTree.FromObject(om, depsgraph) for om in outer_meshes]
        shrunk_verts = 0
        for im in inner_meshes:
            me = im.data
            for v in me.vertices:
                world_co = im.matrix_world @ v.co
                for bvh in outer_bvhs:
                    loc, nrm, _, dist = bvh.find_nearest(world_co, anti_clip_margin)
                    if loc is not None and dist is not None and dist < anti_clip_margin:
                        # Only shrink if vertex is inside or nearly poking through outer surface
                        if (world_co - loc).dot(nrm) < anti_clip_margin * 0.5:
                            v.co -= v.normal * (anti_clip_margin * 0.45)
                            shrunk_verts += 1
                            break
            me.update()

    all_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not all_meshes:
        raise RuntimeError("No meshes imported from assembly layers.")

    bpy.ops.object.select_all(action="DESELECT")
    for m in all_meshes:
        m.select_set(True)
    bpy.context.view_layer.objects.active = all_meshes[0]
    if len(all_meshes) > 1:
        bpy.ops.object.join()
    merged = bpy.context.view_layer.objects.active
    merged.name = str(job.get("mesh_name", "SK_chr_body_custom"))

    bpy.ops.object.select_all(action="DESELECT")
    merged.select_set(True)
    if primary_armature is not None:
        primary_armature.select_set(True)

    bpy.ops.export_scene.fbx(
        filepath=str(out_fbx),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        bake_anim=False,
        mesh_smooth_type="FACE",
        path_mode="COPY",
        embed_textures=False,
    )

    report = {
        "ok": True,
        "output_fbx": str(out_fbx),
        "vertex_count": len(merged.data.vertices),
        "material_count": len(merged.material_slots),
        "layers_merged": len(layers),
    }
    if job.get("report_json"):
        Path(job["report_json"]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    args = parse_assembly_args(sys.argv)
    if "job" not in args:
        raise SystemExit("Usage: blender --background --python starlit_part_assembler.py -- --job <job.json>")
    res = run_blender_assembly(Path(args["job"]))
    print("[STARLIT-ASSEMBLER]", json.dumps(res, ensure_ascii=False))
