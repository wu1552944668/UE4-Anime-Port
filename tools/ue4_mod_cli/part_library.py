"""Koikatsu-style 7-layer 3D Clothing Part Library + Texture Baker for UE4-Anime-Port.

Allows splitting any loaded Starlit Season costume (.gltf) by material zone into reusable
standalone 3D clothing parts (base_body, underwear, tops, outerwear, bottoms, socks_shoes,
accessories), mixing & matching them live in the 3D Studio, and baking a layered recipe
into a Blender assembly job + UE4 costume workspace entry.
"""

from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

PART_CATEGORIES: list[tuple[str, str]] = [
    ("base_body", "🧍 素体底层"),
    ("underwear", "👙 内衣 / 内裤"),
    ("tops", "👕 上衣 / 衬衫"),
    ("outerwear", "🧥 外套 / 夹克"),
    ("bottoms", "👗 下装 / 裙裤"),
    ("socks_shoes", "🧦 袜子 / 鞋子"),
    ("accessories", "🎀 饰品 / 领结"),
]

STOCKING_PRESETS: dict[str, dict[str, Any]] = {
    "none": {"label": "无丝袜 (裸腿)", "mode": 0, "color": (0.05, 0.05, 0.07), "opacity": 0.0, "height": 0.78},
    "black_20d": {"label": "黑丝 20D (透肉连裤)", "mode": 1, "color": (0.05, 0.05, 0.07), "opacity": 0.48, "height": 0.94},
    "black_60d": {"label": "黑丝 60D (浓郁哑光)", "mode": 1, "color": (0.04, 0.04, 0.06), "opacity": 0.78, "height": 0.94},
    "black_thigh": {"label": "黑色过膝袜 (绝对领域)", "mode": 1, "color": (0.05, 0.05, 0.07), "opacity": 0.88, "height": 0.73},
    "white_thigh": {"label": "白色过膝袜", "mode": 1, "color": (0.95, 0.94, 0.97), "opacity": 0.90, "height": 0.73},
    "white_knee": {"label": "白色中筒校袜", "mode": 1, "color": (0.96, 0.96, 0.98), "opacity": 0.92, "height": 0.46},
    "fishnet_black": {"label": "黑色渔网袜", "mode": 2, "color": (0.04, 0.04, 0.06), "opacity": 0.82, "height": 0.82},
}

FACE_MAKEUP_PRESETS: dict[str, dict[str, Any]] = {
    "default": {
        "label": "原版清新",
        "iris_tint": (1.0, 1.0, 1.0),
        "eyebrow_tint": (1.0, 1.0, 1.0),
        "eyelash_tint": (1.0, 1.0, 1.0),
        "hair_tint": (1.0, 1.0, 1.0),
        "skin_tint": (1.0, 0.99, 0.98),
        "blush_strength": 0.44,
        "show_tears": False,
    },
    "sweet_pink": {
        "label": "甜美粉嫩 (浓腮红+粉瞳)",
        "iris_tint": (1.15, 0.86, 1.02),
        "eyebrow_tint": (1.08, 0.92, 0.90),
        "eyelash_tint": (0.92, 0.82, 0.88),
        "hair_tint": (1.08, 0.96, 1.00),
        "skin_tint": (1.02, 0.98, 0.98),
        "blush_strength": 0.72,
        "show_tears": False,
    },
    "cool_idol": {
        "label": "冷艳舞台 (蓝紫瞳+浓睫)",
        "iris_tint": (0.78, 0.92, 1.22),
        "eyebrow_tint": (0.85, 0.85, 0.95),
        "eyelash_tint": (0.70, 0.70, 0.78),
        "hair_tint": (0.94, 0.96, 1.06),
        "skin_tint": (0.99, 0.99, 1.02),
        "blush_strength": 0.30,
        "show_tears": False,
    },
    "teary_cute": {
        "label": "楚楚可怜 (泪光+微醺)",
        "iris_tint": (1.05, 1.02, 1.08),
        "eyebrow_tint": (1.0, 0.95, 0.95),
        "eyelash_tint": (0.88, 0.85, 0.90),
        "hair_tint": (1.0, 1.0, 1.0),
        "skin_tint": (1.01, 0.97, 0.97),
        "blush_strength": 0.68,
        "show_tears": True,
    },
}


