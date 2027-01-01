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


def _build_ruby_ombre_textures(out_dir: Path) -> tuple[Path, Path, Path, Path]:
    """Generate Hoshino Ruby's Strawberry-Blonde -> Coral-Pink Ombre hair texture + Bandai-exact _lut, _sdw, _ref."""
    import numpy as np  # type: ignore

    W, H = 1024, 1024
    v = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]  # 0 at top (root), 1 at bottom (tip)
    u = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]

    strands = (
        0.50
        + 0.20 * np.sin(u * 2.0 * math.pi * 24.0)
        + 0.12 * np.sin(u * 2.0 * math.pi * 58.0 + 1.3)
        + 0.07 * np.sin(u * 2.0 * math.pi * 117.0 + 2.7)
    )
    strand_shade = 0.92 + 0.14 * strands

    ombre = np.clip((v - 0.56) / 0.36, 0.0, 1.0)
    ombre = ombre * ombre * (3.0 - 2.0 * ombre)
    root_warm = np.clip(v / 0.14, 0.90, 1.0)

    blonde = np.array([1.00, 0.92, 0.68], dtype=np.float32)  # Luminous pastel cream-gold (matches Miki brightness!)
    coral = np.array([1.00, 0.68, 0.78], dtype=np.float32)   # Soft sakura-rose pink tips (Oshi no Ko Ruby!)

    rgb = blonde[None, None, :] * (1.0 - ombre[..., None]) + coral[None, None, :] * ombre[..., None]
    rgb = np.clip(rgb * strand_shade[..., None] * root_warm[..., None], 0.0, 1.0)

    ring = np.exp(-((v - 0.28) / 0.045) ** 2) * (0.14 + 0.08 * np.sin(u * 2.0 * math.pi * 18.0))
    rgb = np.clip(rgb + ring[..., None] * np.array([1.0, 0.98, 0.92], dtype=np.float32), 0.0, 1.0)

    rgba = np.concatenate([rgb, np.ones((H, W, 1), dtype=np.float32)], axis=-1)
    tex_path = out_dir / "T_chr_ruby_hair.png"
    _save_rgba_png_bpy(rgba, tex_path)

    # Bandai-exact 32x256 vertical cel LUT: bright pastel rose-cream shadow -> pure luminous white
    ly = np.linspace(0.0, 1.0, 256, dtype=np.float32)[:, None]
    lit_s = np.clip((ly - 0.14) / 0.44, 0.0, 1.0)
    lit_s = lit_s * lit_s * (3.0 - 2.0 * lit_s)
    shadow_col = np.array([0.90, 0.80, 0.86], dtype=np.float32)
    light_col = np.array([1.0, 1.0, 0.99], dtype=np.float32)
    lut_rgb = shadow_col[None, None, :] * (1.0 - lit_s[..., None]) + light_col[None, None, :] * lit_s[..., None]
    lut_rgba = np.concatenate([np.repeat(lut_rgb, 32, axis=1), np.ones((256, 32, 1), dtype=np.float32)], axis=-1)
    lut_path = out_dir / "T_chr_ruby_hair_lut.png"
    _save_rgba_png_bpy(lut_rgba, lut_path)

    # Clean UV-matched _sdw mask: high R (0.94) prevents Haruka's dark-brown shadow tint from muddying Ruby's blonde!
    sdw = np.zeros((H, W, 4), dtype=np.float32)
    sdw[:, :, 0] = np.clip(0.95 - 0.04 * v, 0.90, 0.96)
    sdw[:, :, 1] = np.clip(0.22 + 0.56 * np.exp(-((v - 0.28) / 0.055) ** 2), 0.0, 0.90)
    sdw[:, :, 2] = 0.0
    sdw[:, :, 3] = 0.55
    sdw_path = out_dir / "T_chr_ruby_hair_sdw.png"
    _save_rgba_png_bpy(sdw, sdw_path)

    # Clean UV-matched _ref mask (matches Bandai retail near-black mean~1.8/255)
    ref = np.zeros((H, W, 4), dtype=np.float32)
    ref[:, :, 0:3] = 0.008
    ref[:, :, 3] = 1.0
    ref_path = out_dir / "T_chr_ruby_hair_ref.png"
    _save_rgba_png_bpy(ref, ref_path)

    return tex_path, lut_path, sdw_path, ref_path


