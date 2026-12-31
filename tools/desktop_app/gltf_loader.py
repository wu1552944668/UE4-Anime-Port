"""glTF 2.0 binary mesh loader + on-demand Starlit Season retail & mod .pak -> glTF/PNG extractor."""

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
BLEND_MODE_RE = re.compile(r"BlendMode\s*=\s*([A-Za-z0-9_]+)")
VARIANT_SUFFIX_RE = re.compile(r"^cos\d+([a-z])$", re.IGNORECASE)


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
    if stem.startswith("dummy_") or stem in ("black", "defaultnoise", "celshadershadowtable", "celshaderspeculortable", "defaulttoonskintable"):
        return False
    return not any(stem.endswith(suf) for suf in AUX_TEX_SUFFIXES)


def _parse_material_props(search_dirs: list[Path]) -> dict[str, dict[str, str]]:
    """Parse UModel-exported Material/*.props.txt & *.mat files into {mat_name_lower: {base_tex, blend_mode}}."""
    props_map: dict[str, dict[str, str]] = {}
    for d in search_dirs:
        if not d.exists():
            continue
        for p in d.rglob("*.props.txt"):
            mat_key = p.name[: -len(".props.txt")].lower()
            if mat_key in props_map:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            m_tex = BASE_TEX_RE.search(txt)
            m_blend = BLEND_MODE_RE.search(txt)
            props_map[mat_key] = {
                "base_tex": m_tex.group(1) if m_tex else "",
                "blend_mode": m_blend.group(1) if m_blend else "BLEND_Opaque",
            }
        for p in d.rglob("*.mat"):
            mat_key = p.stem.lower()
            entry = props_map.setdefault(mat_key, {"base_tex": "", "blend_mode": "BLEND_Opaque"})
            if entry["base_tex"]:
                continue
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "=" not in line:
                    continue
                k, v = [x.strip() for x in line.split("=", 1)]
                vl = v.lower()
                if (k == "Diffuse" or k.startswith("Other[")) and not vl.startswith("dummy_") and vl != "black":
                    if not any(vl.endswith(suf) for suf in AUX_TEX_SUFFIXES) and "table" not in vl:
                        entry["base_tex"] = v
                        break
    return props_map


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
) -> list[dict[str, Any]]:
    """Accurately bind each glTF primitive to its diffuse PNG, alpha blend mode, skin/face/outline flags."""
    props = material_props or {}
    png_by_stem = {p.stem.lower(): p for p in texture_files}
    diffuse_pngs = sorted([p for p in texture_files if _is_base_diffuse_png(p)], key=lambda x: x.name.lower())
    skin_pngs = [p for p in diffuse_pngs if "skin" in p.stem.lower()]
    cloth_pngs = [p for p in diffuse_pngs if p not in skin_pngs and "face" not in p.stem.lower() and "hair" not in p.stem.lower()]

    has_explicit_outline = any("outline" in m.lower() for m in material_names if m)
    heuristic_outline_count = 0
    if not has_explicit_outline and prim_count >= 2:
        if prim_count == 2 and prim_vert_counts[0] == prim_vert_counts[1]:
            heuristic_outline_count = 1
        elif prim_count >= 5 and all(not m or m.startswith("slot_") for m in material_names):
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
            if "body_skin" in mlow or mlow.endswith("_skin") or "_nail" in mlow:
                is_skin = True
            elif not is_face and "hair" not in mlow and prim_count >= 3 and not mlow.startswith("mi_chr_"):
                if y_max > 1.345 or x_span > 1.15 or (v_cnt < 500 and x_span > 0.95):
                    is_skin = True

        tex: Path | None = None
        if not is_outline:
            pinfo = props.get(mlow, {})
            btex = pinfo.get("base_tex", "").lower()
            bmode = pinfo.get("blend_mode", "BLEND_Opaque")

            # Special handling for Starlit Season anime face & eyes
            if "eyelens_mask" in mlow:
                # Duplicate DOF mask pass over eyelens; skip to keep eye highlights crisp
                skip_render = True
            elif "eyelens" in mlow:
                # Prefer static single-frame T_chr_*_face_eyelens.png over flipbook _collect.png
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
            else:
                if btex:
                    # Allow variant color override (e.g. cos001C -> replace _a_01 with _c_01 if available)
                    if variant_letter and f"_a_" in btex:
                        v_key = btex.replace("_a_", f"_{variant_letter.lower()}_")
                        tex = png_by_stem.get(v_key)
                    if not tex:
                        tex = png_by_stem.get(btex)

                if "BLEND_Masked" in bmode or "mask" in mlow:
                    alpha_mode = "mask"
                elif "BLEND_Translucent" in bmode:
                    alpha_mode = "blend"

            # Fallbacks for community mod paks without .props.txt / Material/
            if is_skin and not tex:
                tex = fallback_skin_png or (skin_pngs[0] if skin_pngs else None)
            elif is_face and not tex:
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
            elif not is_skin and not tex:
                if cloth_pngs:
                    if variant_letter:
                        vcands = [p for p in cloth_pngs if f"_{variant_letter.lower()}_" in p.stem.lower()]
                    else:
                        vcands = []
                    pool = vcands if vcands else cloth_pngs
                    tex = pool[min(cloth_cursor, len(pool) - 1)]
                    cloth_cursor += 1
                elif diffuse_pngs:
                    tex = diffuse_pngs[0]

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