def _slug(s: str) -> str:
    out = re.sub(r"[^a-zA-Z0-9_\-]+", "_", s).strip("_")
    return out[:48] or "part"


def load_part_library_index(lib_dir: Path) -> dict[str, Any]:
    idx = lib_dir / "part_index.json"
    if not idx.exists():
        return {"version": 1, "updated_at": "", "parts": []}
    return json.loads(idx.read_text(encoding="utf-8"))


def save_part_library_index(lib_dir: Path, data: dict[str, Any]) -> Path:
    lib_dir.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = datetime.now().isoformat(timespec="seconds")
    idx = lib_dir / "part_index.json"
    idx.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return idx


def classify_primitive_layer(material_name: str, y_min: float, y_max: float, is_skin: bool) -> str:
    """Heuristically classify a costume sub-primitive into one of the 7 Koikatsu layers."""
    low = material_name.lower()
    if is_skin or "skin" in low:
        return "base_body"
    if any(k in low for k in ("acce", "ribbon", "bow", "neck", "tie", "choker", "hat", "glass")):
        return "accessories"
    if any(k in low for k in ("shoe", "boot", "sock", "stock", "heel", "sandal")):
        return "socks_shoes"
    if any(k in low for k in ("bra", "panty", "pantsu", "under", "bikini", "lingerie")):
        return "underwear"
    if any(k in low for k in ("jacket", "coat", "cardigan", "vest", "hoodie", "cape")):
        return "outerwear"
    if any(k in low for k in ("skirt", "pant", "short", "bottom", "jean")):
        return "bottoms"
    # Vertical fallback based on Starlit Season ~1.58m character height
    y_mid = 0.5 * (y_min + y_max)
    if y_max < 0.42:
        return "socks_shoes"
    if y_mid < 0.86 and y_max < 1.08:
        return "bottoms"
    if y_min > 0.88:
        return "tops"
    return "tops"


def extract_submesh_gltf_part(
    source_gltf: Path,
    keep_material_names: list[str],
    category: str,
    display_name: str,
    lib_dir: Path,
    source_label: str = "",
) -> dict[str, Any]:
    """Slice selected material primitives from `source_gltf` into a standalone rigged part in `lib_dir`.

    Preserves the full glTF skeleton/skinning buffers and copies associated .bin + .png textures
    so the extracted part poses identically on any idol in both OpenGL preview and Blender.
    """
    valid_cats = {c for c, _ in PART_CATEGORIES}
    if category not in valid_cats:
        raise ValueError(f"Unknown part category: {category}")

    doc = json.loads(source_gltf.read_text(encoding="utf-8"))
    mats = doc.get("materials", [])
    keep_set = {m.lower() for m in keep_material_names}
    keep_mat_indices = {
        i for i, m in enumerate(mats)
        if str(m.get("name", f"mat_{i}")).lower() in keep_set
    }
    if not keep_mat_indices:
        # Fallback: keep all non-outline primitives
        keep_mat_indices = {
            i for i, m in enumerate(mats)
            if "outline" not in str(m.get("name", "")).lower()
        }

    # Filter primitives in every mesh to only those matching keep_mat_indices (plus matching outline if any)
    kept_prim_count = 0
    for mesh in doc.get("meshes", []):
        new_prims = []
        for prim in mesh.get("primitives", []):
            midx = prim.get("material")
            if midx in keep_mat_indices:
                new_prims.append(prim)
                kept_prim_count += 1
        mesh["primitives"] = new_prims

    if kept_prim_count == 0:
        raise ValueError(f"未在 {source_gltf.name} 中找到匹配的材质分区: {keep_material_names}")

    part_id = f"{category}_{_slug(display_name)}_{datetime.now().strftime('%H%M%S')}"
    part_dir = lib_dir / category / part_id
    part_dir.mkdir(parents=True, exist_ok=True)

    # Copy companion .bin files and all local textures next to source_gltf
    src_dir = source_gltf.parent
    for buf in doc.get("buffers", []):
        uri = buf.get("uri", "")
        if uri and not uri.startswith("data:"):
            src_bin = (src_dir / uri).resolve()
            if src_bin.exists():
                dst_bin = part_dir / Path(uri).name
                shutil.copy2(src_bin, dst_bin)
                buf["uri"] = dst_bin.name

    # Copy sibling/parent texture PNGs so the part is 100% self-contained
    tex_root = src_dir.parent if src_dir.name.lower() == "mesh" else src_dir
    tex_out = part_dir / "textures"
    tex_out.mkdir(exist_ok=True)
    for png in tex_root.rglob("*.png"):
        dst_p = tex_out / png.name
        if not dst_p.exists():
            shutil.copy2(png, dst_p)

    # Copy .matmap.json if present so dummy_material_N slots resolve accurately
    slot_root = source_gltf.parent
    while slot_root.parent != slot_root and not (slot_root / "matmaps").exists():
        slot_root = slot_root.parent
    mm_src = slot_root / "matmaps" / f"{source_gltf.stem}.matmap.json"
    if mm_src.exists():
        mm_dst_dir = part_dir / "matmaps"
        mm_dst_dir.mkdir(exist_ok=True)
        shutil.copy2(mm_src, mm_dst_dir / f"{part_id}.matmap.json")

    out_gltf = part_dir / f"{part_id}.gltf"
    out_gltf.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    entry = {
        "part_id": part_id,
        "category": category,
        "display_name": display_name.strip(),
        "gltf_path": str(out_gltf),
        "thumb_path": str(part_dir / "thumb.png"),
        "materials": list(keep_material_names),
        "source_label": source_label or source_gltf.stem,
        "prim_count": kept_prim_count,
    }
    idx = load_part_library_index(lib_dir)
    idx["parts"] = [p for p in idx["parts"] if not (p["category"] == category and p["display_name"] == display_name.strip())]
    idx["parts"].append(entry)
    save_part_library_index(lib_dir, idx)
    return entry


