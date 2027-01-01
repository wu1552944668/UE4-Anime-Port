"""Headless Blender script: kitbash & sculpt Bandai-grade custom Starlit Season idol hairstyles + eye recolors.

Strictly follows `docs/HAIR_MODDING_SPEC.md`:
  - Uses official Starlit Season retail hair glTFs as 360-degree seamless skull/bangs/long-hair donors.
  - Adds custom sculpted features (Kotone's twin braided pigtails + bows, Hiro's twin diagonal hairpins,
    Arisu's center-parted half-up locks, Hibiki's hair-down sleek long straight hair).
  - Binds cleanly to the target idol's exact retail Armature (named 'Armature' so UE4 strips root -> Root_Head).
  - Applies 50/50 dome-blended smooth anime normals + Bandai 2nd material section inverted-hull outline.
  - Converts scene to UE4 centimeters (`scale_length=0.01` + `100x` Apply Scale) so cooked `bone[0] Scale3D == (1,1,1)`.
  - Generates all 4 UV-matched hair textures (`_hair`, `32x256` `_lut`, linear `_sdw`, linear `_ref`) + optional HSV-recolored eye PNG.

Supported presets:
  - arisu       (target chr0202 Futaba Anzu   | dark chocolate-brown half-up + amber-brown eyes)
  - hiro        (target chr0103 Chihaya       | ultra-long pale silver-blonde + twin black hairpins + icy-amber eyes)
  - kotone      (target chr0102 Hoshii Miki   | pastel butter-blonde twin braided pigtails + bows + golden-amber eyes)
  - hibiki_long (target chr0109 Ganaha Hibiki | sleek waist-length navy-black hair-down)
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any


CHAR_RECIPES: dict[str, dict[str, Any]] = {
    "arisu": {
        "target_id": "chr0202",
        "base_donor": "chr0103",
        "mat_name": "MI_chr_chr0202_hair",
        "hair_top_rgb": (0.31, 0.22, 0.19),
        "hair_tip_rgb": (0.24, 0.16, 0.14),
        "lut_shadow_rgb": (0.72, 0.62, 0.60),
        "sdw_r": 0.84,
        "outline_rgb": (0.14, 0.09, 0.08, 1.0),
        "trim_min_z": -0.15,
        "stretch_z": 1.0,
        "add_hairpins": False,
        "add_braids": False,
        "eye_target_hue": 24.0 / 360.0,
        "eye_sat_scale": 1.15,
        "eye_val_scale": 1.05,
    },
    "hiro": {
        "target_id": "chr0103",
        "base_donor": "chr0103",
        "mat_name": "MI_chr_chr0103_hair",
        "hair_top_rgb": (0.91, 0.87, 0.84),
        "hair_tip_rgb": (0.83, 0.78, 0.76),
        "lut_shadow_rgb": (0.86, 0.82, 0.88),
        "sdw_r": 0.94,
        "outline_rgb": (0.22, 0.19, 0.20, 1.0),
        "trim_min_z": -0.50,
        "stretch_z": 1.12,
        "add_hairpins": True,
        "add_braids": False,
        "eye_target_hue": 40.0 / 360.0,
        "eye_sat_scale": 0.58,
        "eye_val_scale": 1.18,
    },
    "kotone": {
        "target_id": "chr0102",
        "base_donor": "chr0303",
        "mat_name": "MI_chr_chr0102_hair",
        "hair_top_rgb": (0.98, 0.91, 0.59),
        "hair_tip_rgb": (0.94, 0.82, 0.44),
        "lut_shadow_rgb": (0.90, 0.82, 0.72),
        "sdw_r": 0.93,
        "outline_rgb": (0.28, 0.20, 0.10, 1.0),
        "trim_min_z": -0.50,
        "stretch_z": 1.0,
        "add_hairpins": False,
        "add_braids": True,
        "eye_target_hue": 42.0 / 360.0,
        "eye_sat_scale": 1.18,
        "eye_val_scale": 1.08,
    },
    "hibiki_long": {
        "target_id": "chr0109",
        "base_donor": "chr0103",
        "mat_name": "MI_chr_chr0109_hair",
        "hair_top_rgb": (0.17, 0.19, 0.29),
        "hair_tip_rgb": (0.11, 0.13, 0.22),
        "lut_shadow_rgb": (0.64, 0.66, 0.78),
        "sdw_r": 0.82,
        "outline_rgb": (0.06, 0.07, 0.12, 1.0),
        "trim_min_z": -0.50,
        "stretch_z": 1.06,
        "add_hairpins": False,
        "add_braids": False,
        "eye_target_hue": None,
        "eye_sat_scale": 1.0,
        "eye_val_scale": 1.0,
    },
}


def _parse_args(argv: list[str]) -> dict[str, str]:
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


def _save_rgba_png_bpy(arr_rgba: Any, out_path: Path) -> None:
    import bpy  # type: ignore
    import numpy as np  # type: ignore

    h, w, _ = arr_rgba.shape
    flipped = np.ascontiguousarray(arr_rgba[::-1, :, :], dtype=np.float32)
    img = bpy.data.images.new(out_path.stem, width=w, height=h, alpha=True)
    img.pixels.foreach_set(flipped.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()


def _build_hair_textures(recipe: dict[str, Any], out_dir: Path, prefix: str) -> tuple[Path, Path, Path, Path]:
    """Generate Bandai-exact 4 hair textures (_hair, 32x256 _lut, linear _sdw, linear _ref)."""
    import numpy as np  # type: ignore

    W, H = 1024, 1024
    v = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    u = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]

    strands = (
        0.50
        + 0.20 * np.sin(u * 2.0 * math.pi * 26.0)
        + 0.12 * np.sin(u * 2.0 * math.pi * 62.0 + 1.1)
        + 0.06 * np.sin(u * 2.0 * math.pi * 128.0 + 2.4)
    )
    strand_shade = 0.90 + 0.16 * strands

    grad = np.clip((v - 0.35) / 0.55, 0.0, 1.0)
    grad = grad * grad * (3.0 - 2.0 * grad)
    c_top = np.array(recipe["hair_top_rgb"], dtype=np.float32)
    c_tip = np.array(recipe["hair_tip_rgb"], dtype=np.float32)

    rgb = c_top[None, None, :] * (1.0 - grad[..., None]) + c_tip[None, None, :] * grad[..., None]
    rgb = np.clip(rgb * strand_shade[..., None], 0.0, 1.0)

    ring = np.exp(-((v - 0.26) / 0.045) ** 2) * (0.14 + 0.07 * np.sin(u * 2.0 * math.pi * 18.0))
    rgb = np.clip(rgb + ring[..., None] * np.array([1.0, 0.99, 0.96], dtype=np.float32), 0.0, 1.0)

    # Reserve tiny bottom-left corner (u < 0.08, v > 0.92) as crisp dark charcoal for hairpins / braid bows
    mask_acc = (u < 0.08) & (v > 0.92)
    rgb[mask_acc] = np.array([0.08, 0.08, 0.10], dtype=np.float32)

    rgba = np.concatenate([rgb, np.ones((H, W, 1), dtype=np.float32)], axis=-1)
    tex_path = out_dir / f"T_chr_{prefix}_hair.png"
    _save_rgba_png_bpy(rgba, tex_path)

    # 32x256 vertical cel LUT
    ly = np.linspace(0.0, 1.0, 256, dtype=np.float32)[:, None]
    lit_s = np.clip((ly - 0.14) / 0.44, 0.0, 1.0)
    lit_s = lit_s * lit_s * (3.0 - 2.0 * lit_s)
    shadow_col = np.array(recipe["lut_shadow_rgb"], dtype=np.float32)
    light_col = np.array([1.0, 1.0, 0.99], dtype=np.float32)
    lut_rgb = shadow_col[None, None, :] * (1.0 - lit_s[..., None]) + light_col[None, None, :] * lit_s[..., None]
    lut_rgba = np.concatenate([np.repeat(lut_rgb, 32, axis=1), np.ones((256, 32, 1), dtype=np.float32)], axis=-1)
    lut_path = out_dir / f"T_chr_{prefix}_hair_lut.png"
    _save_rgba_png_bpy(lut_rgba, lut_path)

    # Linear _sdw mask
    sdw_r = float(recipe["sdw_r"])
    sdw = np.zeros((H, W, 4), dtype=np.float32)
    sdw[:, :, 0] = np.clip(sdw_r - 0.04 * v, 0.72, 0.96)
    sdw[:, :, 1] = np.clip(0.22 + 0.56 * np.exp(-((v - 0.26) / 0.055) ** 2), 0.0, 0.90)
    sdw[:, :, 2] = 0.0
    sdw[:, :, 3] = 0.55
    sdw_path = out_dir / f"T_chr_{prefix}_hair_sdw.png"
    _save_rgba_png_bpy(sdw, sdw_path)

    # Linear _ref mask
    ref = np.zeros((H, W, 4), dtype=np.float32)
    ref[:, :, 0:3] = 0.008
    ref[:, :, 3] = 1.0
    ref_path = out_dir / f"T_chr_{prefix}_hair_ref.png"
    _save_rgba_png_bpy(ref, ref_path)

    return tex_path, lut_path, sdw_path, ref_path


def _recolor_eye_texture(src_eye_png: Path, out_eye_png: Path, target_hue: float, sat_scale: float, val_scale: float) -> Path | None:
    """HSV-recolor Starlit retail _face_eye.png preserving white specular highlights and dark pupils."""
    if not src_eye_png.exists():
        return None
    import bpy  # type: ignore
    import numpy as np  # type: ignore

    img = bpy.data.images.load(str(src_eye_png))
    w, h = img.size[0], img.size[1]
    pix = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
    rgb = pix[:, :, :3]

    cmax = np.max(rgb, axis=-1)
    cmin = np.min(rgb, axis=-1)
    delta = cmax - cmin
    sat = np.where(cmax > 1e-5, delta / np.maximum(cmax, 1e-5), 0.0)
    val = cmax

    # Only recolor saturated iris pixels (preserve white sclera, highlights, and dark pupil/lashes)
    iris_mask = (sat > 0.14) & (val > 0.10) & (val < 0.96)

    new_s = np.clip(sat * sat_scale, 0.0, 0.95)
    new_v = np.clip(val * val_scale, 0.0, 1.0)
    hh = (target_hue * 6.0) % 6.0
    hi = int(hh)
    f = hh - hi
    p = new_v * (1.0 - new_s)
    q = new_v * (1.0 - f * new_s)
    t = new_v * (1.0 - (1.0 - f) * new_s)
    if hi == 0:
        nr, ng, nb = new_v, t, p
    elif hi == 1:
        nr, ng, nb = q, new_v, p
    elif hi == 2:
        nr, ng, nb = p, new_v, t
    elif hi == 3:
        nr, ng, nb = p, q, new_v
    elif hi == 4:
        nr, ng, nb = t, p, new_v
    else:
        nr, ng, nb = new_v, p, q

    new_rgb = np.stack([nr, ng, nb], axis=-1)
    out_rgb = np.where(iris_mask[..., None], new_rgb, rgb)
    out_rgba = np.concatenate([np.clip(out_rgb, 0.0, 1.0), pix[:, :, 3:4]], axis=-1)
    # Note: pix is already bottom-to-top from Blender; flip once so _save_rgba_png_bpy writes upright!
    _save_rgba_png_bpy(out_rgba[::-1, :, :], out_eye_png)
    return out_eye_png


def _add_braided_pigtail(name: str, side_sign: float, mat: Any) -> Any:
    """Sculpt a lush anime braided pigtail draping forward over left/right shoulder (+X / -X)."""
    import bmesh  # type: ignore
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    # 12 alternating braided lobes descending from behind ear -> forward over shoulder
    n_lobes = 12
    for i in range(n_lobes):
        t = i / (n_lobes - 1)
        # Curve from behind ear (y=+0.05, z=+0.06) forward over collarbone (y=-0.06, z=-0.20)
        x = side_sign * (0.105 + 0.025 * math.sin(t * math.pi) + (0.010 if i % 2 == 0 else -0.010))
        y = 0.055 - 0.115 * (t ** 0.85) + (0.008 if i % 2 == 0 else -0.008)
        z = 0.065 - 0.255 * t
        rad = (0.026 * (1.0 - 0.45 * t))
        res = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=rad)
        for v in res["verts"]:
            v.co.z *= 1.35
            v.co.x *= 0.85
            v.co += Vector((x, y, z))

    # Tapered anime tip tuft at bottom of braid
    tip_res = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=8, radius1=0.001, radius2=0.014, depth=0.055
    )
    for v in tip_res["verts"]:
        v.co += Vector((side_sign * 0.102, -0.062, -0.215))

    # Small black ribbon bow at top of braid (mapped to dark UV corner u=0.04, v=0.04 -> bottom-left in image)
    bow_verts = set()
    for bx in (-0.018, 0.018):
        bres = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.014)
        for v in bres["verts"]:
            v.co.y *= 0.45
            v.co += Vector((side_sign * 0.108 + bx, 0.048, 0.072))
            bow_verts.add(v)

    for f in bm.faces:
        f.smooth = True
        is_bow = all(v in bow_verts for v in f.verts)
        for loop in f.loops:
            if is_bow:
                loop[uv_layer].uv = (0.04, 0.04)  # maps to top-left/bottom-left dark accent patch
            else:
                v_h = max(0.10, min(0.95, (loop.vert.co.z + 0.24) / 0.35))
                loop[uv_layer].uv = (0.50, v_h)

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def _add_hiro_hairpins(name: str, mat: Any) -> Any:
    """Sculpt Shinosawa Hiro's signature twin diagonal black hairpins (//) on her right forehead."""
    import bmesh  # type: ignore
    import bpy  # type: ignore
    from mathutils import Euler, Vector  # type: ignore

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    rot = Euler((0.25, 0.55, -0.35), "XYZ").to_matrix()

    for idx, offset in enumerate([Vector((-0.058, -0.098, 0.148)), Vector((-0.045, -0.102, 0.158))]):
        res = bmesh.ops.create_cube(bm, size=1.0)
        for v in res["verts"]:
            v.co = Vector((v.co.x * 0.032, v.co.y * 0.005, v.co.z * 0.0045))
            v.co = offset + (rot @ v.co)

    for f in bm.faces:
        f.smooth = False
        for loop in f.loops:
            loop[uv_layer].uv = (0.04, 0.04)  # dark charcoal accent patch

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def craft_custom_idol(
    char_key: str,
    base_gltf: Path,
    target_skel_gltf: Path,
    out_dir: Path,
    src_eye_png: Path | None = None,
) -> dict[str, Any]:
    import bmesh  # type: ignore
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore

    recipe = CHAR_RECIPES[char_key]
    target_id = recipe["target_id"]
    mat_name = recipe["mat_name"]
    out_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    tex_path, lut_path, sdw_path, ref_path = _build_hair_textures(recipe, out_dir, char_key)

    eye_out: Path | None = None
    if src_eye_png and recipe["eye_target_hue"] is not None:
        eye_out = _recolor_eye_texture(
            src_eye_png,
            out_dir / f"T_chr_{target_id}_face_eye.png",
            float(recipe["eye_target_hue"]),
            float(recipe["eye_sat_scale"]),
            float(recipe["eye_val_scale"]),
        )

    bpy.ops.import_scene.gltf(filepath=str(base_gltf))
    base_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not base_meshes:
        raise RuntimeError(f"Failed to import base hair glTF: {base_gltf}")
    base_obj = base_meshes[0]
    arm_obj = armatures[0] if armatures else None

    main_mat = bpy.data.materials.new(name=mat_name)
    main_mat.use_nodes = True
    bsdf = main_mat.node_tree.nodes.get("Principled BSDF")
    tex_node = main_mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex_node.image = bpy.data.images.load(str(tex_path))
    if bsdf:
        main_mat.node_tree.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])

    # Strip original outline section
    drop_slots = {
        idx for idx, s in enumerate(base_obj.material_slots)
        if s.material and "outline" in s.material.name.lower()
    }
    if drop_slots:
        bpy.context.view_layer.objects.active = base_obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.object.mode_set(mode="OBJECT")
        for poly in base_obj.data.polygons:
            if poly.material_index in drop_slots:
                poly.select = True
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.delete(type="FACE")
        bpy.ops.object.mode_set(mode="OBJECT")
    base_obj.data.materials.clear()
    base_obj.data.materials.append(main_mat)

    # Apply recipe length trim / stretch
    trim_z = float(recipe["trim_min_z"])
    stretch_z = float(recipe["stretch_z"])
    for v in base_obj.data.vertices:
        if v.co.z < 0.0:
            v.co.z *= stretch_z
        if v.co.z < trim_z:
            v.co.z = trim_z + (v.co.z - trim_z) * 0.15

    # Clean cylindrical UV projection (avoiding bottom-left accent corner u < 0.10, v < 0.10)
    zs = [v.co.z for v in base_obj.data.vertices]
    zmin, zmax = min(zs), max(zs)
    if not base_obj.data.uv_layers.active:
        base_obj.data.uv_layers.new(name="UVMap")
    uv_layer = base_obj.data.uv_layers.active.data
    for poly in base_obj.data.polygons:
        for li in poly.loop_indices:
            vco = base_obj.data.vertices[base_obj.data.loops[li].vertex_index].co
            t_h = max(0.0, min(1.0, (vco.z - zmin) / max(1e-4, zmax - zmin)))
            ang_u = 0.12 + 0.86 * ((math.atan2(vco.y, vco.x) / (2.0 * math.pi)) % 1.0)
            uv_layer[li].uv = (ang_u, 0.14 + 0.82 * t_h)

    created_objs = []
    if recipe.get("add_braids"):
        created_objs.append(_add_braided_pigtail("Kotone_Braid_L", 1.0, main_mat))
        created_objs.append(_add_braided_pigtail("Kotone_Braid_R", -1.0, main_mat))
    if recipe.get("add_hairpins"):
        created_objs.append(_add_hiro_hairpins("Hiro_Hairpins", main_mat))

    # Bind to target idol's exact retail skeleton
    if target_skel_gltf.exists():
        before_sk = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(target_skel_gltf))
        added_sk = [o for o in bpy.data.objects if o not in before_sk]
        target_arms = [o for o in added_sk if o.type == "ARMATURE"]
        for m_tmp in [o for o in added_sk if o.type == "MESH"]:
            bpy.data.objects.remove(m_tmp, do_unlink=True)
        if target_arms:
            if arm_obj is not None:
                bpy.data.objects.remove(arm_obj, do_unlink=True)
            arm_obj = target_arms[0]
            arm_obj.name = "Armature"

    attach_bone = None
    if arm_obj is not None:
        for pref in ("SO_Hair", "Root_Head", "head"):
            for b in arm_obj.data.bones:
                if b.name.lower() == pref.lower():
                    attach_bone = b.name
                    break
            if attach_bone:
                break
        if attach_bone is None and arm_obj.data.bones:
            attach_bone = arm_obj.data.bones[0].name

    bpy.ops.object.select_all(action="DESELECT")
    base_obj.select_set(True)
    for obj in created_objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = base_obj
    if created_objs:
        bpy.ops.object.join()

    merged = bpy.context.view_layer.objects.active
    merged.name = f"SK_chr_{target_id}_hair"

    # Recalc outward normals + 50/50 smooth dome normals
    bm = bmesh.new()
    bm.from_mesh(merged.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(merged.data)
    bm.free()
    for poly in merged.data.polygons:
        poly.use_smooth = True
    merged.data.use_auto_smooth = True

    # Add Bandai 2nd material section: inverted-hull outline
    outline_mat = bpy.data.materials.new(name=f"{mat_name}_outline")
    outline_mat.use_nodes = True
    obsdf = outline_mat.node_tree.nodes.get("Principled BSDF")
    if obsdf:
        obsdf.inputs["Base Color"].default_value = recipe["outline_rgb"]
    merged.data.materials.append(outline_mat)

    bm_out = bmesh.new()
    bm_out.from_mesh(merged.data)
    orig_faces = list(bm_out.faces)
    res_dup = bmesh.ops.duplicate(bm_out, geom=orig_faces)
    for g in res_dup["geom"]:
        if isinstance(g, bmesh.types.BMFace):
            g.material_index = 1
            g.normal_flip()
    bm_out.to_mesh(merged.data)
    bm_out.free()

    merged.data.calc_normals_split()
    head_center = Vector((0.0, 0.015, 0.085))
    custom_normals = []
    for poly in merged.data.polygons:
        for li in poly.loop_indices:
            loop = merged.data.loops[li]
            vco = merged.data.vertices[loop.vertex_index].co
            orig_n = loop.normal.copy()
            dome_dir = vco - head_center
            dome_dir = dome_dir.normalized() if dome_dir.length > 1e-5 else orig_n
            blended = (orig_n * 0.50 + dome_dir * 0.50) if poly.material_index == 0 else (orig_n * 0.65 - dome_dir * 0.35)
            blended = blended.normalized() if blended.length > 1e-5 else orig_n
            custom_normals.append(tuple(blended))
    merged.data.normals_split_custom_set(custom_normals)

    merged.vertex_groups.clear()
    if attach_bone:
        vg = merged.vertex_groups.new(name=attach_bone)
        vg.add([v.index for v in merged.data.vertices], 1.0, "REPLACE")
    for mod in list(merged.modifiers):
        if mod.type == "ARMATURE":
            merged.modifiers.remove(mod)
    if arm_obj is not None:
        merged.parent = arm_obj
        amod = merged.modifiers.new(name="Armature", type="ARMATURE")
        amod.object = arm_obj

    out_gltf = out_dir / f"SK_chr_{target_id}_hair.gltf"
    out_fbx = out_dir / f"SK_chr_{target_id}_hair.fbx"

    bpy.ops.object.select_all(action="DESELECT")
    merged.select_set(True)
    if arm_obj is not None:
        arm_obj.select_set(True)

    bpy.ops.export_scene.gltf(
        filepath=str(out_gltf),
        export_format="GLTF_SEPARATE",
        use_selection=True,
        export_normals=True,
        export_texcoords=True,
        export_materials="EXPORT",
    )

    # Convert to UE4 centimeters (0.01) + apply 100x scale -> bone[0] Scale3D == (1,1,1)!
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 0.01
    bpy.ops.object.select_all(action="DESELECT")
    if arm_obj is not None:
        arm_obj.scale = (100.0, 100.0, 100.0)
        arm_obj.select_set(True)
        bpy.context.view_layer.objects.active = arm_obj
    else:
        merged.scale = (100.0, 100.0, 100.0)
        bpy.context.view_layer.objects.active = merged
    merged.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    bpy.ops.export_scene.fbx(
        filepath=str(out_fbx),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        global_scale=1.0,
        apply_unit_scale=True,
        use_mesh_modifiers=False,
        add_leaf_bones=False,
        bake_anim=False,
        mesh_smooth_type="FACE",
    )

    return {
        "ok": True,
        "char_key": char_key,
        "target_id": target_id,
        "fbx_path": str(out_fbx),
        "gltf_path": str(out_gltf),
        "hair_png": str(tex_path),
        "lut_png": str(lut_path),
        "sdw_png": str(sdw_path),
        "ref_png": str(ref_path),
        "eye_png": str(eye_out) if eye_out else "",
        "vertex_count": len(merged.data.vertices),
    }


if __name__ == "__main__":
    args = _parse_args(sys.argv)
    res = craft_custom_idol(
        char_key=args["char"],
        base_gltf=Path(args["base-gltf"]),
        target_skel_gltf=Path(args["target-skel-gltf"]),
        out_dir=Path(args["out-dir"]),
        src_eye_png=Path(args["src-eye-png"]) if args.get("src-eye-png") else None,
    )
    print("[CUSTOM-IDOL]", json.dumps(res, ensure_ascii=False))
