"""Headless Blender script: craft a Starlit-Season-native Hoshino Ruby (星野露比) hairstyle!

Architecture:
1. Imports Bandai Namco's official `SK_chr_chr0303_hair.gltf` (Tsubasa Ibuki) as the seamless 360°
   Starlit Season skull, layered wispy bangs, and fluffy right-side bob base (zero bald spots,
   zero hairline gaps, 100% native Starlit Season head proportions).
2. Sculpts a lush, multi-strand Hoshino Ruby high left-side ponytail (+X side, viewer's right)
   using 18 smooth, tapered, diamond-section anime hair ribbons sweeping from the high side tie
   down past the shoulder with soft S-wave curls, plus a neat hairband tie.
3. Sculpts long wispy face-framing side-locks draping gently past the chin/collarbone.
4. Bakes a matching Starlit-Season-style Strawberry-Blonde -> Coral-Pink Ombre texture
   (`T_chr_ruby_hair.png` + `T_chr_ruby_hair_lut.png`) so the crown, bangs, side-locks, and
   ponytail blend seamlessly with authentic coral-pink tips.
5. Exports clean glTF 2.0 (for instant 3D Studio preview) + UE4-ready FBX.

Usage:
    blender --background --python craft_ruby_hair.py -- --base-gltf <chr0303_hair.gltf> --out-dir <dir>
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any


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


def _build_anime_hair_ribbon(
    name: str,
    points: list[tuple[float, float, float]],
    widths: list[float],
    thicknesses: list[float],
    twist_rad: float = 0.0,
    material: Any = None,
) -> Any:
    """Create a smooth, diamond/lens cross-section anime hair strand mesh with clean vertical UVs (v=0 root -> v=1 tip)."""
    import bmesh  # type: ignore
    import bpy  # type: ignore
    from mathutils import Matrix, Vector  # type: ignore

    # Catmull-Rom smooth subdivision along points
    pts = [Vector(p) for p in points]
    n_seg = len(pts) - 1
    sub_steps = 5
    dense_pts: list[Vector] = []
    dense_w: list[float] = []
    dense_t: list[float] = []
    dense_v: list[float] = []

    for i in range(n_seg):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(n_seg, i + 2)]
        w1, w2 = widths[i], widths[i + 1]
        t1, t2 = thicknesses[i], thicknesses[i + 1]
        steps = sub_steps if i < n_seg - 1 else sub_steps + 1
        for s in range(steps):
            u = s / sub_steps
            u2, u3 = u * u, u * u * u
            pos = 0.5 * (
                (2.0 * p1)
                + (-p0 + p2) * u
                + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
                + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3
            )
            dense_pts.append(pos)
            dense_w.append(w1 * (1.0 - u) + w2 * u)
            dense_t.append(t1 * (1.0 - u) + t2 * u)
            dense_v.append((i + u) / n_seg)

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    # 6-vertex anime ribbon cross-section (flat/curved front, rounded ridge back)
    profile = [
        (-1.0, 0.0, 0.0),
        (-0.5, 0.85, 0.25),
        (0.5, 0.85, 0.50),
        (1.0, 0.0, 0.75),
        (0.45, -0.55, 0.90),
        (-0.45, -0.55, 1.0),
    ]

    rings: list[list[Any]] = []
    for k, (pt, w, th, v_coord) in enumerate(zip(dense_pts, dense_w, dense_t, dense_v)):
        if k == 0:
            tangent = (dense_pts[1] - dense_pts[0]).normalized()
        elif k == len(dense_pts) - 1:
            tangent = (dense_pts[-1] - dense_pts[-2]).normalized()
        else:
            tangent = (dense_pts[k + 1] - dense_pts[k - 1]).normalized()

        # Build stable Frenet-like frame facing outward
        ref = Vector((0.0, 0.0, 1.0)) if abs(tangent.z) < 0.85 else Vector((1.0, 0.0, 0.0))
        side = tangent.cross(ref).normalized()
        out_dir = side.cross(tangent).normalized()

        # Apply progressive twist
        ang = twist_rad * v_coord
        rot = Matrix.Rotation(ang, 3, tangent)
        side = rot @ side
        out_dir = rot @ out_dir

        ring = []
        for px, py, _ in profile:
            vpos = pt + side * (px * w) + out_dir * (py * th)
            ring.append(bm.verts.new(vpos))
        rings.append(ring)

    bm.verts.ensure_lookup_table()
    n_prof = len(profile)
    for k in range(len(rings) - 1):
        r1, r2 = rings[k], rings[k + 1]
        v1, v2 = dense_v[k], dense_v[k + 1]
        for j in range(n_prof):
            jn = (j + 1) % n_prof
            u1 = profile[j][2]
            u2 = profile[jn][2] if jn != 0 else 1.0
            try:
                f = bm.faces.new((r1[j], r1[jn], r2[jn], r2[j]))
                f.smooth = True
                for loop, uv in zip(f.loops, [(u1, 1.0 - v1), (u2, 1.0 - v1), (u2, 1.0 - v2), (u1, 1.0 - v2)]):
                    loop[uv_layer].uv = uv
            except ValueError:
                pass

    # Cap tip cleanly to a sharp anime point
    tip_pt = dense_pts[-1] + (dense_pts[-1] - dense_pts[-2]).normalized() * 0.012
    tip_v = bm.verts.new(tip_pt)
    last_r = rings[-1]
    for j in range(n_prof):
        jn = (j + 1) % n_prof
        try:
            f = bm.faces.new((last_r[j], last_r[jn], tip_v))
            f.smooth = True
            for loop in f.loops:
                loop[uv_layer].uv = (0.5, 0.0)
        except ValueError:
            pass

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    if material is not None:
        obj.data.materials.append(material)
    return obj


def _save_rgba_png_bpy(arr_rgba: Any, out_path: Path) -> None:
    import bpy  # type: ignore
    import numpy as np  # type: ignore

    h, w, _ = arr_rgba.shape
    # Blender Image.pixels is bottom-to-top RGBA float32
    flipped = np.ascontiguousarray(arr_rgba[::-1, :, :], dtype=np.float32)
    img = bpy.data.images.new(out_path.stem, width=w, height=h, alpha=True)
    img.pixels.foreach_set(flipped.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()


def _build_ruby_ombre_textures(out_dir: Path) -> tuple[Path, Path]:
    """Generate Hoshino Ruby's signature Strawberry-Blonde -> Coral-Pink Ombre hair texture + cel LUT."""
    import numpy as np  # type: ignore

    W, H = 1024, 1024
    v = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]  # 0 at top (root), 1 at bottom (tip)
    u = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]

    strands = (
        0.50
        + 0.22 * np.sin(u * 2.0 * math.pi * 24.0)
        + 0.14 * np.sin(u * 2.0 * math.pi * 58.0 + 1.3)
        + 0.08 * np.sin(u * 2.0 * math.pi * 117.0 + 2.7)
    )
    strand_shade = 0.90 + 0.16 * strands

    ombre = np.clip((v - 0.56) / 0.36, 0.0, 1.0)
    ombre = ombre * ombre * (3.0 - 2.0 * ombre)
    root_warm = np.clip(v / 0.14, 0.88, 1.0)

    blonde = np.array([0.96, 0.77, 0.44], dtype=np.float32)
    coral = np.array([0.96, 0.49, 0.52], dtype=np.float32)

    rgb = blonde[None, None, :] * (1.0 - ombre[..., None]) + coral[None, None, :] * ombre[..., None]
    rgb = rgb * strand_shade[..., None] * root_warm[..., None]

    ring = np.exp(-((v - 0.28) / 0.045) ** 2) * (0.11 + 0.08 * np.sin(u * 2.0 * math.pi * 18.0))
    rgb = np.clip(rgb + ring[..., None] * np.array([1.0, 0.95, 0.82], dtype=np.float32), 0.0, 1.0)

    rgba = np.concatenate([rgb, np.ones((H, W, 1), dtype=np.float32)], axis=-1)
    tex_path = out_dir / "T_chr_ruby_hair.png"
    _save_rgba_png_bpy(rgba, tex_path)

    ly = np.linspace(0.0, 1.0, 256, dtype=np.float32)[:, None]
    lit_s = np.clip((ly - 0.22) / 0.42, 0.0, 1.0)
    lit_s = lit_s * lit_s * (3.0 - 2.0 * lit_s)
    shadow_col = np.array([0.74, 0.47, 0.44], dtype=np.float32)
    light_col = np.array([1.0, 0.98, 0.94], dtype=np.float32)
    lut_rgb = shadow_col[None, None, :] * (1.0 - lit_s[..., None]) + light_col[None, None, :] * lit_s[..., None]
    lut_rgba = np.concatenate([np.repeat(lut_rgb, 32, axis=1), np.ones((256, 32, 1), dtype=np.float32)], axis=-1)
    lut_path = out_dir / "T_chr_ruby_hair_lut.png"
    _save_rgba_png_bpy(lut_rgba, lut_path)
    return tex_path, lut_path


