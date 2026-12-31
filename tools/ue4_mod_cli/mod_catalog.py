"""Recursive Starlit Season ~mods catalog, Chinese explainer, conflict detector, and organizer."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .pak_inspector import ASSET_STRING_RE

# Fallback binary scan limits (used only when repak is unavailable or on synthetic test fixtures)
FULL_SCAN_LIMIT_BYTES = 25 * 1024 * 1024
TAIL_SCAN_BYTES = 8 * 1024 * 1024
MEGA_PACK_BYTES = 100 * 1024 * 1024

CATEGORY_META: dict[str, dict[str, str]] = {
    "01_Camera": {"label": "摄像头与鉴赏", "desc": "Live 演出镜头、直拍预设、PhotoMode 自由视角"},
    "02_Body_Skin": {"label": "体型与肤质", "desc": "角色身高/胸围/体型表、肤质光影、丝袜/肌肤贴图"},
    "03_Physics": {"label": "胸/裙/发物理", "desc": "胸部晃动参数、裙摆防穿模/轻量化、头发物理"},
    "04_Costumes": {"label": "服装与补充包", "desc": "单套服装模型/贴图、半透材质与多套服装补充包"},
    "05_Hair_Face": {"label": "发型与脸部", "desc": "角色发型模型、脸部/瞳孔/表情贴图、立绘"},
    "06_System_UI": {"label": "系统与舞台解锁", "desc": "跳过片头 Logo、解锁舞台/组曲、扩展选项参数"},
}

IDOL_NAMES: dict[str, str] = {
    "chr0101": "天海春香",
    "chr0102": "星井美希",
    "chr0103": "如月千早",
    "chr0104": "高槻弥生",
    "chr0105": "萩原雪步",
    "chr0106": "菊地真",
    "chr0107": "双海真美",
    "chr0108": "四条贵音",
    "chr0109": "我那霸响",
    "chr0110": "水濑伊织",
    "chr0111": "双海亚美",
    "chr0112": "三浦梓",
    "chr0113": "秋月律子",
    "chr0201": "春日未来",
    "chr0202": "最上静香",
    "chr0203": "伊吹翼",
    "chr0301": "岛村卯月",
    "chr0302": "涩谷凛",
    "chr0303": "本田未央",
    "chr0401": "樱守歌织",
    "chr0402": "白石紬",
    "chr0403": "小宫果穗",
    "chr0404": "大崎甘奈",
    "chr0405": "田中摩美美",
}

COS_RE = re.compile(r"(cos\d+[a-z]?)", re.IGNORECASE)
CHR_RE = re.compile(r"(chr\d{4})", re.IGNORECASE)


@dataclass
class ModEntry:
    id: str
    name: str
    rel_path: str
    abs_path: str
    enabled: bool
    size_bytes: int
    has_sig: bool
    category: str
    category_label: str
    summary_zh: str
    asset_keys: list[str]
    asset_count: int
    sk_body_meshes: list[str] = field(default_factory=list)
    sk_hair_meshes: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConflictGroup:
    asset_key: str
    asset_desc_zh: str
    mod_ids: list[str]
    mod_names: list[str]
    winner: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_repak_exe() -> Path | None:
    repo_root = Path(__file__).resolve().parents[2]
    cand = repo_root / "local_assets" / "tools" / "repak" / "repak.exe"
    if cand.exists():
        return cand
    cfg_p = repo_root / "ue4port.config.json"
    if cfg_p.exists():
        try:
            cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
            rp = Path(cfg.get("tools", {}).get("repak_exe", ""))
            if rp.exists():
                return rp
        except Exception:
            pass
    return None


def _pak_index_cache_path() -> Path | None:
    repo_root = Path(__file__).resolve().parents[2]
    local_dir = repo_root / "local_assets" / "preview_cache"
    if local_dir.parent.exists():
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir / "_pak_index_cache_v2.json"
    return None


def scan_pak_file_fast(pak_path: Path) -> list[str]:
    """Fallback binary string scanner for synthetic unit-test fixtures when repak is unavailable."""
    size = pak_path.stat().st_size
    if size <= FULL_SCAN_LIMIT_BYTES:
        data = pak_path.read_bytes()
    else:
        with pak_path.open("rb") as f:
            f.seek(max(0, size - TAIL_SCAN_BYTES))
            data = f.read()
    raw_matches = ASSET_STRING_RE.findall(data)
    decoded = {m.decode("ascii", errors="ignore") for m in raw_matches}
    return sorted(p for p in decoded if len(p) > 7 and not p.startswith("."))


def list_true_pak_entries(
    pak_path: Path,
    repak_exe: Path | None = None,
    cache_dict: dict[str, list[str]] | None = None,
) -> tuple[list[str], bool]:
    """Return (entries, is_authoritative_pak_toc). Uses repak TOC so imported string refs in GPA/ABP never pollute keys."""
    stat = pak_path.stat()
    cache_key = f"{pak_path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"
    if cache_dict is not None and cache_key in cache_dict:
        return cache_dict[cache_key], True

    exe = repak_exe or _default_repak_exe()
    if exe and exe.exists():
        res = subprocess.run([str(exe), "list", str(pak_path)], capture_output=True, text=True)
        if res.returncode == 0:
            entries = [ln.strip().replace("\\", "/") for ln in res.stdout.splitlines() if ln.strip()]
            uassets = [e for e in entries if e.lower().endswith(".uasset") or e.lower().endswith(".umap")]
            final = uassets if uassets else entries
            if cache_dict is not None:
                cache_dict[cache_key] = final
            return final, True

    return scan_pak_file_fast(pak_path), False


def extract_previewable_sk_meshes(entries: list[str], authoritative: bool) -> tuple[list[str], list[str]]:
    """Return (sk_body_meshes, sk_hair_meshes) strictly from actual packaged /Mesh/SK_*.uasset entries."""
    body_meshes: list[str] = []
    hair_meshes: list[str] = []
    for e in entries:
        norm = e.replace("\\", "/")
        low = norm.lower()
        if authoritative and not low.endswith(".uasset"):
            continue
        stem = Path(norm).stem
        slow = stem.lower()
        if not slow.startswith("sk_chr_"):
            continue
        # Must be inside a /Mesh/ directory when authoritative TOC is available
        if authoritative and "/mesh/" not in low:
            continue
        if slow.startswith("sk_chr_body_") or slow.startswith("sk_chr_acce_"):
            body_meshes.append(stem)
        elif "hair" in slow or slow.endswith("_face"):
            hair_meshes.append(stem)
    return sorted(set(body_meshes)), sorted(set(hair_meshes))


def canonical_asset_key(raw_path: str) -> str:
    """Normalize UE4 asset path to a canonical stem for conflict matching across relative/full paks."""
    norm = raw_path.replace("\\", "/").strip("/")
    return Path(norm).stem


def describe_asset_key_zh(key: str) -> str:
    low = key.lower()
    if low == "s4uphotomodeconfig":
        return "鉴赏/拍照模式镜头限制 (S4UPhotoModeConfig)"
    if low == "s4ucameraconfig":
        return "Live 演出镜头配置 (S4UCameraConfig)"
    if low == "md_bodytype":
        return "角色体型/身材比例表 (MD_BodyType)"
    if low == "characterpartsheighttable":
        return "角色身高/部位高度表 (CharacterPartsHeightTable)"
    if low == "charactermodeldatatable":
        return "角色模型与肤色映射表 (CharacterModelDataTable)"
    if low == "md_physicscharabustparam":
        return "胸部物理晃动参数 (MD_PhysicsCharaBustParam)"
    if low == "md_stagelocation":
        return "舞台/组曲解锁表 (MD_StageLocation)"
    if low == "md_optionset":
        return "游戏选项参数扩展 (MD_OptionSet)"
    if low.startswith("wbp_headsup") or low.startswith("wbp_logo"):
        return "开屏 Logo / 提示界面 (WBP_Logo/HeadsUp)"
    if low.startswith("gpa_chr_body_"):
        return f"服装裙摆/身体物理资产 ({key})"
    if low.startswith("gpa_chr_") and "hair" in low:
        return f"角色头发物理资产 ({key})"
    if low.startswith("sk_chr_body_"):
        return f"服装骨骼网格 ({key})"
    if low.startswith("sk_chr_") and "hair" in low:
        return f"角色发型网格 ({key})"
    if low.startswith("mi_chr_body_skin") or low.startswith("mi_chr_body_skmo"):
        return f"角色通用肤质材质 ({key})"
    if low.startswith("t_chr_") and "_skin" in low:
        return f"角色肌肤/丝袜贴图 ({key})"
    if low.startswith("t_chr_") and "_hair" in low:
        return f"角色头发贴图 ({key})"
    if low.startswith("t_chr_") and "_face" in low:
        return f"角色脸部/眼睛贴图 ({key})"
    if low.startswith("wdt_mapchara_"):
        return f"2D 立绘/地图角色贴图 ({key})"
    return key


def classify_and_explain(
    pak_name: str,
    size_bytes: int,
    asset_keys: list[str],
    sk_body_meshes: list[str] | None = None,
    sk_hair_meshes: list[str] | None = None,
) -> tuple[str, str]:
    """Return (category_code, human_readable_chinese_summary)."""
    low_keys = [k.lower() for k in asset_keys]
    key_set = set(low_keys)
    has_sk_body = bool(sk_body_meshes) if sk_body_meshes is not None else any(k.startswith("sk_chr_body_") for k in low_keys)
    has_sk_hair = bool(sk_hair_meshes) if sk_hair_meshes is not None else any(k.startswith("sk_chr_") and "hair" in k for k in low_keys)

    if size_bytes >= MEGA_PACK_BYTES and not has_sk_body:
        low_name = pak_name.lower()
        if "skin" in low_name or all("_skin" in k for k in low_keys if k.startswith("t_chr_")):
            return "02_Body_Skin", f"肌肤/丝袜大型贴图包（{size_bytes / 1e6:.0f} MB，{len(asset_keys)} 项贴图）"
        if "face" in low_name or "cheak" in low_name or "cheek" in low_name or "hair" in low_name:
            return "05_Hair_Face", f"脸部/发型大型资源包（{size_bytes / 1e6:.0f} MB，{len(asset_keys)} 项贴图）"
    if size_bytes >= MEGA_PACK_BYTES:
        return "04_Costumes", f"服装补充大包（{size_bytes / 1e6:.0f} MB，含 {len(sk_body_meshes or [])} 套 3D 服装网格）"

    # 1. Camera
    if "s4uphotomodeconfig" in key_set or "s4ucameraconfig" in key_set or "freecamera" in pak_name.lower():
        parts = []
        if "s4ucameraconfig" in key_set:
            parts.append("Live 演出镜头")
        if "s4uphotomodeconfig" in key_set or "freecamera" in pak_name.lower():
            parts.append("鉴赏模式自由镜头")
        if "characterpartsheighttable" in key_set:
            parts.append("身高视角兼容")
        return "01_Camera", "修改 " + " + ".join(parts)

    # 2. System / UI unlocks
    if "md_stagelocation" in key_set:
        return "06_System_UI", "解锁舞台 / 组曲舞台限制 (MD_StageLocation)"
    if "md_optionset" in key_set:
        return "06_System_UI", "扩展游戏设置选项参数 (MD_OptionSet)"
    if any(k.startswith("wbp_headsup") or k.startswith("wbp_logo") for k in low_keys):
        return "06_System_UI", "跳过启动片头 Logo 与提示界面"

    # 3. Body / Skin / DataTable (when no 3D costume mesh is packaged)
    if "md_bodytype" in key_set and not has_sk_body:
        extra = " + 素体物理" if any(k.startswith("gpa_chr_body_base") for k in low_keys) else ""
        return "02_Body_Skin", f"修改角色体型/身材比例表 (MD_BodyType){extra}"
    if "charactermodeldatatable" in key_set and not has_sk_body:
        return "02_Body_Skin", "修改角色模型/肤色映射表 (CharacterModelDataTable)"
    if any(k.startswith("mi_chr_body_skin") or k.startswith("mi_chr_body_skmo") or k.endswith("_skin") for k in low_keys) and not has_sk_body:
        skin_tex_cnt = sum(1 for k in low_keys if k.startswith("t_chr_") and "_skin" in k)
        if skin_tex_cnt >= 10:
            return "02_Body_Skin", f"替换 {skin_tex_cnt} 位角色肌肤 / 丝袜贴图"
        return "02_Body_Skin", f"修改角色通用肤质/光泽材质（{len(asset_keys)} 项资产）"

    # 4. Physics (pure physics mods without costume SK meshes!)
    gpa_body_cnt = sum(1 for k in low_keys if k.startswith("gpa_chr_body_") or k.startswith("gpa_chr_acce_"))
    gpa_hair_cnt = sum(1 for k in low_keys if k.startswith("gpa_chr_") and "hair" in k)
    if "md_physicscharabustparam" in key_set and not has_sk_body:
        if gpa_body_cnt:
            return "03_Physics", f"修改胸部晃动参数 + {gpa_body_cnt} 套服装裙摆物理"
        return "03_Physics", "修改胸部物理晃动参数 (MD_PhysicsCharaBustParam)"
    if gpa_body_cnt > 0 and not has_sk_body:
        return "03_Physics", f"修改 {gpa_body_cnt} 套服装裙摆/配饰物理 (GPA，不含 3D 网格)"
    if gpa_hair_cnt > 0 and not has_sk_hair and not has_sk_body:
        return "03_Physics", f"修改 {gpa_hair_cnt} 位角色头发物理 (GPA)"

    # 5. Real 3D Costume Mesh Mods
    if has_sk_body:
        cos_ids = sorted({m.group(1).lower() for k in (sk_body_meshes or asset_keys) for m in [COS_RE.search(k)] if m})
        cos_hint = f" ({', '.join(cos_ids[:4])}{'...' if len(cos_ids) > 4 else ''})" if cos_ids else ""
        extra = " + 配套物理" if gpa_body_cnt > 0 else ""
        return "04_Costumes", f"替换 3D 服装模型与贴图{cos_hint}{extra}"

    # 6. Hair / Face / 2D portraits
    if any(k.startswith("wdt_mapchara_") for k in low_keys):
        return "05_Hair_Face", f"替换 2D 立绘 / 地图角色图像（{len(asset_keys)} 项）"
    if has_sk_hair or any("_face" in k for k in low_keys):
        chrs = sorted({m.group(1).lower() for k in asset_keys for m in [CHR_RE.search(k)] if m})
        names = [IDOL_NAMES.get(c, c) for c in chrs[:3]]
        who = f"（{'/'.join(names)}）" if names else ""
        kind = "3D 发型模型" if has_sk_hair else "脸部/表情贴图"
        return "05_Hair_Face", f"修改角色{kind}{who}"
    if any("_hair_ref" in k or "_hair" in k for k in low_keys):
        return "05_Hair_Face", f"修改角色头发光泽/贴图（{len(asset_keys)} 项）"
    if any("_skin" in k for k in low_keys):
        return "02_Body_Skin", f"替换角色肌肤 / 丝袜贴图（{len(asset_keys)} 项）"

    # Costume texture-only overrides
    if any(k.startswith("t_chr_body_") for k in low_keys):
        return "04_Costumes", f"仅替换服装贴图（无独立 3D 网格，{len(asset_keys)} 项贴图）"

    return "06_System_UI", f"其他配置/资源包（{len(asset_keys)} 项资产，{pak_name}）"


def scan_mods_dir(mods_dir: Path) -> dict[str, Any]:
    """Scan ~mods recursively using authoritative pak TOC entries and compute true file conflicts."""
    if not mods_dir.exists():
        return {"mods_dir": str(mods_dir), "mods": [], "conflicts": [], "categories": CATEGORY_META}

    cache_path = _pak_index_cache_path()
    cache_dict: dict[str, list[str]] = {}
    if cache_path and cache_path.exists():
        try:
            cache_dict = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache_dict = {}
    initial_cache_len = len(cache_dict)
    repak_exe = _default_repak_exe()

    entries: list[ModEntry] = []
    asset_owners: dict[str, list[ModEntry]] = defaultdict(list)

    candidates = sorted(
        [p for p in mods_dir.rglob("*") if p.is_file() and (p.name.lower().endswith(".pak") or p.name.lower().endswith(".pak.disabled"))],
        key=lambda p: str(p.relative_to(mods_dir)).lower(),
    )

    for p in candidates:
        enabled = p.name.lower().endswith(".pak")
        base_pak_name = p.name if enabled else p.name[: -len(".disabled")]
        sig_path = p.with_name(base_pak_name[:-4] + ".sig")
        rel = str(p.relative_to(mods_dir)).replace("\\", "/")
        size = p.stat().st_size

        raw_assets, authoritative = list_true_pak_entries(p, repak_exe=repak_exe, cache_dict=cache_dict)
        sk_body, sk_hair = extract_previewable_sk_meshes(raw_assets, authoritative=authoritative)
        keys = sorted({canonical_asset_key(a) for a in raw_assets})
        cat, summary = classify_and_explain(
            base_pak_name,
            size,
            keys,
            sk_body_meshes=sk_body,
            sk_hair_meshes=sk_hair,
        )

        entry = ModEntry(
            id=rel,
            name=base_pak_name,
            rel_path=rel,
            abs_path=str(p),
            enabled=enabled,
            size_bytes=size,
            has_sig=sig_path.exists(),
            category=cat,
            category_label=CATEGORY_META[cat]["label"],
            summary_zh=summary,
            asset_keys=keys,
            asset_count=len(keys),
            sk_body_meshes=sk_body,
            sk_hair_meshes=sk_hair,
        )
        entries.append(entry)
        if enabled and size < MEGA_PACK_BYTES:
            for k in keys:
                asset_owners[k].append(entry)

    if cache_path and len(cache_dict) != initial_cache_len:
        try:
            cache_path.write_text(json.dumps(cache_dict, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    conflicts: list[ConflictGroup] = []
    for key, owners in sorted(asset_owners.items()):
        if len(owners) > 1:
            ordered = sorted(owners, key=lambda e: (e.name.lower().endswith("_p.pak"), e.name.lower()))
            winner = ordered[-1].rel_path
            conflicts.append(
                ConflictGroup(
                    asset_key=key,
                    asset_desc_zh=describe_asset_key_zh(key),
                    mod_ids=[o.id for o in owners],
                    mod_names=[o.rel_path for o in owners],
                    winner=winner,
                )
            )
            for o in owners:
                o.conflicts.append(key)

    return {
        "mods_dir": str(mods_dir),
        "total_mods": len(entries),
        "enabled_mods": sum(1 for e in entries if e.enabled),
        "conflict_count": len(conflicts),
        "categories": CATEGORY_META,
        "mods": [e.to_dict() for e in entries],
        "conflicts": [c.to_dict() for c in conflicts],
    }


def toggle_mod(mods_dir: Path, rel_path: str, enable: bool) -> dict[str, Any]:
    """Safely enable or disable a mod by toggling .pak <-> .pak.disabled."""
    target = (mods_dir / rel_path).resolve()
    mods_root = mods_dir.resolve()
    if mods_root not in target.parents:
        raise ValueError("Path escapes mods_dir")
    if not target.exists():
        raise FileNotFoundError(f"Mod file not found: {target}")

    if enable:
        if target.name.lower().endswith(".pak"):
            return {"status": "unchanged", "rel_path": rel_path, "enabled": True}
        if not target.name.lower().endswith(".pak.disabled"):
            raise ValueError(f"Not a disabled pak: {target.name}")
        new_path = target.with_name(target.name[: -len(".disabled")])
    else:
        if target.name.lower().endswith(".pak.disabled"):
            return {"status": "unchanged", "rel_path": rel_path, "enabled": False}
        if not target.name.lower().endswith(".pak"):
            raise ValueError(f"Not an active pak: {target.name}")
        new_path = target.with_name(target.name + ".disabled")

    target.rename(new_path)
    return {
        "status": "ok",
        "old_rel_path": rel_path,
        "new_rel_path": str(new_path.relative_to(mods_root)).replace("\\", "/"),
        "enabled": enable,
    }


def rename_mod(mods_dir: Path, rel_path: str, new_stem: str) -> dict[str, Any]:
    """Rename a mod .pak/.pak.disabled and its companion .sig/.json files safely inside mods_dir."""
    mods_root = mods_dir.resolve()
    target = (mods_root / rel_path).resolve()
    if mods_root not in target.parents or not target.exists():
        raise FileNotFoundError(f"Mod file not found: {rel_path}")

    clean_stem = re.sub(r'[<>:"/\\|?*]+', "_", new_stem.strip())
    if clean_stem.lower().endswith(".pak.disabled"):
        clean_stem = clean_stem[: -len(".pak.disabled")]
    elif clean_stem.lower().endswith(".pak"):
        clean_stem = clean_stem[:-4]
    if not clean_stem:
        raise ValueError("新名称不能为空")

    is_disabled = target.name.lower().endswith(".pak.disabled")
    old_base = target.name[: -len(".pak.disabled")] if is_disabled else target.name[:-4]
    new_pak_name = f"{clean_stem}.pak.disabled" if is_disabled else f"{clean_stem}.pak"
    dest_pak = target.with_name(new_pak_name)
    if dest_pak.exists() and dest_pak != target:
        raise FileExistsError(f"目标名称已存在: {new_pak_name}")

    target.rename(dest_pak)
    renamed_companions: list[str] = []
    for ext in (".sig", ".json"):
        old_c = target.with_name(old_base + ext)
        if old_c.exists():
            new_c = dest_pak.with_name(clean_stem + ext)
            old_c.rename(new_c)
            renamed_companions.append(new_c.name)

    return {
        "status": "ok",
        "old_rel_path": rel_path,
        "new_rel_path": str(dest_pak.relative_to(mods_root)).replace("\\", "/"),
        "companions": renamed_companions,
    }


def delete_mod(mods_dir: Path, rel_path: str, trash_dir: Path | None = None) -> dict[str, Any]:
    """Delete a mod .pak/.pak.disabled and its companion .sig/.json (moves to trash_dir if provided)."""
    mods_root = mods_dir.resolve()
    target = (mods_root / rel_path).resolve()
    if mods_root not in target.parents or not target.exists():
        raise FileNotFoundError(f"Mod file not found: {rel_path}")

    is_disabled = target.name.lower().endswith(".pak.disabled")
    old_base = target.name[: -len(".pak.disabled")] if is_disabled else target.name[:-4]
    files_to_remove = [target]
    for ext in (".sig", ".json"):
        comp = target.with_name(old_base + ext)
        if comp.exists():
            files_to_remove.append(comp)

    moved_to: list[str] = []
    if trash_dir is not None:
        trash_dir.mkdir(parents=True, exist_ok=True)
        for f in files_to_remove:
            dest = trash_dir / f.name
            if dest.exists():
                dest = trash_dir / f"{f.stem}_{abs(hash(str(f))) % 10000}{f.suffix}"
            shutil.move(str(f), str(dest))
            moved_to.append(str(dest))
    else:
        for f in files_to_remove:
            f.unlink(missing_ok=True)

    return {
        "status": "ok",
        "rel_path": rel_path,
        "removed_count": len(files_to_remove),
        "moved_to": moved_to,
    }


def import_mod_pak(
    src_path: Path,
    mods_dir: Path,
    category: str = "04_Costumes",
    template_sig: Path | None = None,
) -> dict[str, Any]:
    """Import an external .pak (or .zip containing .pak files) into ~mods/<category>/ with matching .sig."""
    import zipfile

    dest_dir = mods_dir / category
    dest_dir.mkdir(parents=True, exist_ok=True)
    imported: list[str] = []

    def _ensure_sig(pak_dst: Path, sibling_sig: Path | None = None) -> None:
        sig_dst = pak_dst.with_suffix(".sig")
        if sig_dst.exists():
            return
        if sibling_sig and sibling_sig.exists():
            shutil.copy2(sibling_sig, sig_dst)
        elif template_sig and template_sig.exists():
            shutil.copy2(template_sig, sig_dst)

    if src_path.suffix.lower() == ".pak":
        dst = dest_dir / src_path.name
        shutil.copy2(src_path, dst)
        _ensure_sig(dst, src_path.with_suffix(".sig"))
        imported.append(str(dst.relative_to(mods_dir)).replace("\\", "/"))
    elif src_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(src_path, "r") as zf:
            names = zf.namelist()
            for nm in names:
                if nm.lower().endswith(".pak") and not nm.endswith("/"):
                    fname = Path(nm).name
                    dst = dest_dir / fname
                    with zf.open(nm) as src_f, dst.open("wb") as out_f:
                        shutil.copyfileobj(src_f, out_f)
                    # Check if matching .sig is inside zip
                    sig_nm = nm[:-4] + ".sig"
                    if sig_nm in names:
                        with zf.open(sig_nm) as sf, dst.with_suffix(".sig").open("wb") as of:
                            shutil.copyfileobj(sf, of)
                    else:
                        _ensure_sig(dst)
                    imported.append(str(dst.relative_to(mods_dir)).replace("\\", "/"))
    else:
        raise ValueError(f"仅支持导入 .pak 或 .zip 文件: {src_path.name}")

    if not imported:
        raise ValueError(f"压缩包中未找到任何 .pak 文件: {src_path.name}")
    return {"status": "ok", "imported": imported}


def organize_mods_by_category(mods_dir: Path, apply: bool = False) -> dict[str, Any]:
    """Organize loose or miscategorized .pak (+ .sig / .json) files into their true 01..06 category folders."""
    catalog = scan_mods_dir(mods_dir)
    moves: list[dict[str, str]] = []
    mods_root = mods_dir.resolve()
    known_cats = set(CATEGORY_META.keys())

    for m in catalog["mods"]:
        rel = m["rel_path"]
        cat = m["category"]
        parts = rel.split("/")

        # Already inside its correct category folder
        if parts[0] == cat:
            continue

        # Move either top-level loose files OR files sitting inside a WRONG 01..06 category folder
        if len(parts) > 1 and parts[0] not in known_cats:
            continue

        src_pak = mods_root / rel
        sub_rel = "/".join(parts[1:]) if (len(parts) > 1 and parts[0] in known_cats) else src_pak.name
        dest_pak = mods_root / cat / sub_rel
        moves.append({"src": rel, "dst": f"{cat}/{sub_rel}", "category": cat})

        base_name = m["name"][:-4]
        companions = [src_pak.with_name(base_name + ".sig"), src_pak.with_name(base_name + ".json")]

        if apply:
            dest_pak.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_pak), str(dest_pak))
            for comp in companions:
                if comp.exists():
                    shutil.move(str(comp), str(dest_pak.parent / comp.name))

    if apply:
        # Clean up any empty directories left behind after moving miscategorized files
        for d in sorted([p for p in mods_root.rglob("*") if p.is_dir()], key=lambda x: len(x.parts), reverse=True):
            try:
                if not any(d.iterdir()):
                    d.rmdir()
            except Exception:
                pass

    return {
        "applied": apply,
        "move_count": len(moves),
        "moves": moves,
    }
