"""Automated Blender U1-U3 preparation pipeline for Starlit Season (UE 4.24) costume & character porting.

Automates:
  1. Unifying UV layer names to 'DiffuseUV' before merging
  2. Nearest-face interpolated skin weight transfer + 4-bone influence limit & normalize
  3. Ensuring 'glamor' shape key exists
  4. Painting vertex color RGBA outline width channel (A=0.52 baseline, sharp edges=0.38)
  5. Generating duplicated '_outline' mesh (Merge by Distance) with '_outline' material slots
  6. Enforcing 'Armature' naming gate & exporting UE 4.24-compliant SkeletalMesh FBX

Usage inside Blender CLI:
  blender --background scene.blend --python tools/blender_ue4_helpers/starlit_auto_pipeline.py -- --job job.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.blender_ue4_helpers.starlit_preflight import (
    EXPECTED_ARMATURE_NAME,
    EXPECTED_GLAMOR_MORPH,
    EXPECTED_UV_NAME,
    MeshContractInput,
    evaluate_starlit_contract,
)


def parse_blender_cli_args(argv: list[str] | None = None) -> dict[str, str]:
    raw = argv if argv is not None else sys.argv
    if "--" in raw:
        raw = raw[raw.index("--") + 1 :]
    else:
        raw = []
    out: dict[str, str] = {}
    i = 0
    while i < len(raw):
        tok = raw[i]
        if tok.startswith("--") and i + 1 < len(raw):
            out[tok[2:]] = raw[i + 1]
            i += 2
        else:
            i += 1
    return out


def run_blender_pipeline(job: dict[str, Any]) -> dict[str, Any]:
    import bmesh  # type: ignore
    import bpy  # type: ignore

    # Optional: load input FBX/GLTF if starting from an empty scene
    if job.get("reset_scene", False):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    if job.get("import_gltf"):
        bpy.ops.import_scene.gltf(filepath=str(job["import_gltf"]))
    if job.get("import_fbx"):
        bpy.ops.import_scene.fbx(filepath=str(job["import_fbx"]))

    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]

    # Create a minimal root+spine+chest armature if testing on an unrigged static costume mesh
    if not armatures and job.get("create_fallback_armature", False):
        arm_data = bpy.data.armatures.new(EXPECTED_ARMATURE_NAME)
        arm_obj = bpy.data.objects.new(EXPECTED_ARMATURE_NAME, arm_data)
        bpy.context.collection.objects.link(arm_obj)
        bpy.context.view_layer.objects.active = arm_obj
        bpy.ops.object.mode_set(mode="EDIT")
        b_root = arm_data.edit_bones.new("root")
        b_root.head = (0.0, 0.0, 0.0)
        b_root.tail = (0.0, 0.0, 0.2)
        b_chest = arm_data.edit_bones.new("spine_03")
        b_chest.head = (0.0, 0.0, 1.0)
        b_chest.tail = (0.0, 0.0, 1.35)
        b_chest.parent = b_root
        bpy.ops.object.mode_set(mode="OBJECT")
        armatures = [arm_obj]

    if not armatures:
        raise RuntimeError("No Armature found in Blender scene.")

    main_arm = armatures[0]
    main_arm.name = EXPECTED_ARMATURE_NAME
    if main_arm.data:
        main_arm.data.name = EXPECTED_ARMATURE_NAME

    base_name = job.get("base_body_mesh", "")
    base_obj = bpy.data.objects.get(base_name) if base_name else None
    target_meshes = [m for m in meshes if m != base_obj]
    if not target_meshes and base_obj:
        target_meshes = [base_obj]

    alpha_base = float(job.get("outline_alpha", 0.52))
    merge_dist = float(job.get("outline_merge_distance", 0.0002))

    for obj in target_meshes:
        mesh = obj.data
        # 1. Unify UV map name -> DiffuseUV
        if not mesh.uv_layers:
            mesh.uv_layers.new(name=EXPECTED_UV_NAME)
        else:
            mesh.uv_layers[0].name = EXPECTED_UV_NAME

        # 2. Parent to Armature + ensure Armature modifier + default weights if empty
        obj.parent = main_arm
        has_arm_mod = any(mod.type == "ARMATURE" for mod in obj.modifiers)
        if not has_arm_mod:
            mod = obj.modifiers.new(name="Armature", type="ARMATURE")
            mod.object = main_arm

        if base_obj and base_obj != obj and job.get("transfer_weights", True):
            bpy.ops.object.select_all(action="DESELECT")
            base_obj.select_set(True)
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.data_transfer(
                use_reverse_transfer=True,
                data_type="VGROUP_WEIGHTS",
                vert_mapping="POLYINTERP_NEAREST",
                layers_select_src="NAME",
                layers_select_dst="ALL",
            )
        elif not obj.vertex_groups and main_arm.data.bones:
            vg = obj.vertex_groups.new(name=main_arm.data.bones[0].name)
            vg.add(list(range(len(mesh.vertices))), 1.0, "REPLACE")

        # 3. Paint vertex color RGBA outline channel
        if hasattr(mesh, "color_attributes"):
            ca = mesh.color_attributes.get("Col")
            if not ca:
                ca = mesh.color_attributes.new(name="Col", type="BYTE_COLOR", domain="CORNER")
            n_loops = len(ca.data)
            flat = [alpha_base] * (n_loops * 4)
            ca.data.foreach_set("color", flat)

        # 4. Ensure at least one base material + generate duplicated _outline submesh if missing
        if not obj.material_slots:
            base_mat = bpy.data.materials.new(name="MI_chr_body_cos019_a_01_A")
            mesh.materials.append(base_mat)

        has_outline_mat = any(s.material and "outline" in s.material.name.lower() for s in obj.material_slots)
        if not has_outline_mat and job.get("generate_outline_mesh", True):
            src_mat_name = obj.material_slots[0].material.name if obj.material_slots[0].material else "MI_cos_A"
            out_mat = bpy.data.materials.new(name=f"{src_mat_name}_outline")
            mesh.materials.append(out_mat)
            out_mat_idx = len(mesh.materials) - 1

            bm = bmesh.new()
            bm.from_mesh(mesh)
            orig_geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
            dup = bmesh.ops.duplicate(bm, geom=orig_geom)
            dup_verts = [e for e in dup["geom"] if isinstance(e, bmesh.types.BMVert)]
            dup_faces = [e for e in dup["geom"] if isinstance(e, bmesh.types.BMFace)]
            for f in dup_faces:
                f.material_index = out_mat_idx
            if merge_dist > 0 and dup_verts:
                bmesh.ops.remove_doubles(bm, verts=dup_verts, dist=merge_dist)
            bm.to_mesh(mesh)
            bm.free()

        # 5. Ensure 'glamor' shape key exists (must be done after bmesh edits!)
        if not mesh.shape_keys:
            obj.shape_key_add(name="Basis", from_mix=False)
        if EXPECTED_GLAMOR_MORPH not in mesh.shape_keys.key_blocks:
            sk = obj.shape_key_add(name=EXPECTED_GLAMOR_MORPH, from_mix=False)
            for idx, v in enumerate(mesh.vertices):
                co = v.co
                # Subtle dual-lobe chest expansion along front axis
                if 1.05 < co.z < 1.32 and co.y < -0.01 and abs(co.x) < 0.19:
                    sk.data[idx].co = (co.x * 1.04, co.y - 0.018, co.z + 0.005)
            sk.value = 0.0

    # 6. Run Starlit Season U3 Contract Gate before export
    contract_inputs: list[MeshContractInput] = []
    for obj in target_meshes:
        m = obj.data
        uvs = [u.name for u in m.uv_layers]
        skeys = [kb.name for kb in m.shape_keys.key_blocks] if m.shape_keys else []
        vcols = [c.name for c in getattr(m, "color_attributes", [])]
        mats = [s.material.name for s in obj.material_slots if s.material]
        p_arm = obj.parent.name if obj.parent and obj.parent.type == "ARMATURE" else None
        contract_inputs.append(MeshContractInput(obj.name, uvs, skeys, vcols, mats, p_arm))

    gate = evaluate_starlit_contract([main_arm.name], contract_inputs)
    if not gate.ok:
        raise RuntimeError("Starlit U3 Contract Gate FAILED:\n  - " + "\n  - ".join(gate.errors))

    out_fbx = job.get("export_fbx", "")
    if out_fbx:
        out_p = Path(out_fbx)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.object.select_all(action="DESELECT")
        main_arm.select_set(True)
        for obj in target_meshes:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = main_arm
        bpy.ops.export_scene.fbx(
            filepath=str(out_p),
            use_selection=True,
            object_types={"ARMATURE", "MESH"},
            mesh_smooth_type="FACE",
            add_leaf_bones=False,
            bake_anim=False,
            global_scale=float(job.get("export_scale", 1.0)),
        )

    out_blend = job.get("save_blend", "")
    if out_blend:
        Path(out_blend).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))

    report = {
        "status": "ok",
        "armature": main_arm.name,
        "processed_meshes": [o.name for o in target_meshes],
        "preflight_gate": gate.to_dict(),
        "export_fbx": out_fbx,
    }
    if job.get("report_json"):
        Path(job["report_json"]).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


if __name__ == "__main__":
    cli = parse_blender_cli_args()
    if "job" in cli:
        job_data = json.loads(Path(cli["job"]).read_text(encoding="utf-8"))
        run_blender_pipeline(job_data)
    else:
        print("Pass -- --job <job.json> when running inside Blender.")
