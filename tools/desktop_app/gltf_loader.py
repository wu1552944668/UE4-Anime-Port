"""glTF 2.0 binary mesh loader + Starlit Season retail & community mod .pak -> glTF/PNG extractor."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from tools.ue4_mod_cli.asset_db import costume_ue4_folder

COMPONENT_DTYPES = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
TYPE_COUNTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT4": 16,
}

AUX_TEX_SUFFIXES = ("_nml", "_lut", "_ref", "_sdw", "_cmask", "_mask", "_emi", "_ao", "_dmy")
BASE_TEX_RE = re.compile(
    r"Name\s*=\s*(?:BaseTexture|baseTexture)\s*\}\s*ParameterValue\s*=\s*Texture2D'[^']*?/([A-Za-z0-9_]+)\.",
    re.DOTALL,
)
ALPHA_TEX_RE = re.compile(
    r"Name\s*=\s*(?:AlphaTexture|OpacityMaskTexture)\s*\}\s*ParameterValue\s*=\s*Texture2D'[^']*?/([A-Za-z0-9_]+)\.",
    re.DOTALL,
)
BLEND_MODE_RE = re.compile(r"BlendMode\s*=\s*([A-Za-z0-9_]+)")
VARIANT_SUFFIX_RE = re.compile(r"^cos\d+([a-z])$", re.IGNORECASE)
DUMP_MAT_RE = re.compile(
    r"(?:Loading package:\s*[^\r\n]*?/([A-Za-z0-9_]+)\.uasset|"
    r"Import\((?:Material|MaterialInstanceConstant)'([A-Za-z0-9_]+)'\)|"
    r"Import\((MI_[A-Za-z0-9_]+)\))"
)
COS_TOKEN_RE = re.compile(r"(cos\d{3})", re.IGNORECASE)
PRIV_TOKEN_RE = re.compile(r"(priv_?\d{3}_chr\d{4})", re.IGNORECASE)


@dataclass
class MeshPrimitiveData:
    positions: np.ndarray  # (N, 3) float32
    normals: np.ndarray  # (N, 3) float32
    uvs: np.ndarray  # (N, 2) float32
    indices: np.ndarray  # (M,) uint32
    material_name: str = ""
    texture_path: Path | None = None
    is_outline: bool = False
    is_skin: bool = False
    is_face: bool = False
    alpha_mode: str = "opaque"  # "opaque" | "mask" | "blend"
    skip_render: bool = False


@dataclass
class LoadedModel:
    name: str
    gltf_path: Path
    primitives: list[MeshPrimitiveData] = field(default_factory=list)
    bbox_min: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=np.float32))
    bbox_max: np.ndarray = field(default_factory=lambda: np.ones(3, dtype=np.float32))
    head_anchor: tuple[float, float, float] = (0.0, 1.37547, 0.0046)


def merge_loaded_models(models: list[LoadedModel]) -> LoadedModel | None:
    """Combine complementary meshes of a multi-part costume (e.g. cos008 inner body + outer dress)."""
    if not models:
        return None
    if len(models) == 1:
        return models[0]
    merged_prims: list[MeshPrimitiveData] = []
    mins: list[np.ndarray] = []
    maxs: list[np.ndarray] = []
    for m in models:
        merged_prims.extend(m.primitives)
        mins.append(m.bbox_min)
        maxs.append(m.bbox_max)
    return LoadedModel(
        name="+".join(m.name for m in models),
        gltf_path=models[0].gltf_path,
        primitives=merged_prims,
        bbox_min=np.min(np.vstack(mins), axis=0),
        bbox_max=np.max(np.vstack(maxs), axis=0),
        head_anchor=models[0].head_anchor,
    )


def _read_accessor(gltf: dict[str, Any], buffers: list[bytes], acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    buf = buffers[bv.get("buffer", 0)]
    dtype = np.dtype(COMPONENT_DTYPES[acc["componentType"]])
    num_comp = TYPE_COUNTS[acc["type"]]
    count = int(acc["count"])
    byte_offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    stride = int(bv.get("byteStride", 0))
    item_bytes = dtype.itemsize * num_comp

    if stride and stride != item_bytes:
        raw = np.frombuffer(buf, dtype=np.uint8, count=stride * count, offset=byte_offset)
        raw = raw.reshape((count, stride))[:, :item_bytes]
        arr = np.frombuffer(raw.tobytes(), dtype=dtype).reshape((count, num_comp))
    else:
        arr = np.frombuffer(buf, dtype=dtype, count=count * num_comp, offset=byte_offset)
        if num_comp > 1:
            arr = arr.reshape((count, num_comp))
    return arr.copy()


def _compute_head_anchor(gltf: dict[str, Any]) -> tuple[float, float, float]:
    """Compute world-space position of AO_Head / SC_Head from glTF skeleton nodes."""
    nodes = gltf.get("nodes", [])
    if not nodes:
        return (0.0, 1.37547, 0.0046)
    parent_map: dict[int, int] = {}
    target_idx: int | None = None
    for idx, nd in enumerate(nodes):
        for child in nd.get("children", []):
            parent_map[child] = idx
        nm = nd.get("name", "")
        if nm in ("AO_Head", "SC_Head", "SO_Head") and target_idx is None:
            target_idx = idx
    if target_idx is None:
        return (0.0, 1.37547, 0.0046)

    chain: list[int] = []
    cur: int | None = target_idx
    while cur is not None:
        chain.append(cur)
        cur = parent_map.get(cur)
    chain.reverse()

    mat = np.eye(4, dtype=np.float64)
    for ci in chain:
        nd = nodes[ci]
        t = nd.get("translation", [0.0, 0.0, 0.0])
        qx, qy, qz, qw = nd.get("rotation", [0.0, 0.0, 0.0, 1.0])
        s = nd.get("scale", [1.0, 1.0, 1.0])
        rot = np.array(
            [
                [1.0 - 2.0 * (qy * qy + qz * qz), 2.0 * (qx * qy - qz * qw), 2.0 * (qx * qz + qy * qw)],
                [2.0 * (qx * qy + qz * qw), 1.0 - 2.0 * (qx * qx + qz * qz), 2.0 * (qy * qz - qx * qw)],
                [2.0 * (qx * qz - qy * qw), 2.0 * (qy * qz + qx * qw), 1.0 - 2.0 * (qx * qx + qy * qy)],
            ],
            dtype=np.float64,
        )
        loc = np.eye(4, dtype=np.float64)
        loc[:3, :3] = rot * np.array(s, dtype=np.float64)
        loc[:3, 3] = t
        mat = mat @ loc

    pos = mat[:3, 3]
    if float(pos[1]) < 0.8:
        return (0.0, 1.37547, 0.0046)
    return (float(pos[0]), float(pos[1]), float(pos[2]))


def extract_uasset_material_names(uasset_path: Path | None) -> list[str]:
    """Read MI_* material slot names from the original .uasset name table."""
    if not uasset_path or not uasset_path.exists():
        return []
    data = uasset_path.read_bytes()
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in re.findall(rb"MI_[A-Za-z0-9_]+", data):
        s = raw.decode("ascii", errors="ignore")
        if s not in seen:
            seen.add(s)
            ordered.append(s)
    return ordered


def _is_base_diffuse_png(p: Path) -> bool:
    stem = p.stem.lower()
    if stem.startswith("dummy_") or stem.startswith("_alpha_comp_") or stem in (
        "black",
        "defaultnoise",
        "celshadershadowtable",
        "celshaderspeculortable",
        "defaulttoonskintable",
    ):
        return False
    if "alpha" in stem:
        return False
    return not any(stem.endswith(suf) for suf in AUX_TEX_SUFFIXES)


def _is_skin_tex_stem(stem: str) -> bool:
    s = stem.lower()
    return "skin" in s or bool(re.match(r"^t_chr_chr\d{4}_skin", s))


def _parse_material_props(primary_dirs: list[Path], fallback_dirs: list[Path] | None = None) -> dict[str, dict[str, str]]:
    """Parse UModel Material/*.props.txt & *.mat with primary (mod) priority and retail fallback inheritance."""
    props_map: dict[str, dict[str, str]] = {}

    def _ingest_dir(d: Path, is_fallback: bool) -> None:
        if not d.exists():
            return
        for p in d.rglob("*.props.txt"):
            mat_key = p.name[: -len(".props.txt")].lower()
            txt = p.read_text(encoding="utf-8", errors="ignore")
            m_tex = BASE_TEX_RE.search(txt)
            m_alpha = ALPHA_TEX_RE.search(txt)
            m_blend = BLEND_MODE_RE.search(txt)
            btex = m_tex.group(1) if m_tex else ""
            atex = m_alpha.group(1) if m_alpha else ""
            bmode = m_blend.group(1) if m_blend else ""

            if mat_key not in props_map:
                props_map[mat_key] = {
                    "base_tex": btex,
                    "alpha_tex": atex,
                    "blend_mode": bmode or "BLEND_Opaque",
                }
            elif is_fallback:
                # Fill in inherited base_tex / blend_mode if mod MaterialInstance left BaseTexture=None
                cur = props_map[mat_key]
                if not cur["base_tex"] and btex:
                    cur["base_tex"] = btex
                if not cur["alpha_tex"] and atex:
                    cur["alpha_tex"] = atex

        for p in d.rglob("*.mat"):
            mat_key = p.stem.lower()
            entry = props_map.setdefault(mat_key, {"base_tex": "", "alpha_tex": "", "blend_mode": "BLEND_Opaque"})
            if entry["base_tex"]:
                continue
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "=" not in line:
                    continue
                k, v = [x.strip() for x in line.split("=", 1)]
                vl = v.lower()
                if (k == "Diffuse" or k.startswith("Other[")) and not vl.startswith("dummy_") and vl != "black":
                    if not any(vl.endswith(suf) for suf in AUX_TEX_SUFFIXES) and "table" not in vl and "alpha" not in vl:
                        entry["base_tex"] = v
                        break

    for pd in primary_dirs:
        _ingest_dir(pd, is_fallback=False)
    for fd in fallback_dirs or []:
        _ingest_dir(fd, is_fallback=True)
    return props_map


def _composite_base_and_alpha_png(base_png: Path, alpha_png: Path, out_dir: Path) -> Path:
    """Bake a separate AlphaTexture mask into BaseTexture RGBA for translucent mod outfits (e.g. 8_Translucent_Shirt)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    comp_path = out_dir / f"_alpha_comp_{base_png.stem}_{alpha_png.stem}.png"
    if comp_path.exists():
        return comp_path
    base_img = Image.open(base_png).convert("RGBA")
    alpha_img = Image.open(alpha_png).convert("RGBA")
    if alpha_img.size != base_img.size:
        alpha_img = alpha_img.resize(base_img.size, Image.Resampling.BILINEAR)
    b_arr = np.array(base_img, dtype=np.uint8)
    a_arr = np.array(alpha_img, dtype=np.uint8)
    # Use alpha channel if non-trivial, otherwise luminance of RGB mask
    if int(a_arr[..., 3].min()) < 245 and int(a_arr[..., 3].max()) > 10:
        mask = a_arr[..., 3]
    else:
        mask = np.clip(a_arr[..., :3].mean(axis=-1), 35, 255).astype(np.uint8)
    b_arr[..., 3] = mask
    Image.fromarray(b_arr, mode="RGBA").save(comp_path, "PNG")
    return comp_path


def _resolve_dummy_material_slots(
    raw_mat_names: list[str],
    dump_mats: list[str],
    lod_map: list[int],
    uasset_mats: list[str],
) -> list[str]:
    """Replace UModel's dummy_material_K placeholders with exact MI_* names from -dump + LODMaterialMap."""
    if not any((not m or m.lower().startswith("dummy_material")) for m in raw_mat_names):
        return raw_mat_names

    n = len(raw_mat_names)
    resolved = list(raw_mat_names)

    if dump_mats:
        # Step 1: exact 1-to-1 length match when no LODMaterialMap remap exists
        if len(dump_mats) == n and not lod_map:
            for i in range(n):
                if not resolved[i] or resolved[i].lower().startswith("dummy_material"):
                    resolved[i] = dump_mats[i]
            return resolved

        # Step 2: apply explicit LODMaterialMap[sec] >= 0 mappings first
        for i in range(n):
            if not resolved[i] or resolved[i].lower().startswith("dummy_material"):
                if i < len(lod_map) and 0 <= lod_map[i] < len(dump_mats):
                    resolved[i] = dump_mats[lod_map[i]]

        # Step 3: fill remaining dummy slots in serialized order from unused dump_mats
        already = {m.lower() for m in resolved if m and not m.lower().startswith("dummy_material")}
        remaining = [m for m in dump_mats if m.lower() not in already]
        rem_idx = 0
        for i in range(n):
            if not resolved[i] or resolved[i].lower().startswith("dummy_material"):
                if rem_idx < len(remaining):
                    resolved[i] = remaining[rem_idx]
                    rem_idx += 1
                elif i < len(dump_mats):
                    resolved[i] = dump_mats[i]
                else:
                    resolved[i] = dump_mats[-1]
        return resolved

    # Fallback if only alphabetical uasset_mats are available
    if uasset_mats:
        for i in range(n):
            if not resolved[i] or resolved[i].lower().startswith("dummy_material"):
                resolved[i] = uasset_mats[min(i, len(uasset_mats) - 1)]
    return resolved


def resolve_primitive_textures(
    prim_count: int,
    prim_vert_counts: list[int],
    material_names: list[str],
    texture_files: list[Path],
    fallback_skin_png: Path | None = None,
    prim_x_spans: list[float] | None = None,
    prim_y_maxs: list[float] | None = None,
    material_props: dict[str, dict[str, str]] | None = None,
    variant_letter: str = "",
) -> list[tuple[str, Path | None, bool, bool]]:
    """Backward-compatible wrapper returning (mat_name, texture_path, is_outline, is_skin)."""
    detailed = resolve_primitive_materials(
        prim_count=prim_count,
        prim_vert_counts=prim_vert_counts,
        material_names=material_names,
        texture_files=texture_files,
        fallback_skin_png=fallback_skin_png,
        prim_x_spans=prim_x_spans,
        prim_y_maxs=prim_y_maxs,
        material_props=material_props,
        variant_letter=variant_letter,
    )
    return [(d["material_name"], d["texture_path"], d["is_outline"], d["is_skin"]) for d in detailed]


def resolve_primitive_materials(
    prim_count: int,
    prim_vert_counts: list[int],
    material_names: list[str],
    texture_files: list[Path],
    fallback_skin_png: Path | None = None,
    prim_x_spans: list[float] | None = None,
    prim_y_maxs: list[float] | None = None,
    material_props: dict[str, dict[str, str]] | None = None,
    variant_letter: str = "",
    composite_cache_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Accurately bind each glTF primitive to its diffuse PNG, alpha blend mode, skin/face/outline flags."""
    props = material_props or {}
    # Keep first occurrence so primary (mod) PNGs take priority over fallback (retail) PNGs with same stem!
    png_by_stem: dict[str, Path] = {}
    for p in texture_files:
        k = p.stem.lower()
        if k not in png_by_stem:
            png_by_stem[k] = p

    diffuse_pngs = [p for p in texture_files if _is_base_diffuse_png(p)]
    skin_pngs = [p for p in diffuse_pngs if _is_skin_tex_stem(p.stem)]
    cloth_pngs = [
        p
        for p in diffuse_pngs
        if not _is_skin_tex_stem(p.stem) and "face" not in p.stem.lower() and "hair" not in p.stem.lower()
    ]

    has_explicit_outline = any("outline" in m.lower() for m in material_names if m)
    heuristic_outline_count = 0
    if not has_explicit_outline and prim_count >= 2:
        if prim_count == 2 and prim_vert_counts[0] == prim_vert_counts[1]:
            heuristic_outline_count = 1
        elif prim_count >= 5 and all(not m or m.startswith("slot_") or m.startswith("dummy_") for m in material_names):
            heuristic_outline_count = 2
    non_outline_end = max(1, prim_count - heuristic_outline_count)

    results: list[dict[str, Any]] = []
    cloth_cursor = 0

    for idx in range(prim_count):
        mat_name = material_names[idx] if idx < len(material_names) and material_names[idx] else f"slot_{idx}"
        mlow = mat_name.lower()

        is_outline = ("outline" in mlow) if has_explicit_outline else (idx >= non_outline_end)
        skip_render = False
        is_face = "face" in mlow
        alpha_mode = "opaque"

        x_span = prim_x_spans[idx] if (prim_x_spans and idx < len(prim_x_spans)) else 0.0
        y_max = prim_y_maxs[idx] if (prim_y_maxs and idx < len(prim_y_maxs)) else 0.0
        v_cnt = prim_vert_counts[idx] if idx < len(prim_vert_counts) else 0

        is_skin = False
        if not is_outline:
            if "body_skin" in mlow or mlow.endswith("_skin") or "_nail" in mlow or "body_skmo" in mlow:
                is_skin = True
            elif not is_face and "hair" not in mlow and prim_count >= 3 and not mlow.startswith("mi_chr_"):
                if y_max > 1.345 or x_span > 1.15 or (v_cnt < 500 and x_span > 0.95):
                    is_skin = True

        tex: Path | None = None
        if not is_outline:
            pinfo = props.get(mlow, {})
            btex = pinfo.get("base_tex", "").lower()
            atex = pinfo.get("alpha_tex", "").lower()
            bmode = pinfo.get("blend_mode", "BLEND_Opaque")

            if "eyelens_mask" in mlow:
                skip_render = True
            elif "eyelens" in mlow:
                static_key = btex.replace("_collect", "") if btex else ""
                tex = png_by_stem.get(static_key) or png_by_stem.get(btex)
                if not tex:
                    for k, p in png_by_stem.items():
                        if k.endswith("_face_eyelens"):
                            tex = p
                            break
                alpha_mode = "blend"
            elif "eyebrow" in mlow or "eyeshadow" in mlow or "face_iris" in mlow:
                tex = png_by_stem.get(btex)
                alpha_mode = "blend"
            elif "face_eyebase" in mlow or "face_base" in mlow or "face_constant" in mlow:
                tex = png_by_stem.get(btex)
                alpha_mode = "opaque"
            elif is_skin:
                # Always prefer the currently selected idol's skin tone texture for seamless neck/body skin!
                tex = fallback_skin_png or png_by_stem.get(btex) or (skin_pngs[0] if skin_pngs else None)
            else:
                if btex:
                    if variant_letter and "_a_" in btex:
                        v_key = btex.replace("_a_", f"_{variant_letter.lower()}_")
                        tex = png_by_stem.get(v_key)
                    if not tex:
                        tex = png_by_stem.get(btex)

                # Try matching MI_chr_body_cos015_a_02_A -> T_chr_body_cos015_a_02 directly by stem prefix!
                if not tex and mlow.startswith("mi_chr_body_"):
                    core = re.sub(r"_(?:[a-f]|mask[a-z0-9]*|transparent[a-z0-9]*)$", "", mlow)
                    cand_t = "t_" + core[3:]
                    tex = png_by_stem.get(cand_t)
                    if not tex:
                        m_tok = COS_TOKEN_RE.search(mlow) or PRIV_TOKEN_RE.search(mlow)
                        if m_tok:
                            tok = m_tok.group(1).lower().replace("priv_", "priv")
                            for p in cloth_pngs:
                                if tok in p.stem.lower():
                                    tex = p
                                    break

                # Bake separate AlphaTexture mask ONLY when it is a distinct grayscale mask (e.g. T_chr_body_cos021_alpha1)
                if (
                    tex
                    and atex
                    and atex != btex
                    and "white_dmy" not in atex
                    and atex in png_by_stem
                    and composite_cache_dir is not None
                ):
                    try:
                        tex = _composite_base_and_alpha_png(tex, png_by_stem[atex], composite_cache_dir)
                        alpha_mode = "blend"
                    except Exception:
                        pass

                if alpha_mode == "opaque":
                    if "BLEND_Masked" in bmode or "mask" in mlow:
                        alpha_mode = "mask"
                    elif "BLEND_Translucent" in bmode or "transparent" in mlow:
                        alpha_mode = "blend"

            # Final fallbacks if still unresolved
            if is_face and not tex:
                for k, p in png_by_stem.items():
                    if "eye" in mlow and k.endswith("_face_eye"):
                        tex = p
                        break
                    if k.endswith("_face"):
                        tex = p
                        break
            elif "hair" in mlow and not tex:
                for p in diffuse_pngs:
                    if "hair" in p.stem.lower():
                        tex = p
                        break
            elif not is_skin and not is_face and not tex:
                # Strictly pick only from cloth_pngs — NEVER paint clothes with skin_pngs!
                if cloth_pngs:
                    pool = [p for p in cloth_pngs if f"_{variant_letter.lower()}_" in p.stem.lower()] if variant_letter else []
                    pool = pool or cloth_pngs
                    tex = pool[min(cloth_cursor, len(pool) - 1)]
                    cloth_cursor += 1

        results.append(
            {
                "material_name": mat_name,
                "texture_path": tex,
                "is_outline": is_outline,
                "is_skin": is_skin,
                "is_face": is_face,
                "alpha_mode": alpha_mode,
                "skip_render": skip_render,
            }
        )
    return results


def _collect_referenced_costume_tokens(mat_names: list[str], gltf_path: Path) -> list[str]:
    """Identify any retail cosXXX / priv001_chrXXXX slots referenced by a mod mesh's materials."""
    tokens: list[str] = []
    seen: set[str] = set()
    sources = list(mat_names) + [gltf_path.stem, str(gltf_path.parent)]
    for s in sources:
        for m in PRIV_TOKEN_RE.finditer(s):
            raw = m.group(1).lower()
            norm = raw if raw.startswith("priv_") else raw.replace("priv", "priv_", 1)
            if norm not in seen:
                seen.add(norm)
                tokens.append(norm)
        for m in COS_TOKEN_RE.finditer(s):
            c = m.group(1).lower()
            if c != "cos000" and c not in seen:
                seen.add(c)
                tokens.append(c)
    return tokens


def load_gltf_model(
    gltf_path: Path,
    uasset_path: Path | None = None,
    extra_texture_dirs: list[Path] | None = None,
    fallback_skin_png: Path | None = None,
    variant_letter: str = "",
    matmap_info: dict[str, Any] | None = None,
    retail_extractor: "PakPreviewExtractor | None" = None,
) -> LoadedModel:
    """Parse a UModel-exported .gltf + .bin, recover real MI_* slots, and inherit missing retail materials/textures."""
    gltf = json.loads(gltf_path.read_text(encoding="utf-8"))
    base_dir = gltf_path.parent
    buffers: list[bytes] = []
    for b in gltf.get("buffers", []):
        buffers.append((base_dir / b["uri"]).read_bytes())

    # Auto-discover <slot>/matmaps/<stem>.matmap.json if not explicitly passed
    if matmap_info is None:
        for anc in base_dir.parents:
            cand = anc / "matmaps" / f"{gltf_path.stem}.matmap.json"
            if cand.exists():
                try:
                    matmap_info = json.loads(cand.read_text(encoding="utf-8"))
                except Exception:
                    pass
                break

    gltf_materials = [m.get("name", "") for m in gltf.get("materials", [])]
    uasset_mat_names = extract_uasset_material_names(uasset_path)

    raw_prims: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, str]] = []
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim["attributes"]
            pos = _read_accessor(gltf, buffers, attrs["POSITION"]).astype(np.float32)
            if "NORMAL" in attrs:
                nrm = _read_accessor(gltf, buffers, attrs["NORMAL"]).astype(np.float32)
            else:
                nrm = np.zeros_like(pos)
                nrm[:, 1] = 1.0
            if "TEXCOORD_0" in attrs:
                uv = _read_accessor(gltf, buffers, attrs["TEXCOORD_0"]).astype(np.float32)
            else:
                uv = np.zeros((len(pos), 2), dtype=np.float32)
            if "indices" in prim:
                idx = _read_accessor(gltf, buffers, prim["indices"]).astype(np.uint32).ravel()
            else:
                idx = np.arange(len(pos), dtype=np.uint32)

            m_idx = prim.get("material")
            m_name = gltf_materials[m_idx] if (m_idx is not None and 0 <= m_idx < len(gltf_materials)) else ""
            raw_prims.append((pos, nrm, uv, idx, m_name))

    raw_mat_names = [p[4] for p in raw_prims]
    dump_mats = (matmap_info or {}).get("dump_mats", [])
    lod_map = (matmap_info or {}).get("lod_map", [])
    mat_names = _resolve_dummy_material_slots(raw_mat_names, dump_mats, lod_map, uasset_mat_names)

    primary_dirs = [base_dir, base_dir.parent / "Texture", base_dir.parent / "Material"]
    for anc in base_dir.parents:
        if anc.name.lower() in ("character", "out"):
            primary_dirs.append(anc)
            break
    if extra_texture_dirs:
        primary_dirs.extend(extra_texture_dirs)

    # Inherit unmodified materials & textures from retail Paks when loading partial/mesh-only community mods!
    fallback_dirs: list[Path] = []
    if retail_extractor is not None and retail_extractor.can_read_retail_paks:
        for tok in _collect_referenced_costume_tokens(mat_names, gltf_path):
            try:
                rinfo = retail_extractor.extract_retail_costume(tok)
                if rinfo.get("slot"):
                    fallback_dirs.append(Path(rinfo["slot"]))
            except Exception:
                continue

    png_files: list[Path] = []
    seen_p: set[Path] = set()
    for d in primary_dirs + fallback_dirs:
        if d.exists():
            for p in sorted(d.rglob("*.png")):
                rp = p.resolve()
                if rp not in seen_p:
                    seen_p.add(rp)
                    png_files.append(p)

    material_props = _parse_material_props(primary_dirs, fallback_dirs)
    vert_counts = [len(p[0]) for p in raw_prims]
    x_spans = [float(p[0][:, 0].max() - p[0][:, 0].min()) if len(p[0]) else 0.0 for p in raw_prims]
    y_maxs = [float(p[0][:, 1].max()) if len(p[0]) else 0.0 for p in raw_prims]
    comp_dir = (retail_extractor.cache_root / "_composited_tex") if retail_extractor else base_dir

    resolved = resolve_primitive_materials(
        prim_count=len(raw_prims),
        prim_vert_counts=vert_counts,
        material_names=mat_names,
        texture_files=png_files,
        fallback_skin_png=fallback_skin_png,
        prim_x_spans=x_spans,
        prim_y_maxs=y_maxs,
        material_props=material_props,
        variant_letter=variant_letter,
        composite_cache_dir=comp_dir,
    )

    prims: list[MeshPrimitiveData] = []
    all_mins: list[np.ndarray] = []
    all_maxs: list[np.ndarray] = []
    for (pos, nrm, uv, idx, _), info in zip(raw_prims, resolved):
        if info["skip_render"]:
            continue
        prims.append(
            MeshPrimitiveData(
                positions=pos,
                normals=nrm,
                uvs=uv,
                indices=idx,
                material_name=info["material_name"],
                texture_path=info["texture_path"],
                is_outline=info["is_outline"],
                is_skin=info["is_skin"],
                is_face=info["is_face"],
                alpha_mode=info["alpha_mode"],
            )
        )
        all_mins.append(pos.min(axis=0))
        all_maxs.append(pos.max(axis=0))

    bmin = np.min(np.vstack(all_mins), axis=0) if all_mins else np.zeros(3, dtype=np.float32)
    bmax = np.max(np.vstack(all_maxs), axis=0) if all_maxs else np.ones(3, dtype=np.float32)
    head_anchor = _compute_head_anchor(gltf)
    return LoadedModel(
        name=gltf_path.stem,
        gltf_path=gltf_path,
        primitives=prims,
        bbox_min=bmin,
        bbox_max=bmax,
        head_anchor=head_anchor,
    )


class PakPreviewExtractor:
    """Extracts and caches real 3D .gltf meshes & .png textures from retail Paks and ~mods .pak files."""

    def __init__(
        self,
        repak_exe: Path,
        umodel_exe: Path,
        cache_root: Path,
        paks_dir: Path | None = None,
        aes_key: str = "",
        game_root: Path | None = None,
        aesdumpster_exe: Path | None = None,
    ) -> None:
        self.repak_exe = repak_exe
        self.umodel_exe = umodel_exe
        self.cache_root = cache_root
        self.paks_dir = paks_dir
        self.aes_key = aes_key.strip()
        self.game_root = game_root
        self.aesdumpster_exe = aesdumpster_exe
        self.cache_root.mkdir(parents=True, exist_ok=True)

    def _ensure_aes_key(self) -> str:
        """Return valid 0x... AES key for retail paks; NEVER invoke UModel on encrypted paks without a key."""
        if self.aes_key:
            return self.aes_key
        if self.aesdumpster_exe and self.aesdumpster_exe.exists() and self.game_root:
            ship_exe = self.game_root / "StarlitSeason" / "Binaries" / "Win64" / "StarlitSeason-Win64-Shipping.exe"
            if ship_exe.exists():
                res = subprocess.run(
                    [str(self.aesdumpster_exe), str(ship_exe)],
                    input="N\n",
                    text=True,
                    capture_output=True,
                )
                m = re.search(r"0x[0-9A-Fa-f]{64}", res.stdout)
                if m:
                    self.aes_key = m.group(0)
        return self.aes_key

    @property
    def can_read_retail_paks(self) -> bool:
        return bool(self.paks_dir and self.paks_dir.exists() and self.umodel_exe.exists() and self._ensure_aes_key())

    def _dump_sk_material_map(self, unp_dir: Path, sk_uasset: Path) -> dict[str, Any]:
        """Run fast `umodel -notex -dump` (~20ms) to get exact serialized FSkeletalMaterial MI_* slot order."""
        rel = str(sk_uasset.relative_to(unp_dir)).replace("\\", "/")
        res = subprocess.run(
            [str(self.umodel_exe), f"-path={unp_dir}", "-game=ue4.24", "-notex", "-dump", rel],
            capture_output=True,
            text=True,
        )
        in_sk = False
        mats: list[str] = []
        lod_map: list[int] = []
        last_loaded_pkg = ""
        for ln in res.stdout.splitlines():
            if f"Loading SkeletalMesh4 {sk_uasset.stem}" in ln:
                in_sk = True
                continue
            if in_sk and ("Loading MorphTarget" in ln or "Loaded in " in ln):
                in_sk = False
            if in_sk:
                m = DUMP_MAT_RE.search(ln)
                if m:
                    nm = m.group(1) or m.group(2) or m.group(3)
                    if nm and nm != sk_uasset.stem and not nm.startswith("S_chr_"):
                        # Deduplicate immediate "Loading package: .../X.uasset" followed by "WARNING: Import(X) not found"
                        if "WARNING: Import(" in ln and nm == last_loaded_pkg:
                            continue
                        mats.append(nm)
                        last_loaded_pkg = nm if "Loading package:" in ln else ""
            if "LODMaterialMap[" in ln and "{" in ln and not lod_map:
                nums = re.findall(r"-?\d+", ln.split("=", 1)[1])
                lod_map = [int(x) for x in nums]
        return {"dump_mats": mats, "lod_map": lod_map}

    def extract_retail_idol(self, idol_id: str) -> dict[str, Any]:
        """Extract real 3D face + eyes + hair + skin of any of the 35 idols (chr0101..chr0802) from retail Paks."""
        cid = idol_id.strip().lower()
        slot = self.cache_root / "retail_idols" / cid
        done_flag = slot / "_done_v2.flag"

        if not done_flag.exists():
            aes = self._ensure_aes_key()
            if not aes or not self.paks_dir or not self.paks_dir.exists():
                raise RuntimeError("未配置游戏本体 Paks 路径或本地 AES 密钥，无法直接提取原版偶像脸部/发型（已阻止 UModel 弹窗）。")
            slot.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    str(self.umodel_exe),
                    f"-path={self.paks_dir}",
                    f"-aes={aes}",
                    f"-out={slot}",
                    "-game=ue4.24",
                    "-export",
                    "-gltf",
                    "-png",
                    f"*/{cid}/*",
                ],
                capture_output=True,
                check=False,
            )
            done_flag.write_text("ok", encoding="utf-8")

        gltfs = sorted(slot.rglob("*.gltf"))
        pngs = sorted(slot.rglob("*.png"))
        face_gltf = next((g for g in gltfs if g.stem.lower().endswith("_face")), None)
        hair_gltf = next((g for g in gltfs if "hair" in g.stem.lower()), None)
        skin_png = next((p for p in pngs if p.stem.lower() == f"t_chr_{cid}_skin"), None)
        return {
            "idol_id": cid,
            "slot": slot,
            "face_gltf": face_gltf,
            "hair_gltf": hair_gltf,
            "skin_png": skin_png,
            "pngs": pngs,
        }

    def extract_retail_costume(self, costume_id: str) -> dict[str, Any]:
        """Extract any of the 108 official stage/casual costumes from retail Paks (including dual-mesh cos008)."""
        cid = costume_id.strip()
        folder = costume_ue4_folder(cid)
        m_var = VARIANT_SUFFIX_RE.match(cid)
        variant_letter = m_var.group(1).lower() if m_var else ""

        slot = self.cache_root / "retail_costumes" / folder
        done_flag = slot / "_done_v2.flag"

        if not done_flag.exists():
            aes = self._ensure_aes_key()
            if not aes or not self.paks_dir or not self.paks_dir.exists():
                raise RuntimeError("未配置游戏本体 Paks 路径或本地 AES 密钥，无法直接提取原版服装（已阻止 UModel 弹窗）。")
            slot.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    str(self.umodel_exe),
                    f"-path={self.paks_dir}",
                    f"-aes={aes}",
                    f"-out={slot}",
                    "-game=ue4.24",
                    "-export",
                    "-gltf",
                    "-png",
                    f"*/{folder}/*",
                ],
                capture_output=True,
                check=False,
            )
            done_flag.write_text("ok", encoding="utf-8")

        gltfs = [g for g in sorted(slot.rglob("*.gltf")) if "body" in g.stem.lower()]
        matched_gltfs: list[Path] = []
        if variant_letter:
            matched_gltfs = [
                g
                for g in gltfs
                if f"_{variant_letter}_" in g.stem.lower() or g.stem.lower().endswith(f"_{variant_letter}")
            ]
        if not matched_gltfs and gltfs:
            # Group complementary parts of the first variant (e.g. SK_chr_body_cos008_a + SK_chr_body_cos008_a_inner)
            first_stem = gltfs[0].stem.lower()
            matched_gltfs = [g for g in gltfs if g.stem.lower() == first_stem or g.stem.lower().startswith(first_stem + "_")]

        return {
            "costume_id": cid,
            "folder": folder,
            "variant_letter": variant_letter,
            "slot": slot,
            "body_gltf": matched_gltfs[0] if matched_gltfs else None,
            "body_gltfs": matched_gltfs,
            "all_gltfs": gltfs,
        }

    def ensure_shared_skin_and_hair(self, mods_dir: Path) -> dict[str, Path | None]:
        """Fallback: extract shared skin/hair from unencrypted ~mods if retail paks are unavailable."""
        bank = self.cache_root / "_shared_bank"
        marker = bank / "_ready.json"
        if marker.exists():
            data = json.loads(marker.read_text(encoding="utf-8"))
            return {k: (Path(v) if v and Path(v).exists() else None) for k, v in data.items()}

        bank.mkdir(parents=True, exist_ok=True)
        found: dict[str, str] = {"skin_png": "", "hair_gltf": "", "hair_uasset": "", "face_png": "", "eye_png": ""}

        for pak in sorted(mods_dir.rglob("*.pak")):
            low = pak.name.lower()
            if pak.stat().st_size > 40_000_000:
                continue
            if any(k in low for k in ("hairstyle", "salt_textures", "translucent_shirt", "pantystocking", "string_bikini")):
                try:
                    info = self.extract_pak_to_cache(pak)
                    for png in info["pngs"]:
                        sn = png.stem.lower()
                        if not found["skin_png"] and sn.endswith("_skin") and "chr01" in sn:
                            found["skin_png"] = str(png)
                        if not found["face_png"] and sn.endswith("_face"):
                            found["face_png"] = str(png)
                        if not found["eye_png"] and "face_eye" in sn:
                            found["eye_png"] = str(png)
                    for g in info["gltfs"]:
                        if not found["hair_gltf"] and "hair" in g.stem.lower():
                            found["hair_gltf"] = str(g)
                            u = info["uasset_map"].get(g.stem)
                            if u:
                                found["hair_uasset"] = str(u)
                except Exception:
                    continue

        marker.write_text(json.dumps(found, indent=2), encoding="utf-8")
        return {k: (Path(v) if v else None) for k, v in found.items()}

    def extract_pak_to_cache(self, pak_path: Path, only_stems: list[str] | None = None) -> dict[str, Any]:
        """Unpack a community mod .pak and resiliently export SkeletalMeshes, Textures, and MI_* slot maps."""
        stat = pak_path.stat()
        suffix = "_" + "_".join(sorted(only_stems)[:2]) if only_stems else ""
        key = hashlib.sha1(f"{pak_path.name}:{stat.st_size}:{int(stat.st_mtime)}_v3{suffix}".encode()).hexdigest()[:12]
        slot = self.cache_root / f"{pak_path.stem}_{key}"
        unp = slot / "unp"
        out = slot / "out"
        matmaps_dir = slot / "matmaps"

        if not (slot / "_done.flag").exists():
            if slot.exists():
                shutil.rmtree(slot, ignore_errors=True)
            unp.mkdir(parents=True, exist_ok=True)
            out.mkdir(parents=True, exist_ok=True)
            matmaps_dir.mkdir(parents=True, exist_ok=True)

            subprocess.run([str(self.repak_exe), "unpack", str(pak_path), "-o", str(unp)], check=True, capture_output=True)

            if only_stems:
                # Selective fast export for large multi-costume packs (>50 MB)
                target_set = {s.lower() for s in only_stems}
                target_folders: set[Path] = set()
                for sk in unp.rglob("SK_*.uasset"):
                    if sk.stem.lower() in target_set:
                        target_folders.add(sk.parent.parent)
                        rel = str(sk.relative_to(unp)).replace("\\", "/")
                        subprocess.run(
                            [str(self.umodel_exe), f"-path={unp}", f"-out={out}", "-game=ue4.24", "-notex", "-export", "-gltf", rel],
                            capture_output=True,
                        )
                for tf in target_folders:
                    for tex in tf.rglob("*.uasset"):
                        if "Material" in str(tex) or tex.stem.startswith("MI_") or tex.stem.startswith("SK_"):
                            continue
                        rel = str(tex.relative_to(unp)).replace("\\", "/")
                        subprocess.run(
                            [str(self.umodel_exe), f"-path={unp}", f"-out={out}", "-game=ue4.24", "-export", "-png", rel],
                            capture_output=True,
                        )
            else:
                res = subprocess.run(
                    [str(self.umodel_exe), f"-path={unp}", f"-out={out}", "-game=ue4.24", "-export", "-gltf", "-png", "*"],
                    capture_output=True,
                )
                # Resilient fallback if a hex-edited MaterialInstance crashed UModel mid-batch (e.g. cos008.pak C00000FD)
                exported_stems = {g.stem.lower() for g in out.rglob("*.gltf")}
                sk_uassets = [u for u in sorted(unp.rglob("SK_*.uasset")) if "/mesh/" in str(u).replace("\\", "/").lower()]
                if res.returncode != 0 or any(u.stem.lower() not in exported_stems for u in sk_uassets):
                    for sk in sk_uassets:
                        if sk.stem.lower() not in exported_stems:
                            rel = str(sk.relative_to(unp)).replace("\\", "/")
                            subprocess.run(
                                [str(self.umodel_exe), f"-path={unp}", f"-out={out}", "-game=ue4.24", "-notex", "-export", "-gltf", rel],
                                capture_output=True,
                            )
                    for tex in sorted(unp.rglob("*.uasset")):
                        if "/texture/" in str(tex).replace("\\", "/").lower() and not tex.stem.startswith("MI_"):
                            if not (out / tex.relative_to(unp)).with_suffix(".png").exists():
                                rel = str(tex.relative_to(unp)).replace("\\", "/")
                                subprocess.run(
                                    [str(self.umodel_exe), f"-path={unp}", f"-out={out}", "-game=ue4.24", "-export", "-png", rel],
                                    capture_output=True,
                                )

            # Dump exact FSkeletalMaterial slot mappings for every exported SK_*.gltf
            for g in sorted(out.rglob("*.gltf")):
                matches = list(unp.rglob(f"{g.stem}.uasset"))
                if matches:
                    mm = self._dump_sk_material_map(unp, matches[0])
                    (matmaps_dir / f"{g.stem}.matmap.json").write_text(
                        json.dumps(mm, ensure_ascii=False), encoding="utf-8"
                    )

            (slot / "_done.flag").write_text("ok", encoding="utf-8")

        uasset_map = {u.stem: u for u in unp.rglob("*.uasset")}
        gltfs = sorted(out.rglob("*.gltf"))
        pngs = sorted(out.rglob("*.png"))
        return {"slot": slot, "gltfs": gltfs, "pngs": pngs, "uasset_map": uasset_map}
