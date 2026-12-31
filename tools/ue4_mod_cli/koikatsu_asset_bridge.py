"""UnityPy bridge for extracting Koikatsu / Koikatsu Sunshine modular hair (.unity3d / .zipmod),
official thumbnails, and face makeup PNGs directly into glTF 2.0 + PNG for Starlit Season 3D Studio.
"""

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

KOIKATSU_HAIR_CATEGORIES: list[tuple[str, str]] = [
    ("front", "💇 前发"),
    ("back", "🎀 后发"),
    ("side", "✨ 侧发"),
    ("ahoge", "🌱 呆毛/饰发"),
]


def _slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_\-]+", "_", text).strip("_")[:56] or "kk_part"


def _parse_obj_text(obj_text: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """Parse UnityPy Mesh.export() Wavefront OBJ into indexed (pos, nrm, uv, indices) arrays."""
    vs: list[tuple[float, float, float]] = []
    vts: list[tuple[float, float]] = []
    vns: list[tuple[float, float, float]] = []
    vert_map: dict[tuple[int, int, int], int] = {}
    out_pos: list[tuple[float, float, float]] = []
    out_nrm: list[tuple[float, float, float]] = []
    out_uv: list[tuple[float, float]] = []
    indices: list[int] = []

    for raw_line in obj_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("v "):
            p = line.split()
            if len(p) >= 4:
                # Unity left-handed -> glTF right-handed: flip X
                vs.append((-float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("vt "):
            p = line.split()
            if len(p) >= 3:
                out_v = 1.0 - float(p[2])
                vts.append((float(p[1]), out_v))
        elif line.startswith("vn "):
            p = line.split()
            if len(p) >= 4:
                vns.append((-float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith("f "):
            tokens = line.split()[1:]
            if len(tokens) < 3:
                continue
            face_idx: list[int] = []
            for tok in tokens:
                parts = tok.split("/")
                vi = int(parts[0]) - 1 if parts[0] else 0
                ti = int(parts[1]) - 1 if len(parts) > 1 and parts[1] else -1
                ni = int(parts[2]) - 1 if len(parts) > 2 and parts[2] else -1
                key = (vi, ti, ni)
                idx = vert_map.get(key)
                if idx is None:
                    idx = len(out_pos)
                    vert_map[key] = idx
                    out_pos.append(vs[vi] if 0 <= vi < len(vs) else (0.0, 0.0, 0.0))
                    out_uv.append(vts[ti] if 0 <= ti < len(vts) else (0.0, 0.0))
                    out_nrm.append(vns[ni] if 0 <= ni < len(vns) else (0.0, 1.0, 0.0))
                face_idx.append(idx)
            # Triangulate fan and flip winding (a, c, b) to compensate X-flip
            a = face_idx[0]
            for i in range(1, len(face_idx) - 1):
                indices.extend([a, face_idx[i + 1], face_idx[i]])

    if not out_pos or not indices:
        return None
    pos = np.asarray(out_pos, dtype=np.float32)
    nrm = np.asarray(out_nrm, dtype=np.float32)
    uv = np.asarray(out_uv, dtype=np.float32)
    idx_arr = np.asarray(indices, dtype=np.uint32)
    return pos, nrm, uv, idx_arr


def write_simple_gltf(
    out_gltf: Path,
    pos: np.ndarray,
    nrm: np.ndarray,
    uv: np.ndarray,
    indices: np.ndarray,
    material_name: str = "MI_kk_hair",
) -> Path:
    """Write a clean, valid glTF 2.0 (.gltf + .bin) for a Koikatsu mesh."""
    out_gltf.parent.mkdir(parents=True, exist_ok=True)
    bin_path = out_gltf.with_suffix(".bin")

    pos_b = np.ascontiguousarray(pos, dtype=np.float32).tobytes()
    nrm_b = np.ascontiguousarray(nrm, dtype=np.float32).tobytes()
    uv_b = np.ascontiguousarray(uv, dtype=np.float32).tobytes()
    idx_b = np.ascontiguousarray(indices, dtype=np.uint32).tobytes()

    blob = bytearray()
    off_pos = len(blob); blob.extend(pos_b)
    off_nrm = len(blob); blob.extend(nrm_b)
    off_uv = len(blob); blob.extend(uv_b)
    off_idx = len(blob); blob.extend(idx_b)
    bin_path.write_bytes(bytes(blob))

    pmin = [float(x) for x in pos.min(axis=0)]
    pmax = [float(x) for x in pos.max(axis=0)]

    doc = {
        "asset": {"version": "2.0", "generator": "UE4-Anime-Port KoikatsuBridge"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": out_gltf.stem}],
        "materials": [{"name": material_name}],
        "buffers": [{"uri": bin_path.name, "byteLength": len(blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": off_pos, "byteLength": len(pos_b), "target": 34962},
            {"buffer": 0, "byteOffset": off_nrm, "byteLength": len(nrm_b), "target": 34962},
            {"buffer": 0, "byteOffset": off_uv, "byteLength": len(uv_b), "target": 34962},
            {"buffer": 0, "byteOffset": off_idx, "byteLength": len(idx_b), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": pmin, "max": pmax},
            {"bufferView": 1, "componentType": 5126, "count": len(nrm), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5126, "count": len(uv), "type": "VEC2"},
            {"bufferView": 3, "componentType": 5125, "count": len(indices), "type": "SCALAR", "min": [0], "max": [int(indices.max())]},
        ],
        "meshes": [
            {
                "name": out_gltf.stem,
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                        "indices": 3,
                        "material": 0,
                    }
                ],
            }
        ],
    }
    out_gltf.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return out_gltf


def load_koikatsu_hair_index(lib_dir: Path) -> dict[str, Any]:
    ip = lib_dir / "hair_index.json"
    if not ip.exists():
        return {"version": 1, "updated_at": "", "items": []}
    return json.loads(ip.read_text(encoding="utf-8"))


def save_koikatsu_hair_index(lib_dir: Path, data: dict[str, Any]) -> Path:
    lib_dir.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = datetime.now().isoformat(timespec="seconds")
    ip = lib_dir / "hair_index.json"
    ip.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ip


def delete_koikatsu_hair_items(lib_dir: Path, item_ids: list[str]) -> int:
    """Delete selected Koikatsu hair items from `lib_dir` and update `hair_index.json`."""
    import shutil

    id_set = set(item_ids)
    idx = load_koikatsu_hair_index(lib_dir)
    kept: list[dict[str, Any]] = []
    removed = 0
    for it in idx.get("items", []):
        if it["item_id"] in id_set:
            gdir = Path(it["gltf_path"]).parent
            if gdir.exists() and lib_dir.resolve() in gdir.resolve().parents:
                shutil.rmtree(gdir, ignore_errors=True)
            removed += 1
        else:
            kept.append(it)
    idx["items"] = kept
    save_koikatsu_hair_index(lib_dir, idx)
    return removed


def _hair_category_from_name(bundle_name: str) -> str:
    low = bundle_name.lower()
    if "hair_f_" in low or "_f_" in low or "front" in low:
        return "front"
    if "hair_b_" in low or "_b_" in low or "back" in low:
        return "back"
    if "hair_s_" in low or "_s_" in low or "side" in low:
        return "side"
    return "ahoge"


def _normalize_kk_hair_mesh(pos: np.ndarray, category: str = "front") -> np.ndarray:
    """Normalize a Koikatsu hair mesh by auto-aligning its 96th-percentile crown Y to Starlit Season's
    skull reference (+0.226m front/back, +0.162m side), handling both KK1 and KKS pivot differences."""
    p = pos.copy()
    ymax = float(p[:, 1].max())
    if ymax > 0.85:
        p[:, 1] -= 1.455
    p *= 0.96
    p[:, 2] += 0.014
    target_y = {"front": 0.226, "back": 0.228, "side": 0.162}.get(category)
    if target_y is not None and len(p) > 0:
        cur_p96 = float(np.percentile(p[:, 1], 96))
        p[:, 1] += (target_y - cur_p96)
    if category == "front" and len(p) > 0:
        cur_z95 = float(np.percentile(p[:, 2], 95))
        if cur_z95 > 0.132:
            p[:, 2] -= (cur_z95 - 0.126)
    return p


def _convert_kk_hair_mask_to_albedo(src_png: Path, dst_png: Path) -> Path:
    """Convert Koikatsu's RGB channel-packed hair shader mask (R=strand shade, G=gloss highlight,
    B=root mask, A=alpha) into a clean anime chestnut albedo PNG (zero neon-red or neon-green!)."""
    with Image.open(src_png) as im:
        arr = np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0
    r, g, b, a = arr[..., 0], arr[..., 1], arr[..., 2], arr[..., 3]
    # Unconditionally synthesize clean anime strand shading from R/luminance + soft highlight from G
    lum = np.clip(0.55 * r + 0.35 * g + 0.10 * b, 0.0, 1.0)
    shade = np.clip(0.52 + 0.42 * lum, 0.36, 1.0)
    out = np.zeros_like(arr)
    out[..., 0] = np.clip(0.66 * shade + 0.08 * g, 0.0, 1.0)
    out[..., 1] = np.clip(0.44 * shade + 0.06 * g, 0.0, 1.0)
    out[..., 2] = np.clip(0.38 * shade + 0.05 * g, 0.0, 1.0)
    out[..., 3] = a
    Image.fromarray(np.clip(out * 255.0, 0, 255).astype(np.uint8), mode="RGBA").save(str(dst_png))
    return dst_png


def extract_koikatsu_hair_bundles(
    raw_chara_dir: Path,
    out_lib_dir: Path,
    max_per_category: int = 36,
) -> dict[str, Any]:
    """Extract modular Koikatsu Sunshine hair bundles (`bo_hair_f/b/s/o`, `ao_hair_*`) and
    their official `thumb/` PNGs via UnityPy into `out_lib_dir`."""
    import UnityPy  # type: ignore

    out_lib_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir = out_lib_dir / "thumbs"
    thumbs_dir.mkdir(exist_ok=True)

    # 1. Extract all official Koikatsu thumbnails from thumb/*.unity3d
    thumb_map: dict[str, Path] = {}
    thumb_src_dir = raw_chara_dir / "thumb"
    if thumb_src_dir.exists():
        for tb in sorted(thumb_src_dir.glob("*hair*.unity3d")):
            try:
                env = UnityPy.load(str(tb))
                for obj in env.objects:
                    if obj.type.name == "Texture2D":
                        tex = obj.read()
                        tname = getattr(tex, "m_Name", "") or getattr(tex, "name", "")
                        if not tname:
                            continue
                        tp = thumbs_dir / f"{_slug(tname)}.png"
                        if not tp.exists():
                            tex.image.save(str(tp))
                        # Index by numeric IDs e.g. f_00_01 / b_00_12
                        thumb_map[tname.lower()] = tp
                        m = re.search(r"([fbso]_\d+_\d+)", tname.lower())
                        if m:
                            thumb_map[m.group(1)] = tp
                        m2 = re.search(r"(\d{2,3}_\d{2,3})", tname.lower())
                        if m2:
                            thumb_map[m2.group(1)] = tp
            except Exception:
                continue

    # 2. Extract actual 3D hair meshes from bo_hair_*.unity3d & ao_hair_*.unity3d
    items: list[dict[str, Any]] = []
    cat_counts: dict[str, int] = {"front": 0, "back": 0, "side": 0, "ahoge": 0}
    seen_ids: set[str] = set()

    bundles = sorted(
        p for p in raw_chara_dir.glob("*hair*.unity3d")
        if p.is_file()
    )
    for bpath in bundles:
        cat = _hair_category_from_name(bpath.stem)
        if cat_counts.get(cat, 0) >= max_per_category:
            continue
        try:
            env = UnityPy.load(str(bpath))
        except Exception:
            continue

        # Collect any diffuse hair Texture2D inside this bundle
        bundle_tex_png: Path | None = None
        for obj in env.objects:
            if obj.type.name == "Texture2D":
                try:
                    tex = obj.read()
                    tname = (getattr(tex, "m_Name", "") or "").lower()
                    if any(k in tname for k in ("col", "main", "hair", "tex")) and "nml" not in tname and "mask" not in tname:
                        cand = out_lib_dir / "textures" / f"{_slug(bpath.stem)}_{_slug(tname)}.png"
                        cand.parent.mkdir(parents=True, exist_ok=True)
                        if not cand.exists():
                            tex.image.convert("RGBA").save(str(cand))
                        bundle_tex_png = cand
                        break
                except Exception:
                    continue

        # Export Mesh objects (group sub-parts of the same hair ID if multiple meshes exist)
        meshes_by_group: dict[str, list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]] = {}
        for obj in env.objects:
            if obj.type.name != "Mesh":
                continue
            try:
                mesh = obj.read()
                mname = getattr(mesh, "m_Name", "") or getattr(mesh, "name", "") or bpath.stem
                mlow = mname.lower()
                if any(bad in mlow for bad in ("outline", "shadow", "ribbon", "ribon", "pin", "rubber", "gom", "band", "clip", "cap", "hat", "acs")):
                    continue
                if cat in ("front", "back", "side") and not re.search(r"hair_[fbs]_\d+", mlow):
                    continue
                obj_txt = mesh.export()
                parsed = _parse_obj_text(obj_txt)
                if parsed is None or len(parsed[0]) < 250:
                    continue
                m_grp = re.search(r"(hair_[fbso]_\d+|acs_hair_\d+)", mlow)
                grp = m_grp.group(1) if m_grp else _slug(mname)
                meshes_by_group.setdefault(grp, []).append(parsed)
            except Exception:
                continue

        for grp, parts in sorted(meshes_by_group.items()):
            if cat_counts.get(cat, 0) >= max_per_category:
                break
            item_id = f"kk_{cat}_{_slug(bpath.stem)}_{_slug(grp)}"
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)

            # Merge sub-meshes belonging to the same hair item
            pos_list, nrm_list, uv_list, idx_list = [], [], [], []
            v_off = 0
            for p, n, u, ix in parts:
                pos_list.append(_normalize_kk_hair_mesh(p, category=cat))
                nrm_list.append(n)
                uv_list.append(u)
                idx_list.append(ix + v_off)
                v_off += len(p)

            pos_all = np.vstack(pos_list)
            nrm_all = np.vstack(nrm_list)
            uv_all = np.vstack(uv_list)
            idx_all = np.concatenate(idx_list)

            item_dir = out_lib_dir / cat / item_id
            item_dir.mkdir(parents=True, exist_ok=True)
            out_gltf = item_dir / f"{item_id}.gltf"
            write_simple_gltf(out_gltf, pos_all, nrm_all, uv_all, idx_all, material_name=f"MI_kk_hair_{grp}")

            # Convert Koikatsu channel-packed mask texture into clean anime hair albedo PNG
            tex_dst = item_dir / f"T_kk_hair_{item_id}.png"
            if bundle_tex_png and bundle_tex_png.exists():
                _convert_kk_hair_mask_to_albedo(bundle_tex_png, tex_dst)
            else:
                # Subtle vertical anime hair strand gradient in warm chestnut (cleanly recolorable via HSV!)
                grad = np.zeros((256, 256, 4), dtype=np.uint8)
                ys = np.linspace(0.75, 1.0, 256)[:, None]
                grad[..., 0] = np.clip(168 * ys, 0, 255).astype(np.uint8)
                grad[..., 1] = np.clip(112 * ys, 0, 255).astype(np.uint8)
                grad[..., 2] = np.clip(96 * ys, 0, 255).astype(np.uint8)
                grad[..., 3] = 255
                Image.fromarray(grad, mode="RGBA").save(str(tex_dst))

            # Match official Koikatsu thumbnail
            thumb_p = ""
            m_num = re.search(r"([fbso])_(\d+)", grp)
            if m_num:
                letter, num = m_num.group(1), m_num.group(2)
                for tk, tp in thumb_map.items():
                    if f"_{letter}_" in tk and tk.endswith(f"_{num}"):
                        thumb_p = str(tp)
                        break

            cat_zh = {"front": "前发", "back": "后发", "side": "侧发", "ahoge": "呆毛"}[cat]
            items.append(
                {
                    "item_id": item_id,
                    "category": cat,
                    "display_name": f"恋活{cat_zh} #{cat_counts[cat] + 1:02d} ({grp[-6:]})",
                    "gltf_path": str(out_gltf),
                    "texture_path": str(tex_dst),
                    "thumb_path": thumb_p,
                    "source_bundle": bpath.name,
                    "vertex_count": int(len(pos_all)),
                }
            )
            cat_counts[cat] += 1

    data = {"version": 1, "counts": cat_counts, "thumb_count": len(thumb_map), "items": items}
    save_koikatsu_hair_index(out_lib_dir, data)
    return data


def import_koikatsu_zipmod_hair(zipmod_path: Path, out_lib_dir: Path, category: str = "back") -> list[dict[str, Any]]:
    """Extract 3D hair meshes from a Koikatsu `.zipmod` sideloader pack into `out_lib_dir`."""
    import tempfile
    import UnityPy  # type: ignore

    idx = load_koikatsu_hair_index(out_lib_dir)
    added: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="kk_zipmod_") as td:
        with zipfile.ZipFile(zipmod_path, "r") as zf:
            zf.extractall(td)
        for u3d in sorted(Path(td).rglob("*.unity3d")):
            if "thumb" in u3d.as_posix().lower():
                continue
            try:
                env = UnityPy.load(str(u3d))
                for obj in env.objects:
                    if obj.type.name != "Mesh":
                        continue
                    mesh = obj.read()
                    mname = getattr(mesh, "m_Name", "") or u3d.stem
                    parsed = _parse_obj_text(mesh.export())
                    if parsed is None:
                        continue
                    pos, nrm, uv, ix = parsed
                    pos = _normalize_kk_hair_mesh(pos)
                    item_id = f"kk_mod_{_slug(zipmod_path.stem)}_{_slug(mname)}"
                    item_dir = out_lib_dir / category / item_id
                    item_dir.mkdir(parents=True, exist_ok=True)
                    out_gltf = item_dir / f"{item_id}.gltf"
                    write_simple_gltf(out_gltf, pos, nrm, uv, ix, material_name=f"MI_kk_mod_{mname}")
                    entry = {
                        "item_id": item_id,
                        "category": category,
                        "display_name": f"{zipmod_path.stem[:14]} ({mname[:8]})",
                        "gltf_path": str(out_gltf),
                        "texture_path": "",
                        "thumb_path": "",
                        "source_bundle": zipmod_path.name,
                        "vertex_count": int(len(pos)),
                    }
                    idx["items"].append(entry)
                    added.append(entry)
            except Exception:
                continue
    save_koikatsu_hair_index(out_lib_dir, idx)
    return added