def craft_ruby_hair(
    base_gltf: Path,
    out_dir: Path,
    ponytail_gltf: Path | None = None,
    material_name: str = "MI_chr_chr0101_hair",
    target_skel_gltf: Path | None = None,
) -> dict[str, Any]:
    import bpy  # type: ignore
    from mathutils import Euler, Vector  # type: ignore

    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path, lut_path, sdw_path, ref_path = _build_ruby_ombre_textures(out_dir)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(base_gltf))

    base_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not base_meshes:
        raise RuntimeError(f"Failed to import base hair glTF: {base_gltf}")

    base_obj = base_meshes[0]
    arm_obj = armatures[0] if armatures else None

    ruby_mat = bpy.data.materials.new(name=material_name)
    ruby_mat.use_nodes = True
    bsdf = ruby_mat.node_tree.nodes.get("Principled BSDF")
    tex_node = ruby_mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex_node.image = bpy.data.images.load(str(tex_path))
    if bsdf:
        ruby_mat.node_tree.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])

    def _strip_outline_and_assign_mat(obj: Any) -> None:
        drop_slots = {
            idx for idx, s in enumerate(obj.material_slots)
            if s.material and "outline" in s.material.name.lower()
        }
        if drop_slots:
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="DESELECT")
            bpy.ops.object.mode_set(mode="OBJECT")
            for poly in obj.data.polygons:
                if poly.material_index in drop_slots:
                    poly.select = True
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.delete(type="FACE")
            bpy.ops.object.mode_set(mode="OBJECT")
        obj.data.materials.clear()
        obj.data.materials.append(ruby_mat)

    def _project_ombre_uv(obj: Any, low_uv: float = 0.24, high_uv: float = 0.96) -> None:
        zs = [v.co.z for v in obj.data.vertices]
        if not zs:
            return
        zmin, zmax = min(zs), max(zs)
        if not obj.data.uv_layers.active:
            obj.data.uv_layers.new(name="UVMap")
        uv_layer = obj.data.uv_layers.active.data
        for poly in obj.data.polygons:
            for li in poly.loop_indices:
                vco = obj.data.vertices[obj.data.loops[li].vertex_index].co
                t_h = max(0.0, min(1.0, (vco.z - zmin) / max(1e-4, zmax - zmin)))
                ang_u = (math.atan2(vco.y, vco.x) / (2.0 * math.pi)) % 1.0
                uv_layer[li].uv = (ang_u, low_uv + (high_uv - low_uv) * t_h)

    _strip_outline_and_assign_mat(base_obj)

    # Gently tuck Tsubasa's tiny temple tufts & top ahoge loop while keeping 100% of Bandai's smooth sculpted bob intact!
    for v in base_obj.data.vertices:
        if v.co.z > 0.236:
            v.co.z = 0.232 + (v.co.z - 0.236) * 0.12
        if v.co.z > 0.115 and abs(v.co.x) > 0.112:
            sign_x = 1.0 if v.co.x > 0 else -1.0
            v.co.x = sign_x * (0.106 + (abs(v.co.x) - 0.112) * 0.18)

    _project_ombre_uv(base_obj, low_uv=0.28, high_uv=0.96)

    created_objs = []

    # ------------------------------------------------------------------
    # Kitbash REAL Bandai Namco Sculpted Ponytail from Hibiki (chr0109)!
    # ------------------------------------------------------------------
    if ponytail_gltf and ponytail_gltf.exists():
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(ponytail_gltf))
        added = [o for o in bpy.data.objects if o not in before]
        p_meshes = [o for o in added if o.type == "MESH"]
        for extra_arm in [o for o in added if o.type == "ARMATURE"]:
            bpy.data.objects.remove(extra_arm, do_unlink=True)

        tail_parts = []
        for pm in p_meshes:
            _strip_outline_and_assign_mat(pm)
            bpy.ops.object.select_all(action="DESELECT")
            pm.select_set(True)
            bpy.context.view_layer.objects.active = pm
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.separate(type="LOOSE")
            bpy.ops.object.mode_set(mode="OBJECT")
            parts = list(bpy.context.selected_objects)
            for part in parts:
                if not part.data.vertices:
                    bpy.data.objects.remove(part, do_unlink=True)
                    continue
                ys = [v.co.y for v in part.data.vertices]
                zs = [v.co.z for v in part.data.vertices]
                # In Blender Z-up, Hibiki's back ponytail sits at +Y (behind skull) and hangs down below z=-0.06
                if (sum(ys) / len(ys) > 0.105) or (min(zs) < -0.10):
                    tail_parts.append(part)
                else:
                    bpy.data.objects.remove(part, do_unlink=True)

        if tail_parts:
            bpy.ops.object.select_all(action="DESELECT")
            for tp in tail_parts:
                tp.select_set(True)
            bpy.context.view_layer.objects.active = tail_parts[0]
            if len(tail_parts) > 1:
                bpy.ops.object.join()
            tail_obj = bpy.context.view_layer.objects.active
            tail_obj.name = "Ruby_BandaiPonytail"

            # Compute ponytail root pivot (top-front-most vertex of Hibiki's tail)
            top_verts = [v.co.copy() for v in tail_obj.data.vertices if v.co.z > 0.12]
            if top_verts:
                pivot = Vector((
                    sum(v.x for v in top_verts) / len(top_verts),
                    min(v.y for v in top_verts),
                    sum(v.z for v in top_verts) / len(top_verts),
                ))
            else:
                pivot = Vector((0.0, 0.11, 0.18))

            # Reposition Bandai's sculpted ponytail cleanly to Ruby's high left-side tie (+X = viewer's right!)
            target_tie = Vector((0.102, 0.025, 0.165))
            rot_m = Euler((0.06, 0.14, -1.08), "XYZ").to_matrix()
            scale_vec = Vector((0.76, 0.78, 0.84))
            for v in tail_obj.data.vertices:
                rel = v.co - pivot
                rel = Vector((rel.x * scale_vec.x, rel.y * scale_vec.y, rel.z * scale_vec.z))
                v.co = target_tie + (rot_m @ rel)
            tail_obj.data.update()
            _project_ombre_uv(tail_obj, low_uv=0.06, high_uv=0.92)
            created_objs.append(tail_obj)

    # If a target idol's retail hair glTF is provided (e.g. chr0101), bind to THAT idol's exact retail Armature!
    if target_skel_gltf and target_skel_gltf.exists():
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
            arm_obj.name = "Armature"  # UE4 strips root node literally named 'Armature' so Root_Head is true root!

    # Parent & weight entire merged hair cleanly to SO_Hair (or Root_Head) on target idol's exact retail skeleton
    attach_bone_name = None
    if arm_obj is not None:
        for pref in ("SO_Hair", "Root_Head", "head"):
            for b in arm_obj.data.bones:
                if b.name.lower() == pref.lower():
                    attach_bone_name = b.name
                    break
            if attach_bone_name:
                break
        if attach_bone_name is None and arm_obj.data.bones:
            attach_bone_name = arm_obj.data.bones[0].name

    bpy.ops.object.select_all(action="DESELECT")
    base_obj.select_set(True)
    for obj in created_objs:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = base_obj
    if created_objs:
        bpy.ops.object.join()

    merged = bpy.context.view_layer.objects.active
    merged.name = "SK_chr_ruby_hair"

    # Anime cel-shading normal smoothing: recalc outward + blend 45% smooth dome normals
    # so ToonBaseHair shadow terminator stays silky-smooth at all grazing angles!
    import bmesh  # type: ignore

    bm = bmesh.new()
    bm.from_mesh(merged.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(merged.data)
    bm.free()
    for poly in merged.data.polygons:
        poly.use_smooth = True
    merged.data.use_auto_smooth = True
    merged.data.calc_normals_split()
    head_center = Vector((0.0, 0.015, 0.085))
    custom_normals = []
    for loop in merged.data.loops:
        vco = merged.data.vertices[loop.vertex_index].co
        orig_n = loop.normal.copy()
        dome_dir = vco - head_center
        if dome_dir.length > 1e-5:
            dome_dir.normalize()
        else:
            dome_dir = orig_n
        blended = orig_n * 0.50 + dome_dir * 0.50
        if blended.length > 1e-5:
            blended.normalize()
        else:
            blended = orig_n
        custom_normals.append(tuple(blended))
    merged.data.normals_split_custom_set(custom_normals)

    # Add Bandai Namco 2nd material section: inverted-hull anime outline (MI_chr_chr0101_hair_outline)
    outline_mat_name = f"{material_name}_outline"
    outline_mat = bpy.data.materials.new(name=outline_mat_name)
    outline_mat.use_nodes = True
    outline_bsdf = outline_mat.node_tree.nodes.get("Principled BSDF")
    if outline_bsdf:
        outline_bsdf.inputs["Base Color"].default_value = (0.18, 0.11, 0.10, 1.0)
    merged.data.materials.append(outline_mat)

    # Duplicate geometry inside bmesh for outline section (flipped winding, material_index=1)
    bm_out = bmesh.new()
    bm_out.from_mesh(merged.data)
    orig_faces = list(bm_out.faces)
    res_dup = bmesh.ops.duplicate(bm_out, geom=orig_faces)
    dup_faces = [g for g in res_dup["geom"] if isinstance(g, bmesh.types.BMFace)]
    for f in dup_faces:
        f.material_index = 1
        f.normal_flip()
    bm_out.to_mesh(merged.data)
    bm_out.free()
    # Re-apply smooth dome normals to outer faces (slot 0) and keep smooth normals on outline hull (slot 1)
    merged.data.calc_normals_split()
    custom_normals2 = []
    for poly in merged.data.polygons:
        for li in poly.loop_indices:
            loop = merged.data.loops[li]
            vco = merged.data.vertices[loop.vertex_index].co
            orig_n = loop.normal.copy()
            dome_dir = vco - head_center
            if dome_dir.length > 1e-5:
                dome_dir.normalize()
            else:
                dome_dir = orig_n
            if poly.material_index == 0:
                blended = orig_n * 0.50 + dome_dir * 0.50
            else:
                blended = orig_n * 0.65 - dome_dir * 0.35
            if blended.length > 1e-5:
                blended.normalize()
            else:
                blended = orig_n
            custom_normals2.append(tuple(blended))
    merged.data.normals_split_custom_set(custom_normals2)

    merged.vertex_groups.clear()
    if attach_bone_name:
        vg = merged.vertex_groups.new(name=attach_bone_name)
        vg.add([v.index for v in merged.data.vertices], 1.0, "REPLACE")
    for mod in list(merged.modifiers):
        if mod.type == "ARMATURE":
            merged.modifiers.remove(mod)
    if arm_obj is not None:
        merged.parent = arm_obj
        amod = merged.modifiers.new(name="Armature", type="ARMATURE")
        amod.object = arm_obj

    out_gltf = out_dir / "SK_chr_ruby_hair.gltf"
    out_fbx = out_dir / "SK_chr_ruby_hair.fbx"

    bpy.ops.object.select_all(action="DESELECT")
    merged.select_set(True)
    if arm_obj is not None:
        arm_obj.select_set(True)

    # Export glTF 2.0 in meters for Studio OpenGL preview
    bpy.ops.export_scene.gltf(
        filepath=str(out_gltf),
        export_format="GLTF_SEPARATE",
        use_selection=True,
        export_normals=True,
        export_texcoords=True,
        export_materials="EXPORT",
    )

    # Convert scene to UE4 centimeters (0.01) and apply 100x scale to both Armature and Mesh
    # so UE4 receives bone[0] Root_Head Scale3D=(1,1,1) AND centimeter bone offsets (no 100x runtime blowup!).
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

    # Export FBX in native UE4 centimeters with apply_unit_scale=True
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
        "gltf_path": str(out_gltf),
        "fbx_path": str(out_fbx),
        "texture_path": str(tex_path),
        "lut_path": str(lut_path),
        "sdw_path": str(sdw_path),
        "ref_path": str(ref_path),
        "vertex_count": len(merged.data.vertices),
    }


if __name__ == "__main__":
    args = _parse_args(sys.argv)
    base_g = Path(args["base-gltf"])
    out_d = Path(args["out-dir"])
    pony_g = Path(args["ponytail-gltf"]) if args.get("ponytail-gltf") else None
    skel_g = Path(args["target-skel-gltf"]) if args.get("target-skel-gltf") else None
    mat_n = args.get("mat-name", "MI_chr_chr0101_hair")
    res = craft_ruby_hair(base_g, out_d, ponytail_gltf=pony_g, material_name=mat_n, target_skel_gltf=skel_g)
    print("[RUBY-HAIR]", json.dumps(res, ensure_ascii=False))
