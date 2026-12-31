"""Recursive Starlit Season ~mods catalog, Chinese explainer, conflict detector, and organizer."""

from __future__ import annotations

import re
import shutil
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .pak_inspector import ASSET_STRING_RE

# Max bytes to read for full scan; larger paks scan the tail index block (UE4 pak index is at EOF)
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


def scan_pak_file_fast(pak_path: Path) -> list[str]:
    """Scan a .pak file for UE4 asset strings without loading multi-GB archives into RAM."""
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


def canonical_asset_key(raw_path: str) -> str:
    """Normalize UE4 asset path to a canonical stem for conflict matching across relative/full paks."""
    norm = raw_path.replace("\\", "/").strip("/")
    stem = Path(norm).stem
    return stem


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


def classify_and_explain(pak_name: str, size_bytes: int, asset_keys: list[str]) -> tuple[str, str]:
    """Return (category_code, human_readable_chinese_summary)."""
    low_keys = [k.lower() for k in asset_keys]
    key_set = set(low_keys)

    if size_bytes >= MEGA_PACK_BYTES:
        low_name = pak_name.lower()
        if "skin" in low_name or any("_skin" in k for k in low_keys):
            return "02_Body_Skin", f"肌肤/体型大型贴图包（{size_bytes / 1e6:.0f} MB，{len(asset_keys)} 项索引）"
        if "face" in low_name or "cheak" in low_name or "cheek" in low_name or "hair" in low_name:
            return "05_Hair_Face", f"脸部/发型大型资源包（{size_bytes / 1e6:.0f} MB，{len(asset_keys)} 项索引）"
        return "04_Costumes", f"服装补充大包（{size_bytes / 1e6:.0f} MB，{len(asset_keys)} 项索引）"

    # 1. Camera
    if "s4uphotomodeconfig" in key_set or "s4ucameraconfig" in key_set:
        parts = []
        if "s4ucameraconfig" in key_set:
            parts.append("Live 演出镜头")
        if "s4uphotomodeconfig" in key_set:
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

    # 3. Body / Skin / DataTable
    if "md_bodytype" in key_set:
        extra = " + 素体物理" if any(k.startswith("gpa_chr_body_base") for k in low_keys) else ""
        return "02_Body_Skin", f"修改角色体型/身材比例表 (MD_BodyType){extra}"
    if "charactermodeldatatable" in key_set:
        return "02_Body_Skin", "修改角色模型/肤色映射表 (CharacterModelDataTable)"
    if any(k.startswith("mi_chr_body_skin") or k.startswith("mi_chr_body_skmo") for k in low_keys) and not any(
        k.startswith("sk_chr_body_") for k in low_keys
    ):
        return "02_Body_Skin", f"修改角色通用肤质/光泽材质（{len(asset_keys)} 项材质）"

    # 4. Physics (pure physics mods without costume SK meshes)
    has_sk_body = any(k.startswith("sk_chr_body_") for k in low_keys)
    if "md_physicscharabustparam" in key_set and not has_sk_body:
        gpa_cnt = sum(1 for k in low_keys if k.startswith("gpa_chr_body_"))
        if gpa_cnt:
            return "03_Physics", f"修改胸部晃动参数 + {gpa_cnt} 套服装裙摆物理"
        return "03_Physics", "修改胸部物理晃动参数 (MD_PhysicsCharaBustParam)"
    gpa_body_cnt = sum(1 for k in low_keys if k.startswith("gpa_chr_body_"))
    if gpa_body_cnt > 0 and not has_sk_body:
        return "03_Physics", f"修改 {gpa_body_cnt} 套服装裙摆/身体物理 (GPA)"
    gpa_hair_cnt = sum(1 for k in low_keys if k.startswith("gpa_chr_") and "hair" in k)
    if gpa_hair_cnt > 0 and not any(k.startswith("sk_chr_") for k in low_keys):
        return "03_Physics", f"修改 {gpa_hair_cnt} 位角色头发物理 (GPA)"

    # 5. Costume Mesh / Material
    if has_sk_body:
        cos_ids = sorted({m.group(1).lower() for k in asset_keys for m in [COS_RE.search(k)] if m})
        cos_hint = f" ({', '.join(cos_ids[:4])}{'...' if len(cos_ids) > 4 else ''})" if cos_ids else ""
        extra = " + 配套物理" if gpa_body_cnt > 0 else ""
        return "04_Costumes", f"替换服装模型与贴图{cos_hint}{extra}"

    # 6. Hair / Face / 2D portraits
    if any(k.startswith("wdt_mapchara_") for k in low_keys):
        return "05_Hair_Face", f"替换 2D 立绘 / 地图角色图像（{len(asset_keys)} 项）"
    if any(k.startswith("sk_chr_") and "hair" in k for k in low_keys) or any("_face" in k for k in low_keys):
        chrs = sorted({m.group(1).lower() for k in asset_keys for m in [CHR_RE.search(k)] if m})
        names = [IDOL_NAMES.get(c, c) for c in chrs[:3]]
        who = f"（{'/'.join(names)}）" if names else ""
        return "05_Hair_Face", f"修改角色发型 / 脸部贴图{who}"
    if any("_hair_ref" in k or "_hair" in k for k in low_keys):
        return "05_Hair_Face", f"修改角色头发光泽/贴图（{len(asset_keys)} 项）"
    if any("_skin" in k for k in low_keys):
        return "02_Body_Skin", f"替换角色肌肤 / 丝袜贴图（{len(asset_keys)} 项）"

    return "04_Costumes", f"其他 UE4 资产包（{len(asset_keys)} 项资产，文件名: {pak_name}）"