def load_gltf_model(
    gltf_path: Path,
    uasset_path: Path | None = None,
    extra_texture_dirs: list[Path] | None = None,
    fallback_skin_png: Path | None = None,
    variant_letter: str = "",
) -> LoadedModel:
    """Parse a UModel-exported .gltf + .bin and bind exact PNG textures & blend modes."""
    gltf = json.loads(gltf_path.read_text(encoding="utf-8"))
    base_dir = gltf_path.parent
    buffers: list[bytes] = []
    for b in gltf.get("buffers", []):
        buffers.append((base_dir / b["uri"]).read_bytes())

    search_dirs = [base_dir, base_dir.parent / "Texture", base_dir.parent / "Material"]
    # Also include Common/Texture if inside UModel Game/Model/Character/... tree
    for anc in base_dir.parents:
        if anc.name.lower() == "character":
            search_dirs.append(anc / "Common" / "Texture")
            break
    if extra_texture_dirs:
        search_dirs.extend(extra_texture_dirs)

    png_files: list[Path] = []
    seen_p: set[Path] = set()
    for d in search_dirs:
        if d.exists():
            for p in d.rglob("*.png"):
                rp = p.resolve()
                if rp not in seen_p:
                    seen_p.add(rp)
                    png_files.append(p)

    material_props = _parse_material_props(search_dirs)
    gltf_materials = [m.get("name", "") for m in gltf.get("materials", [])]
    uasset_mat_names = extract_uasset_material_names(uasset_path)

    raw_prims: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, str]] = []
    prim_counter = 0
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
            m_name = ""
            if m_idx is not None and 0 <= m_idx < len(gltf_materials):
                m_name = gltf_materials[m_idx]
            if not m_name and prim_counter < len(uasset_mat_names):
                m_name = uasset_mat_names[prim_counter]
            raw_prims.append((pos, nrm, uv, idx, m_name))
            prim_counter += 1

    vert_counts = [len(p[0]) for p in raw_prims]
    mat_names = [p[4] for p in raw_prims]
    x_spans = [float(p[0][:, 0].max() - p[0][:, 0].min()) if len(p[0]) else 0.0 for p in raw_prims]
    y_maxs = [float(p[0][:, 1].max()) if len(p[0]) else 0.0 for p in raw_prims]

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
        """Extract any of the 108 official stage/casual costumes from retail Paks."""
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
        chosen_gltf: Path | None = None
        if variant_letter:
            chosen_gltf = next((g for g in gltfs if f"_{variant_letter}_" in g.stem.lower() or g.stem.lower().endswith(f"_{variant_letter}")), None)
        if not chosen_gltf and gltfs:
            chosen_gltf = gltfs[0]

        return {
            "costume_id": cid,
            "folder": folder,
            "variant_letter": variant_letter,
            "slot": slot,
            "body_gltf": chosen_gltf,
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

    def extract_pak_to_cache(self, pak_path: Path) -> dict[str, Any]:
        """Unpack an unencrypted mod .pak (<= 60 MB) and export SkeletalMeshes & Textures to glTF + PNG."""
        stat = pak_path.stat()
        key = hashlib.sha1(f"{pak_path.name}:{stat.st_size}:{int(stat.st_mtime)}_v2".encode()).hexdigest()[:12]
        slot = self.cache_root / f"{pak_path.stem}_{key}"
        unp = slot / "unp"
        out = slot / "out"

        if not (slot / "_done.flag").exists():
            if slot.exists():
                shutil.rmtree(slot, ignore_errors=True)
            unp.mkdir(parents=True, exist_ok=True)
            out.mkdir(parents=True, exist_ok=True)
            subprocess.run([str(self.repak_exe), "unpack", str(pak_path), "-o", str(unp)], check=True, capture_output=True)
            subprocess.run(
                [
                    str(self.umodel_exe),
                    f"-path={unp}",
                    f"-out={out}",
                    "-game=ue4.24",
                    "-export",
                    "-gltf",
                    "-png",
                    "*.uasset",
                ],
                capture_output=True,
            )
            (slot / "_done.flag").write_text("ok", encoding="utf-8")

        uasset_map = {u.stem: u for u in unp.rglob("*.uasset")}
        gltfs = sorted(out.rglob("*.gltf"))
        pngs = sorted(out.rglob("*.png"))
        return {"slot": slot, "gltfs": gltfs, "pngs": pngs, "uasset_map": uasset_map}
