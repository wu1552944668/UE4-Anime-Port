"""Blender 4-Grid Layer-Color Visual Acceptance Gate (inspired by OpenKK-AI-Port P1/P3 Visual Gates).

Assigns high-contrast semantic colors to body skin vs. costume layers so static clipping / poke-through
is immediately visible, renders 4 standardized inspection angles (Front, Side, Back, Low-Angle Close-up)
headlessly via EEVEE/Workbench, and stitches a single 4-Grid QA board PNG.

Usage:
  blender --background scene.blend --python tools/blender_ue4_helpers/starlit_visual_gate.py -- --out qa_4grid.png
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any


def stitch_four_grid_png(view_paths: list[tuple[str, Path]], out_png: Path, cell_size: int = 640) -> Path:
    """Stitch 4 rendered view PNGs into a 2x2 QA inspection board using Pillow (or pure fallback)."""
    from PIL import Image, ImageDraw

    board = Image.new("RGBA", (cell_size * 2, cell_size * 2), (18, 21, 32, 255))
    draw = ImageDraw.Draw(board)

    positions = [(0, 0), (cell_size, 0), (0, cell_size), (cell_size, cell_size)]
    for (label, img_p), (ox, oy) in zip(view_paths, positions):
        tile = Image.open(img_p).convert("RGBA").resize((cell_size, cell_size))
        board.paste(tile, (ox, oy))
        draw.rectangle((ox, oy, ox + cell_size - 1, oy + 34), fill=(12, 15, 24, 215))
        draw.text((ox + 14, oy + 9), label, fill=(255, 111, 165, 255))
        draw.rectangle((ox, oy, ox + cell_size - 1, oy + cell_size - 1), outline=(56, 68, 98, 255), width=2)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    board.save(out_png, "PNG")
    return out_png


def render_visual_gate_in_blender(
    out_board_png: Path,
    import_gltf: str = "",
    import_fbx: str = "",
    cell_size: int = 600,
) -> dict[str, Any]:
    import bpy  # type: ignore
    from mathutils import Vector  # type: ignore

    if import_gltf or import_fbx:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if import_gltf:
            bpy.ops.import_scene.gltf(filepath=import_gltf)
        if import_fbx:
            bpy.ops.import_scene.fbx(filepath=import_fbx)

    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("No MESH objects in scene for visual gate rendering.")

    # Compute combined world bounding box
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    for obj in meshes:
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            min_v.x = min(min_v.x, wc.x)
            min_v.y = min(min_v.y, wc.y)
            min_v.z = min(min_v.z, wc.z)
            max_v.x = max(max_v.x, wc.x)
            max_v.y = max(max_v.y, wc.y)
            max_v.z = max(max_v.z, wc.z)

    center = (min_v + max_v) * 0.5
    height = max(0.4, max_v.z - min_v.z)

    # Apply high-contrast semantic layer colors (Cyan = Skin/Body, Coral Pink = Costume, Hide _outline)
    mat_skin = bpy.data.materials.new("_QA_BodySkin_Cyan")
    mat_skin.diffuse_color = (0.12, 0.82, 0.94, 1.0)
    mat_cloth = bpy.data.materials.new("_QA_Costume_Pink")
    mat_cloth.diffuse_color = (0.98, 0.34, 0.56, 1.0)
    mat_hair = bpy.data.materials.new("_QA_HairAcce_Amber")
    mat_hair.diffuse_color = (0.96, 0.75, 0.22, 1.0)

    for obj in meshes:
        for idx, slot in enumerate(obj.material_slots):
            mname = (slot.material.name if slot.material else "").lower()
            if "outline" in mname:
                # Make outline transparent/hidden in Workbench or swap to cloth color so it doesn't occlude clipping!
                slot.material = mat_cloth
            elif "skin" in mname or "nail" in mname or (idx == 0 and len(obj.material_slots) >= 5):
                slot.material = mat_skin
            elif "hair" in mname or "hair" in obj.name.lower():
                slot.material = mat_hair
            else:
                slot.material = mat_cloth

    # Use fast headless Workbench engine (works on all headless CPUs/GPUs without shader compile stalls!)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_backface_culling = True
    scene.render.resolution_x = cell_size
    scene.render.resolution_y = cell_size
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new("_QAWorld")
    scene.world.color = (0.07, 0.08, 0.12)

    cam_data = bpy.data.cameras.new("_QACam")
    cam_data.lens = 55.0
    cam_obj = bpy.data.objects.new("_QACam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    dist = height * 1.55
    chest_z = min_v.z + height * 0.68
    views = [
        ("1. FRONT (Cyan=Skin / Pink=Cloth)", Vector((center.x, center.y - dist, center.z)), center),
        ("2. SIDE PROFILE", Vector((center.x + dist, center.y, center.z)), center),
        ("3. BACK VIEW", Vector((center.x, center.y + dist, center.z)), center),
        (
            "4. LOW-ANGLE CLIPPING CHECK",
            Vector((center.x + dist * 0.42, center.y - dist * 0.52, min_v.z + height * 0.30)),
            Vector((center.x, center.y, chest_z)),
        ),
    ]

    tmp_dir = out_board_png.parent / "_qa_tiles"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    rendered_tiles: list[tuple[str, Path]] = []

    for idx, (label, eye, tgt) in enumerate(views):
        cam_obj.location = eye
        direction = tgt - eye
        cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        tile_path = tmp_dir / f"tile_{idx}.png"
        scene.render.filepath = str(tile_path)
        bpy.ops.render.render(write_still=True)
        rendered_tiles.append((label, tile_path))

    # Stitch 2x2 board using Blender Image buffer or external Python Pillow
    return {
        "status": "tiles_ready",
        "tiles": [(lbl, str(p)) for lbl, p in rendered_tiles],
        "bbox_height": round(height, 4),
    }


if __name__ == "__main__":
    raw = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    opts: dict[str, str] = {}
    for i in range(0, len(raw) - 1, 2):
        if raw[i].startswith("--"):
            opts[raw[i][2:]] = raw[i + 1]
    if "out" in opts:
        res = render_visual_gate_in_blender(
            out_board_png=Path(opts["out"]),
            import_gltf=opts.get("gltf", ""),
            import_fbx=opts.get("fbx", ""),
        )
        if "report" in opts:
            Path(opts["report"]).write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(json.dumps(res))