def scan_mods_dir(mods_dir: Path) -> dict[str, Any]:
    """Scan ~mods recursively (both .pak and .pak.disabled) and compute conflicts."""
    if not mods_dir.exists():
        return {"mods_dir": str(mods_dir), "mods": [], "conflicts": [], "categories": CATEGORY_META}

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

        raw_assets = scan_pak_file_fast(p)
        # Keep unique canonical keys (prefer .uasset/.uexp deduplicated)
        keys = sorted({canonical_asset_key(a) for a in raw_assets})
        cat, summary = classify_and_explain(base_pak_name, size, keys)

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
        )
        entries.append(entry)
        if enabled and size < MEGA_PACK_BYTES:
            for k in keys:
                asset_owners[k].append(entry)

    conflicts: list[ConflictGroup] = []
    for key, owners in sorted(asset_owners.items()):
        if len(owners) > 1:
            # UE4 mounts paks alphabetically by filename (with _P suffix taking precedence)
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


def organize_mods_by_category(mods_dir: Path, apply: bool = False) -> dict[str, Any]:
    """Plan or execute organizing top-level .pak (+ .sig / .json) into category folders inside ~mods."""
    catalog = scan_mods_dir(mods_dir)
    moves: list[dict[str, str]] = []
    mods_root = mods_dir.resolve()

    for m in catalog["mods"]:
        rel = m["rel_path"]
        cat = m["category"]
        # Already inside its target category folder
        if rel.startswith(cat + "/"):
            continue
        # Only auto-move top-level loose files; preserve author-grouped subfolders unless already in another category
        if "/" in rel:
            continue

        src_pak = mods_root / rel
        dest_dir = mods_root / cat
        dest_pak = dest_dir / src_pak.name
        moves.append({"src": rel, "dst": f"{cat}/{src_pak.name}", "category": cat})

        # Companion .sig and .json
        base_name = m["name"][:-4]  # strip .pak
        companions = [src_pak.with_name(base_name + ".sig"), src_pak.with_name(base_name + ".json")]

        if apply:
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_pak), str(dest_pak))
            for comp in companions:
                if comp.exists():
                    shutil.move(str(comp), str(dest_dir / comp.name))

    return {
        "applied": apply,
        "move_count": len(moves),
        "moves": moves,
    }
