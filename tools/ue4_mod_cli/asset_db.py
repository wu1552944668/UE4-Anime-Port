"""Starlit Season asset & costume ID database + mod scaffold generator."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).resolve().parent / "data" / "starlit_catalog.json"
COS_FOLDER_RE = re.compile(r"^(cos\d+)", re.IGNORECASE)
PRIV_FOLDER_RE = re.compile(r"^priv_(\d+)_(chr\d+)", re.IGNORECASE)


def load_starlit_catalog() -> dict[str, Any]:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def costume_ue4_folder(costume_id: str) -> str:
    """Map a Starlit Season costume ID (e.g. cos019A or priv_001_chr0101_a_01) to its UE4 folder name."""
    cid = costume_id.strip()
    m_cos = COS_FOLDER_RE.match(cid)
    if m_cos:
        return f"chr_body_{m_cos.group(1).lower()}"
    m_priv = PRIV_FOLDER_RE.match(cid)
    if m_priv:
        return f"chr_body_priv{m_priv.group(1)}_{m_priv.group(2).lower()}"
    return f"chr_body_{cid.lower()}"


def costume_ue4_category_dir(costume_id: str) -> str:
    """Return 'Priv' for personal casual clothes (priv_*) and 'Cos' for stage costumes."""
    return "Priv" if PRIV_FOLDER_RE.match(costume_id.strip()) else "Cos"


def enrich_catalog_with_mods(mods_catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return idols/costumes/songs enriched with UE4 asset paths and matching installed ~mods."""
    base = load_starlit_catalog()
    mods = (mods_catalog or {}).get("mods", [])

    # Build quick lookup from lowercase asset keys to mod rel_paths
    mod_index: list[tuple[str, str]] = [
        (m["rel_path"], " ".join(m.get("asset_keys", [])).lower() + " " + m["rel_path"].lower())
        for m in mods
    ]

    enriched_idols = []
    for idol in base["idols"]:
        cid = idol["id"].lower()
        hits = [rel for rel, hay in mod_index if cid in hay]
        enriched_idols.append(
            {
                **idol,
                "ue4_face_path": f"StarlitSeason/Content/Model/Character/Chr/{cid}/Mesh/SK_chr_{cid}_face",
                "ue4_hair_path": f"StarlitSeason/Content/Model/Character/Chr/{cid}/Mesh/SK_chr_{cid}_hair",
                "ue4_costume_table": f"StarlitSeason/Content/MD/CharacterModel/CharacterCostume/CharacterCostume_{cid}_DataTable",
                "matched_mods": hits,
            }
        )

    enriched_costumes = []
    for cos in base["costumes"]:
        folder = costume_ue4_folder(cos["id"])
        cat_dir = costume_ue4_category_dir(cos["id"])
        token = folder.replace("chr_body_", "")
        hits = [rel for rel, hay in mod_index if token in hay]
        beginner_warn = cos["id"].upper() in {"COS008A", "COS008B"}
        enriched_costumes.append(
            {
                **cos,
                "ue4_folder": folder,
                "ue4_content_path": f"StarlitSeason/Content/Model/Character/Body/{cat_dir}/{folder}/",
                "beginner_warning": "双网格分离槽位（身体与布料分离），新手建议优先选其他槽位" if beginner_warn else "",
                "matched_mods": hits,
            }
        )

    return {
        "game": base["game"],
        "ue_version": base["ue_version"],
        "counts": base["counts"],
        "idols": enriched_idols,
        "costumes": enriched_costumes,
        "songs": base["songs"],
        "stages": base.get("stages", []),
        "expressions": base.get("expressions", []),
    }


def create_costume_mod_scaffold(
    work_dir: Path,
    mod_name: str,
    costume_id: str,
) -> dict[str, Any]:
    """Create a compliant StarlitSeason/Content/... staging scaffold for a new costume mod."""
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in mod_name.strip()) or f"Mod_{costume_id}"
    folder = costume_ue4_folder(costume_id)
    cat_dir = costume_ue4_category_dir(costume_id)

    stage_root = work_dir / "scaffolds" / safe_name
    cos_root = stage_root / "StarlitSeason" / "Content" / "Model" / "Character" / "Body" / cat_dir / folder
    mesh_dir = cos_root / "Mesh"
    tex_dir = cos_root / "Texture"
    mesh_dir.mkdir(parents=True, exist_ok=True)
    tex_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "mod_name": safe_name,
        "costume_id": costume_id,
        "ue4_folder": folder,
        "staging_root": str(stage_root),
        "mesh_dir": str(mesh_dir),
        "texture_dir": str(tex_dir),
        "rules": [
            "Blender U3 门禁：骨架命名为 Armature，UV 命名为 DiffuseUV，包含 glamor 形态键与顶点色描边 A 通道。",
            "UE 4.24 Cook 后仅复制 Mesh/ 和 Texture/ 下的 .uasset/.uexp/.ubulk 到本脚手架。",
            "严禁包含 Base/ 骨架目录；除非自定义透明/遮罩，否则不要包含 Material/ 目录。",
            f"打包命令：python -m tools.ue4_mod_cli pack \"{stage_root}\" --out \"runs/{safe_name}.pak\"",
        ],
    }
    (stage_root / "scaffold_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return manifest