def craft_ruby_hair(base_gltf: Path, out_dir: Path) -> dict[str, Any]:
    import bpy  # type: ignore

    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path, lut_path = _build_ruby_ombre_textures(out_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(base_gltf))

    # Locate imported Starlit Season hair mesh & armature
    base_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not base_meshes:
        raise RuntimeError(f"Failed to import base hair glTF: {base_gltf}")

    base_obj = base_meshes[0]
    arm_obj = armatures[0] if armatures else None

    # Create unified Ruby hair material (clean single material slot for seamless ombre!)
    ruby_mat = bpy.data.materials.new(name="MI_chr_ruby_hair")
    ruby_mat.use_nodes = True
    bsdf = ruby_mat.node_tree.nodes.get("Principled BSDF")
    tex_node = ruby_mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex_node.image = bpy.data.images.load(str(tex_path))
    if bsdf:
        ruby_mat.node_tree.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])

    # Remove outline-only material slots from base mesh and remap base hair UVs cleanly for ombre
    # Note: glTF import in Blender rotates Y-up -> Z-up (X=left/right, Y=-front/+back, Z=up)!
    # Let's inspect base_obj bounds in Blender's Z-up space!
    xs = [v.co.x for v in base_obj.data.vertices]
    ys = [v.co.y for v in base_obj.data.vertices]
    zs = [v.co.z for v in base_obj.data.vertices]
    z_min, z_max = min(zs), max(zs)

    # Re-assign base mesh material to ruby_mat (keeping non-outline faces)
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
    base_obj.data.materials.append(ruby_mat)

    # Project gentle vertical UV on base crown so crown is pure honey-blonde and lower bob tips blush coral-pink!
    if base_obj.data.uv_layers.active:
        uv_layer = base_obj.data.uv_layers.active.data
        for poly in base_obj.data.polygons:
            for li in poly.loop_indices:
                vco = base_obj.data.vertices[base_obj.data.loops[li].vertex_index].co
                # In Blender Z-up: z_max is crown top (~0.27), z_min is lower bob ends (~-0.05)
                # Map crown top -> v_uv = 0.95 (top of image = honey blonde), lower ends -> v_uv = 0.28 (coral blush!)
                t_height = max(0.0, min(1.0, (vco.z - z_min) / max(1e-4, z_max - z_min)))
                ang_u = (math.atan2(vco.y, vco.x) / (2.0 * math.pi)) % 1.0
                # Keep crown & bangs bright honey blonde (uv.y >= 0.45), let lowest tips blush coral (uv.y -> 0.22)
                uv_layer[li].uv = (ang_u, 0.20 + 0.78 * t_height)

    # Refine base crown silhouette to match Hoshino Ruby:
    # 1. Tuck Tsubasa's two small horizontal temple tufts (|x| > 0.112, z > 0.12) & top ahoge (z > 0.238) smoothly into the crown
    # 2. Gently widen the lower right-side (-X) bob for Ruby's signature fluffy right side
    for v in base_obj.data.vertices:
        if v.co.z > 0.238:
            v.co.z = 0.232 + (v.co.z - 0.238) * 0.15
        if v.co.z > 0.115 and abs(v.co.x) > 0.112:
            sign_x = 1.0 if v.co.x > 0 else -1.0
            v.co.x = sign_x * (0.106 + (abs(v.co.x) - 0.112) * 0.20)
        if v.co.x < -0.05 and v.co.z < 0.08:
            v.co.x -= 0.015 * max(0.0, (0.08 - v.co.z) / 0.14)

    # ------------------------------------------------------------------
    # Sculpt Hoshino Ruby's Signature High Left-Side Ponytail (+X side!)
    # Smooth natural arc from upper-left tie root (+0.098, +0.018, +0.152)
    # ------------------------------------------------------------------
    tie_root = (0.098, 0.018, 0.152)
    created_objs = []

    # 1. Hairband tie torus at ponytail root
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.022,
        minor_radius=0.0075,
        major_segments=20,
        minor_segments=10,
        location=tie_root,
        rotation=(0.25, 0.85, -0.2),
    )
    tie_obj = bpy.context.active_object
    tie_obj.name = "Ruby_HairTie"
    tie_obj.data.materials.append(ruby_mat)
    created_objs.append(tie_obj)

    # 2. 18 Layered Flowing Anime Ponytail Strands (silky natural arc + soft S-wave coral tips!)
    for i in range(10):
        ang = (i / 10.0) * 2.0 * math.pi
        rad = 0.015 if i % 2 == 0 else 0.023
        dy_spread = math.sin(ang) * rad
        dz_spread = math.cos(ang) * rad * 0.65
        length_var = 0.032 * math.sin(i * 1.7)
        curl_in = 0.026 * math.cos(ang)
        pts = [
            (tie_root[0] - 0.008, tie_root[1] + dy_spread * 0.35, tie_root[2] + dz_spread * 0.35),
            (tie_root[0] + 0.042 + rad * 0.55, tie_root[1] + dy_spread * 1.1 + 0.010, tie_root[2] + 0.016 + dz_spread * 0.8),
            (tie_root[0] + 0.078 + rad * 1.0, tie_root[1] + dy_spread * 1.6 + 0.014, tie_root[2] - 0.082),
            (tie_root[0] + 0.090 + rad * 0.85, tie_root[1] + dy_spread * 1.4 - 0.010, tie_root[2] - 0.205 + length_var * 0.5),
            (tie_root[0] + 0.068 + curl_in, tie_root[1] + dy_spread * 1.1 - 0.036, tie_root[2] - 0.330 + length_var),
            (tie_root[0] + 0.044 + curl_in * 1.25, tie_root[1] + dy_spread * 0.75 - 0.056, tie_root[2] - 0.398 + length_var),
        ]
        widths = [0.016, 0.025, 0.027, 0.022, 0.014, 0.004]
        thicks = [0.011, 0.015, 0.015, 0.012, 0.008, 0.0025]
        s_obj = _build_anime_hair_ribbon(f"Ruby_TailCore_{i:02d}", pts, widths, thicks, twist_rad=0.42 * math.sin(ang), material=ruby_mat)
        created_objs.append(s_obj)

    for i in range(8):
        ang = (i / 8.0) * 2.0 * math.pi + 0.3
        flare = 0.034 + 0.009 * (i % 2)
        dy = math.sin(ang) * flare
        dz = math.cos(ang) * flare * 0.45
        pts = [
            (tie_root[0], tie_root[1] + dy * 0.25, tie_root[2] + dz * 0.25),
            (tie_root[0] + 0.048 + flare * 0.45, tie_root[1] + dy * 0.95 + 0.006, tie_root[2] + 0.022 + dz * 0.55),
            (tie_root[0] + 0.102 + flare * 0.65, tie_root[1] + dy * 1.4, tie_root[2] - 0.098),
            (tie_root[0] + 0.112 + flare * 0.45, tie_root[1] + dy * 1.2 - 0.028, tie_root[2] - 0.242),
            (tie_root[0] + 0.064 + flare * 0.2, tie_root[1] + dy * 0.85 - 0.065, tie_root[2] - 0.368),
        ]
        widths = [0.010, 0.015, 0.014, 0.010, 0.003]
        thicks = [0.006, 0.008, 0.008, 0.006, 0.002]
        s_obj = _build_anime_hair_ribbon(f"Ruby_TailWisp_{i:02d}", pts, widths, thicks, twist_rad=0.60, material=ruby_mat)
        created_objs.append(s_obj)

    # 3. Seamless organic right-side (-X, viewer's left) layered bob sweeping from the upper crown
    #    (tucked inside the crown at z=+0.195 so there is ZERO hard horizontal seam or parallel curtain strips!)
    right_specs = [
        # (y_root, y_mid, y_tip, x_out, z_tip, width_mid, twist)
        (-0.042, -0.052, -0.062, -0.120, -0.088, 0.028, -0.22),
        (-0.014, -0.020, -0.028, -0.128, -0.098, 0.032, -0.12),
        ( 0.018,  0.016,  0.008, -0.130, -0.094, 0.034,  0.05),
        ( 0.052,  0.056,  0.046, -0.124, -0.082, 0.032,  0.18),
        ( 0.082,  0.088,  0.078, -0.106, -0.068, 0.028,  0.28),
    ]
    for i, (yr, ym, yt, xo, zt, wm, tw) in enumerate(right_specs):
        pts_r = [
            (-0.048, yr * 0.65, 0.196),
            (-0.098, yr * 0.90, 0.135),
            (xo,     ym,        0.042),
            (xo - 0.005, ym - 0.006, -0.028),
            (xo + 0.022, yt,    zt),
        ]
        r_obj = _build_anime_hair_ribbon(
            f"Ruby_RightLayer_{i:02d}",
            pts_r,
            [0.016, wm * 0.85, wm, wm * 0.80, 0.007],
            [0.008, 0.011, 0.012, 0.009, 0.003],
            twist_rad=tw,
            material=ruby_mat,
        )
        created_objs.append(r_obj)

    # 3. Long signature face-framing side-locks (鬓角长发束 curving gently inward past chin/collarbone!)
    for side_sign, tag in [(1.0, "L"), (-1.0, "R")]:
        pts_lock = [
            (side_sign * 0.088, -0.048, 0.132),
            (side_sign * 0.102, -0.066, 0.058),
            (side_sign * 0.096, -0.072, -0.018),
            (side_sign * 0.078, -0.068, -0.088),
            (side_sign * 0.056, -0.062, -0.142),
        ]
        w_lock = [0.014, 0.017, 0.015, 0.010, 0.003]
        t_lock = [0.007, 0.009, 0.008, 0.005, 0.002]
        l_obj = _build_anime_hair_ribbon(f"Ruby_SideLock_{tag}", pts_lock, w_lock, t_lock, twist_rad=side_sign * 0.35, material=ruby_mat)
        created_objs.append(l_obj)

    # Parent & weight all custom strands to the base armature's head bone so they follow the head 100%
    head_bone_name = None
    if arm_obj is not None:
        for b in arm_obj.data.bones:
            if "head" in b.name.lower() or "hair" in b.name.lower():
                head_bone_name = b.name
                if "head" in b.name.lower():
                    break
        if head_bone_name is None and arm_obj.data.bones:
            head_bone_name = arm_obj.data.bones[0].name

    for obj in created_objs:
        if head_bone_name:
            vg = obj.vertex_groups.new(name=head_bone_name)
            vg.add([v.index for v in obj.data.vertices], 1.0, "REPLACE")

    # Join all sculpted strands cleanly into base_obj (single unified Starlit Season hair mesh!)
    bpy.ops.object.select_all(action="DESELECT")
    base_obj.select_set(True)
    for obj in created_objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = base_obj
    bpy.ops.object.join()

    merged = bpy.context.view_layer.objects.active
    merged.name = "SK_chr_ruby_hair"

    # Export glTF 2.0 (for instant 3D Studio preview) AND UE4-ready FBX
    out_gltf = out_dir / "SK_chr_ruby_hair.gltf"
    out_fbx = out_dir / "SK_chr_ruby_hair.fbx"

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
    bpy.ops.export_scene.fbx(
        filepath=str(out_fbx),
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        bake_anim=False,
        mesh_smooth_type="FACE",
    )

    return {
        "ok": True,
        "gltf_path": str(out_gltf),
        "fbx_path": str(out_fbx),
        "texture_path": str(tex_path),
        "lut_path": str(lut_path),
        "vertex_count": len(merged.data.vertices),
    }


if __name__ == "__main__":
    args = _parse_args(sys.argv)
    base_g = Path(args["base-gltf"])
    out_d = Path(args["out-dir"])
    res = craft_ruby_hair(base_g, out_d)
    print("[RUBY-HAIR]", json.dumps(res, ensure_ascii=False))