def _read_gltf_accessor(doc: dict[str, Any], buffers: list[bytes], acc_idx: int) -> np.ndarray:
    acc = doc["accessors"][acc_idx]
    bv = doc["bufferViews"][acc["bufferView"]]
    buf = buffers[bv["buffer"]]
    offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    ctype = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}[acc["componentType"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc["type"]]
    count = acc["count"]
    stride = bv.get("byteStride")
    item_sz = np.dtype(ctype).itemsize * ncomp
    if not stride or stride == item_sz:
        arr = np.frombuffer(buf, dtype=ctype, count=count * ncomp, offset=offset)
        return arr.reshape((count, ncomp)) if ncomp > 1 else arr
    out = np.empty((count, ncomp), dtype=ctype)
    for i in range(count):
        out[i] = np.frombuffer(buf, dtype=ctype, count=ncomp, offset=offset + i * stride)
    return out if ncomp > 1 else out.reshape(-1)


def _classify_island_3d(pts: np.ndarray) -> str:
    """Classify a 3D mesh island (Y-up in meters, ~1.58m idol) into tops/bottoms/socks_shoes/accessories."""
    ymin = float(pts[:, 1].min())
    ymax = float(pts[:, 1].max())
    ymid = float(pts[:, 1].mean())
    xabs = float(np.abs(pts[:, 0]).mean())
    # Boots / shoes / socks: below knee (y < 0.52m)
    if ymax < 0.56:
        return "socks_shoes"
    # Gloves / cuffs / arm accessories: far out on hands/forearms (|x| > 0.24m)
    if xabs > 0.24 and ymin > 0.72:
        return "accessories"
    # Choker / collar / neck ribbon: tiny strip at neck (y > 1.24m, span < 0.14m)
    if ymin > 1.24 and (ymax - ymin) < 0.14:
        return "accessories"
    # Skirt / pants / shorts: waist to thigh/knee
    if ymid < 0.90 and ymax < 1.08:
        return "bottoms"
    # Tops / bodice / blouse / dress upper
    return "tops"


def split_gltf_into_anatomical_parts(
    source_gltf: Path,
    lib_dir: Path,
    source_label: str,
    skip_categories: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Split a costume glTF by 3D connected mesh islands into clean anatomical clothing layers
    (tops, bottoms, socks_shoes, accessories), writing exact sliced triangle index buffers."""
    doc = json.loads(source_gltf.read_text(encoding="utf-8"))
    src_dir = source_gltf.parent
    raw_buffers: list[bytes] = []
    for b in doc.get("buffers", []):
        uri = b.get("uri", "")
        raw_buffers.append((src_dir / uri).read_bytes() if uri and not uri.startswith("data:") else b"")

    mats = doc.get("materials", [])
    # Map category -> list of (mesh_idx, prim_idx, tri_indices_uint32)
    cat_prims: dict[str, list[tuple[int, int, np.ndarray]]] = defaultdict(list)

    for mi, mesh in enumerate(doc.get("meshes", [])):
        for pi, prim in enumerate(mesh.get("primitives", [])):
            midx = prim.get("material", 0)
            mname = str(mats[midx].get("name", "")) if midx < len(mats) else ""
            mlow = mname.lower()
            if "outline" in mlow or "skin" in mlow:
                continue
            pos_acc = prim.get("attributes", {}).get("POSITION")
            idx_acc = prim.get("indices")
            if pos_acc is None or idx_acc is None:
                continue
            pos = _read_gltf_accessor(doc, raw_buffers, pos_acc).astype(np.float32)
            # Detect centimeter vs meter scale
            scale = 0.01 if float(pos[:, 1].max()) > 5.0 else 1.0
            pos_m = pos * scale
            tris = _read_gltf_accessor(doc, raw_buffers, idx_acc).astype(np.uint32).reshape(-1, 3)
            if len(tris) == 0:
                continue

            # Connected components over vertices via adjacency list
            adj: dict[int, list[int]] = defaultdict(list)
            for ti, (a, b, c) in enumerate(tris):
                adj[int(a)].append(ti)
                adj[int(b)].append(ti)
                adj[int(c)].append(ti)

            visited = np.zeros(len(tris), dtype=bool)
            by_cat_tris: dict[str, list[np.ndarray]] = defaultdict(list)
            for start_t in range(len(tris)):
                if visited[start_t]:
                    continue
                q = deque([start_t])
                visited[start_t] = True
                comp_tris: list[int] = []
                comp_verts: set[int] = set()
                while q:
                    t = q.popleft()
                    comp_tris.append(t)
                    for v in tris[t]:
                        vi = int(v)
                        if vi not in comp_verts:
                            comp_verts.add(vi)
                            for nt in adj[vi]:
                                if not visited[nt]:
                                    visited[nt] = True
                                    q.append(nt)
                pts = pos_m[list(comp_verts)]
                cat = _classify_island_3d(pts)
                by_cat_tris[cat].append(tris[comp_tris])

            for cat, t_arrays in by_cat_tris.items():
                if skip_categories and cat in skip_categories:
                    continue
                merged_t = np.vstack(t_arrays).reshape(-1).astype(np.uint32)
                if len(merged_t) >= 30:  # Ignore tiny stray 2-triangle specks
                    cat_prims[cat].append((mi, pi, merged_t))

    cat_zh = {"tops": "上衣", "bottoms": "下装", "socks_shoes": "靴鞋", "accessories": "手套/饰品"}
    created: list[dict[str, Any]] = []
    tex_root = src_dir.parent if src_dir.name.lower() == "mesh" else src_dir
    slot_root = src_dir
    while slot_root.parent != slot_root and not (slot_root / "matmaps").exists():
        slot_root = slot_root.parent
    mm_src = slot_root / "matmaps" / f"{source_gltf.stem}.matmap.json"

    for cat, items in cat_prims.items():
        part_doc = json.loads(json.dumps(doc))
        disp = f"{source_label} · {cat_zh.get(cat, cat)}"
        part_id = f"{cat}_{_slug(source_label)}_{datetime.now().strftime('%H%M%S')}"
        part_dir = lib_dir / cat / part_id
        part_dir.mkdir(parents=True, exist_ok=True)

        # Copy original buffers + append a new buffer for our sliced uint32 index arrays
        for bi, b in enumerate(part_doc.get("buffers", [])):
            uri = b.get("uri", "")
            if uri and not uri.startswith("data:"):
                src_bin = (src_dir / uri).resolve()
                if src_bin.exists():
                    dst_bin = part_dir / Path(uri).name
                    shutil.copy2(src_bin, dst_bin)
                    b["uri"] = dst_bin.name

        idx_blob = bytearray()
        new_buf_idx = len(part_doc["buffers"])
        new_meshes_prims: dict[int, list[dict[str, Any]]] = defaultdict(list)

        for mi, pi, flat_idx in items:
            orig_prim = doc["meshes"][mi]["primitives"][pi]
            prim_copy = json.loads(json.dumps(orig_prim))
            byte_off = len(idx_blob)
            raw_bytes = flat_idx.tobytes()
            idx_blob.extend(raw_bytes)
            bv_idx = len(part_doc["bufferViews"])
            part_doc["bufferViews"].append(
                {"buffer": new_buf_idx, "byteOffset": byte_off, "byteLength": len(raw_bytes), "target": 34963}
            )
            acc_idx = len(part_doc["accessors"])
            part_doc["accessors"].append(
                {
                    "bufferView": bv_idx,
                    "componentType": 5125,
                    "count": int(len(flat_idx)),
                    "type": "SCALAR",
                    "min": [int(flat_idx.min())],
                    "max": [int(flat_idx.max())],
                }
            )
            prim_copy["indices"] = acc_idx
            new_meshes_prims[mi].append(prim_copy)

        idx_bin_name = f"{part_id}_idx.bin"
        (part_dir / idx_bin_name).write_bytes(bytes(idx_blob))
        part_doc["buffers"].append({"uri": idx_bin_name, "byteLength": len(idx_blob)})

        for mi, mesh in enumerate(part_doc.get("meshes", [])):
            mesh["primitives"] = new_meshes_prims.get(mi, [])

        tex_out = part_dir / "textures"
        tex_out.mkdir(exist_ok=True)
        for png in tex_root.rglob("*.png"):
            dst_p = tex_out / png.name
            if not dst_p.exists():
                shutil.copy2(png, dst_p)
        if mm_src.exists():
            mm_dst = part_dir / "matmaps"
            mm_dst.mkdir(exist_ok=True)
            shutil.copy2(mm_src, mm_dst / f"{part_id}.matmap.json")

        out_gltf = part_dir / f"{part_id}.gltf"
        out_gltf.write_text(json.dumps(part_doc, ensure_ascii=False), encoding="utf-8")
        entry = {
            "part_id": part_id,
            "category": cat,
            "display_name": disp,
            "gltf_path": str(out_gltf),
            "thumb_path": str(part_dir / "thumb.png"),
            "materials": [cat],
            "source_label": source_label,
            "prim_count": len(items),
        }
        idx = load_part_library_index(lib_dir)
        # Avoid exact (category, display_name) duplicates
        idx["parts"] = [p for p in idx["parts"] if not (p["category"] == cat and p["display_name"] == disp)]
        idx["parts"].append(entry)
        save_part_library_index(lib_dir, idx)
        created.append(entry)
    return created


def delete_part_from_library(lib_dir: Path, part_id: str) -> bool:
    idx = load_part_library_index(lib_dir)
    kept = []
    removed = False
    for p in idx.get("parts", []):
        if p["part_id"] == part_id:
            gp = Path(p["gltf_path"]).parent
            if gp.exists() and lib_dir.resolve() in gp.resolve().parents:
                shutil.rmtree(gp, ignore_errors=True)
            removed = True
        else:
            kept.append(p)
    idx["parts"] = kept
    save_part_library_index(lib_dir, idx)
    return removed


def bake_stocking_overlay_png(
    skin_png: Path,
    out_png: Path,
    mode: int,
    color_rgb: tuple[float, float, float],
    opacity: float,
    height_ratio: float = 0.78,
) -> Path:
    """Bake a stocking/tights/fishnet overlay onto a Starlit Season `_skin` PNG texture for UE4 export."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(skin_png) as src:
        base = src.convert("RGBA")
    if mode <= 0 or opacity <= 0.01:
        base.save(out_png, "PNG")
        return out_png

    w, h = base.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    r = int(max(0, min(255, round(color_rgb[0] * 255))))
    g = int(max(0, min(255, round(color_rgb[1] * 255))))
    b = int(max(0, min(255, round(color_rgb[2] * 255))))
    a = int(max(0, min(245, round(opacity * 255))))

    # Starlit Season body skin UV places legs in the lower band (v from ~0.48 to 1.0)
    top_y = int(h * max(0.35, min(0.92, 1.0 - height_ratio * 0.62)))
    if mode == 1:
        draw.rectangle([0, top_y, w, h], fill=(r, g, b, a))
    elif mode == 2:
        step = max(8, w // 64)
        for x in range(-h, w + h, step):
            draw.line([(x, top_y), (x + (h - top_y), h)], fill=(r, g, b, a), width=2)
            draw.line([(x, h), (x + (h - top_y), top_y)], fill=(r, g, b, a), width=2)

    merged = Image.alpha_composite(base, overlay)
    merged.save(out_png, "PNG")
    return out_png
