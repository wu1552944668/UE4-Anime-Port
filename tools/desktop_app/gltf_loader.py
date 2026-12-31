"""glTF 2.0 binary mesh loader + on-demand Starlit Season .pak -> glTF/PNG extractor via repak & UModel."""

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

AUX_TEX_SUFFIXES = ("_nml", "_lut", "_ref", "_sdw", "_mask", "_emi", "_ao")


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


@dataclass
class LoadedModel:
    name: str
    gltf_path: Path
    primitives: list[MeshPrimitiveData] = field(default_factory=list)
    bbox_min: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=np.float32))
    bbox_max: np.ndarray = field(default_factory=lambda: np.ones(3, dtype=np.float32))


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


def extract_uasset_material_names(uasset_path: Path | None) -> list[str]:
    """Read MI_* material slot names from the original .uasset name table."""
    if not uasset_path or not uasset_path.exists():
        return []
    data = uasset_path.read_bytes()
    # Keep discovery order while deduplicating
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
    return not any(stem.endswith(suf) for suf in AUX_TEX_SUFFIXES)


def resolve_primitive_textures(
    prim_count: int,
    prim_vert_counts: list[int],
    material_names: list[str],
    texture_files: list[Path],
    fallback_skin_png: Path | None = None,
    prim_x_spans: list[float] | None = None,
    prim_y_maxs: list[float] | None = None,
) -> list[tuple[str, Path | None, bool, bool]]:
    """Map each glTF primitive to (mat_name, texture_path, is_outline, is_skin)."""
    diffuse_pngs = sorted([p for p in texture_files if _is_base_diffuse_png(p)], key=lambda x: x.name.lower())
    skin_pngs = [p for p in diffuse_pngs if "skin" in p.stem.lower()]
    cloth_pngs = [p for p in diffuse_pngs if p not in skin_pngs and "face" not in p.stem.lower()]
    best_skin = skin_pngs[0] if skin_pngs else fallback_skin_png

    outline_count = sum(1 for m in material_names if "outline" in m.lower())
    if outline_count == 0 and prim_count >= 2:
        if prim_count == 2 and prim_vert_counts[0] == prim_vert_counts[1]:
            outline_count = 1
        elif prim_count >= 5:
            outline_count = 2

    non_outline_end = max(1, prim_count - outline_count)
    results: list[tuple[str, Path | None, bool, bool]] = []
    cloth_cursor = 0

    for idx in range(prim_count):
        mat_name = material_names[idx] if idx < len(material_names) else f"slot_{idx}"
        is_outline = idx >= non_outline_end

        x_span = prim_x_spans[idx] if (prim_x_spans and idx < len(prim_x_spans)) else 0.0
        y_max = prim_y_maxs[idx] if (prim_y_maxs and idx < len(prim_y_maxs)) else 0.0
        v_cnt = prim_vert_counts[idx] if idx < len(prim_vert_counts) else 0

        is_skin = False
        if not is_outline:
            # Every Starlit Season body skin submesh reaches the neck seam (Y ~= 1.368) or is fingernails (<500 verts at hands)
            if prim_count >= 3 and (y_max > 1.345 or x_span > 1.15 or (v_cnt < 500 and x_span > 0.95)):
                is_skin = True
            elif "skin" in mat_name.lower() and outline_count == 0:
                is_skin = True

        tex: Path | None = None
        if not is_outline:
            if is_skin:
                # Use costume's own skin texture if bundled, otherwise clean procedural anime skin shader
                tex = skin_pngs[0] if skin_pngs else None
            elif cloth_pngs:
                distinct = [p for p in cloth_pngs if not re.search(r"_0[2-9]$|_1\d$", p.stem)]
                pool = distinct if distinct else cloth_pngs
                tex = pool[min(cloth_cursor, len(pool) - 1)]
                cloth_cursor += 1
            elif diffuse_pngs:
                tex = diffuse_pngs[0]

        results.append((mat_name, tex, is_outline, is_skin))
    return results


def load_gltf_model(
    gltf_path: Path,
    uasset_path: Path | None = None,
    extra_texture_dirs: list[Path] | None = None,
    fallback_skin_png: Path | None = None,
) -> LoadedModel:
    """Parse a UModel-exported .gltf + .bin and bind matching PNG textures."""
    gltf = json.loads(gltf_path.read_text(encoding="utf-8"))
    base_dir = gltf_path.parent
    buffers: list[bytes] = []
    for b in gltf.get("buffers", []):
        buffers.append((base_dir / b["uri"]).read_bytes())

    tex_dirs = [base_dir, base_dir.parent / "Texture"]
    if extra_texture_dirs:
        tex_dirs.extend(extra_texture_dirs)
    png_files: list[Path] = []
    seen_p: set[Path] = set()
    for d in tex_dirs:
        if d.exists():
            for p in d.rglob("*.png"):
                rp = p.resolve()
                if rp not in seen_p:
                    seen_p.add(rp)
                    png_files.append(p)

    mat_names = extract_uasset_material_names(uasset_path)

    raw_prims: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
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
            raw_prims.append((pos, nrm, uv, idx))

    vert_counts = [len(p[0]) for p in raw_prims]
    x_spans = [float(p[0][:, 0].max() - p[0][:, 0].min()) if len(p[0]) else 0.0 for p in raw_prims]
    y_maxs = [float(p[0][:, 1].max()) if len(p[0]) else 0.0 for p in raw_prims]
    resolved = resolve_primitive_textures(
        len(raw_prims),
        vert_counts,
        mat_names,
        png_files,
        fallback_skin_png,
        prim_x_spans=x_spans,
        prim_y_maxs=y_maxs,
    )

    prims: list[MeshPrimitiveData] = []
    all_mins: list[np.ndarray] = []
    all_maxs: list[np.ndarray] = []
    for (pos, nrm, uv, idx), (mname, tex, is_out, is_sk) in zip(raw_prims, resolved):
        prims.append(
            MeshPrimitiveData(
                positions=pos,
                normals=nrm,
                uvs=uv,
                indices=idx,
                material_name=mname,
                texture_path=tex,
                is_outline=is_out,
                is_skin=is_sk,
            )
        )
        all_mins.append(pos.min(axis=0))
        all_maxs.append(pos.max(axis=0))

    bmin = np.min(np.vstack(all_mins), axis=0) if all_mins else np.zeros(3, dtype=np.float32)
    bmax = np.max(np.vstack(all_maxs), axis=0) if all_maxs else np.ones(3, dtype=np.float32)
    return LoadedModel(name=gltf_path.stem, gltf_path=gltf_path, primitives=prims, bbox_min=bmin, bbox_max=bmax)


class PakPreviewExtractor:
    """Extracts and caches real 3D .gltf meshes & .png textures from Starlit Season .pak mods."""

    def __init__(self, repak_exe: Path, umodel_exe: Path, cache_root: Path) -> None:
        self.repak_exe = repak_exe
        self.umodel_exe = umodel_exe
        self.cache_root = cache_root
        self.cache_root.mkdir(parents=True, exist_ok=True)

    def ensure_shared_skin_and_hair(self, mods_dir: Path) -> dict[str, Path | None]:
        """Extract shared idol skin texture, face texture, and default hair mesh from installed mods."""
        bank = self.cache_root / "_shared_bank"
        marker = bank / "_ready.json"
        if marker.exists():
            data = json.loads(marker.read_text(encoding="utf-8"))
            return {k: (Path(v) if v and Path(v).exists() else None) for k, v in data.items()}

        bank.mkdir(parents=True, exist_ok=True)
        found: dict[str, str] = {"skin_png": "", "hair_gltf": "", "hair_uasset": "", "face_png": "", "eye_png": ""}

        # Search installed paks for skin texture and hair mesh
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
        """Unpack a .pak (<= 60 MB) and export all SkeletalMeshes & Textures to glTF + PNG."""
        stat = pak_path.stat()
        key = hashlib.sha1(f"{pak_path.name}:{stat.st_size}:{int(stat.st_mtime)}".encode()).hexdigest()[:12]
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
