"""Unified Costume Workspace: unpack multi-costume & single .pak mods into individual
editable costume entries and rebuild ONE consolidated master .pak (`zz_04_Costumes_Master_P.pak`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

MASTER_PAK_STEM = "zz_04_Costumes_Master_P"
BODY_SLOT_RE = re.compile(r"(Model/Character/Body/(?:Cos|Priv)/([^/]+))/", re.IGNORECASE)
SK_UASSET_RE = re.compile(r"/SK_[^/]+\.uasset$", re.IGNORECASE)


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_\-]+", "_", text).strip("_")
    return s[:48] or "costume"


def _find_content_root(unpacked_dir: Path) -> Path:
    """Locate the directory whose children start with `StarlitSeason/Content/...`."""
    if (unpacked_dir / "StarlitSeason" / "Content").exists():
        return unpacked_dir
    for p in unpacked_dir.rglob("Content"):
        if p.is_dir() and p.parent.name.lower() == "starlitseason":
            return p.parent.parent
    return unpacked_dir


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _rel_ue4_path(file_path: Path, content_root: Path) -> str:
    rel = file_path.relative_to(content_root).as_posix()
    if not rel.lower().startswith("starlitseason/"):
        rel = "StarlitSeason/Content/" + rel.lstrip("/")
    return rel


def load_workspace_manifest(workspace_dir: Path) -> dict[str, Any]:
    mp = workspace_dir / "manifest.json"
    if not mp.exists():
        return {
            "version": 1,
            "master_pak_stem": MASTER_PAK_STEM,
            "dirty": False,
            "updated_at": "",
            "entries": [],
        }
    return json.loads(mp.read_text(encoding="utf-8"))


def save_workspace_manifest(workspace_dir: Path, manifest: dict[str, Any]) -> Path:
    workspace_dir.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = datetime.now().isoformat(timespec="seconds")
    mp = workspace_dir / "manifest.json"
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return mp


def _unpack_single_pak_to_workspace(
    pak_path: Path,
    workspace_dir: Path,
    repak_exe: Path,
    existing_entries: list[dict[str, Any]],
    active_slots: set[str],
    source_label: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Unpack one .pak into individual entries under `workspace_dir/entries/` and shared files."""
    entries_root = workspace_dir / "entries"
    shared_root = workspace_dir / "shared_tables"
    entries_root.mkdir(parents=True, exist_ok=True)
    shared_root.mkdir(parents=True, exist_ok=True)

    existing_ids = {e["entry_id"] for e in existing_entries}
    new_entries: list[dict[str, Any]] = []
    shared_count = 0
    src_name = source_label or pak_path.stem

    with tempfile.TemporaryDirectory(prefix="ue4_unpack_") as td:
        tmp_out = Path(td) / "out"
        cmd = [str(repak_exe), "unpack", "-o", str(tmp_out), str(pak_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"repak unpack failed for {pak_path.name}: {proc.stderr or proc.stdout}")

        root = _find_content_root(tmp_out)
        all_files = [p for p in root.rglob("*") if p.is_file()]

        by_slot_raw: dict[str, list[tuple[Path, str]]] = defaultdict(list)
        other_files: list[tuple[Path, str]] = []
        for f in all_files:
            rel = _rel_ue4_path(f, root)
            m = BODY_SLOT_RE.search(rel)
            if m:
                slot_folder = m.group(2)  # e.g. chr_body_c00000 or chr_body_cos004
                by_slot_raw[slot_folder].append((f, rel))
            else:
                other_files.append((f, rel))

        # Only slots that contain an actual SK_*.uasset mesh become standalone costume entries;
        # texture-only companion folders (e.g. shared cos004 skin shadow or ModText) stay attached as companion files!
        by_slot: dict[str, list[tuple[Path, str]]] = {}
        for slot_folder, flist in by_slot_raw.items():
            if any(SK_UASSET_RE.search(rel) for _, rel in flist):
                by_slot[slot_folder] = flist
            else:
                other_files.extend(flist)

        is_multi_pack = len(by_slot) > 3
        # For large multi-packs (e.g. 300 in 1 pack), DataTables/Acce/Widgets go to shared_tables.
        # For small single-slot mods, companion textures/materials stay inside that entry's folder.
        if is_multi_pack or not by_slot:
            for src_f, rel in other_files:
                dst = shared_root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst)
                shared_count += 1
            attach_other_to_first = False
        else:
            attach_other_to_first = True

        for idx, (slot_folder, flist) in enumerate(sorted(by_slot.items(), key=lambda kv: kv[0].lower())):
            slot_low = slot_folder.lower()
            is_custom_c_slot = bool(re.match(r"^chr_body_c\d{4,}$", slot_low))

            # Pick deterministic unique entry_id
            if is_custom_c_slot:
                short_code = slot_low.replace("chr_body_", "")
                base_id = f"pack300_{short_code}"
                disp_name = f"合集 #{short_code.upper()}"
                group_tag = "pack300"
            else:
                short_slot = slot_low.replace("chr_body_", "")
                base_id = f"{_slugify(pak_path.stem)}_{short_slot}"
                disp_name = f"{pak_path.stem}" if len(by_slot) == 1 else f"{pak_path.stem} ({short_slot})"
                group_tag = "single_mod"

            entry_id = base_id
            n = 2
            while entry_id in existing_ids:
                entry_id = f"{base_id}_{n}"
                n += 1
            existing_ids.add(entry_id)

            entry_dir = entries_root / entry_id
            if entry_dir.exists():
                shutil.rmtree(entry_dir)
            entry_dir.mkdir(parents=True, exist_ok=True)

            entry_files: list[str] = []
            mesh_rel = ""
            files_to_copy = list(flist)
            if attach_other_to_first and idx == 0:
                files_to_copy.extend(other_files)

            for src_f, rel in files_to_copy:
                dst = entry_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst)
                entry_files.append(rel)
                if not mesh_rel and SK_UASSET_RE.search(rel):
                    mesh_rel = rel

            # Conflict policy: first entry claiming a target_slot is enabled; duplicates default disabled
            if slot_low not in active_slots:
                enabled = True
                active_slots.add(slot_low)
            else:
                enabled = False

            new_entries.append(
                {
                    "entry_id": entry_id,
                    "display_name": disp_name,
                    "target_slot": slot_folder,
                    "source_pak": src_name,
                    "group": group_tag,
                    "enabled": enabled,
                    "mesh_rel_path": mesh_rel,
                    "file_count": len(entry_files),
                    "is_custom_slot": is_custom_c_slot,
                }
            )

    return new_entries, shared_count


def unpack_all_costume_paks(
    mods_dir: Path,
    workspace_dir: Path,
    repak_exe: Path,
) -> dict[str, Any]:
    """Unpack every .pak in `mods_dir/04_Costumes` (excluding master pak) into `workspace_dir`."""
    cos_dir = mods_dir / "04_Costumes"
    if not cos_dir.exists():
        raise FileNotFoundError(f"Costumes directory not found: {cos_dir}")

    if workspace_dir.exists():
        shutil.rmtree(workspace_dir)
    workspace_dir.mkdir(parents=True, exist_ok=True)

    paks = sorted(
        p for p in cos_dir.rglob("*.pak")
        if p.stem.lower() != MASTER_PAK_STEM.lower()
    )

    entries: list[dict[str, Any]] = []
    active_slots: set[str] = set()
    total_shared = 0
    unpacked_paks: list[str] = []

    # Process single/named costume mods first so they win slot priority over generic packs if any overlap
    paks_sorted = sorted(paks, key=lambda p: (1 if "300 in 1" in p.name.lower() else 0, p.name.lower()))
    for pak in paks_sorted:
        rel_src = pak.relative_to(cos_dir).as_posix()
        new_e, sh_cnt = _unpack_single_pak_to_workspace(
            pak, workspace_dir, repak_exe, entries, active_slots, source_label=rel_src
        )
        entries.extend(new_e)
        total_shared += sh_cnt
        unpacked_paks.append(rel_src)

    manifest = {
        "version": 1,
        "master_pak_stem": MASTER_PAK_STEM,
        "dirty": True,
        "source_pak_count": len(unpacked_paks),
        "shared_file_count": total_shared,
        "entries": entries,
    }
    save_workspace_manifest(workspace_dir, manifest)
    return manifest


def import_pak_into_workspace(
    workspace_dir: Path,
    source_path: Path,
    repak_exe: Path,
) -> list[dict[str, Any]]:
    """Unpack a newly imported .pak or .zip (containing .pak) directly into the unified workspace."""
    manifest = load_workspace_manifest(workspace_dir)
    entries = manifest.get("entries", [])
    active_slots = {e["target_slot"].lower() for e in entries if e.get("enabled")}

    paks_to_import: list[Path] = []
    tmp_ctx = None
    try:
        if source_path.suffix.lower() == ".zip":
            tmp_ctx = tempfile.TemporaryDirectory(prefix="ue4_imp_zip_")
            with zipfile.ZipFile(source_path, "r") as zf:
                zf.extractall(tmp_ctx.name)
            paks_to_import = sorted(Path(tmp_ctx.name).rglob("*.pak"))
        elif source_path.suffix.lower() == ".pak":
            paks_to_import = [source_path]
        else:
            raise ValueError(f"仅支持导入 .pak 或 .zip 文件: {source_path.name}")

        if not paks_to_import:
            raise ValueError(f"未在 {source_path.name} 中找到 .pak 文件")

        added: list[dict[str, Any]] = []
        for pak in paks_to_import:
            new_e, _ = _unpack_single_pak_to_workspace(
                pak, workspace_dir, repak_exe, entries, active_slots, source_label=pak.name
            )
            entries.extend(new_e)
            added.extend(new_e)

        manifest["entries"] = entries
        manifest["dirty"] = True
        save_workspace_manifest(workspace_dir, manifest)
        return added
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def rename_workspace_entry(workspace_dir: Path, entry_id: str, new_name: str) -> dict[str, Any]:
    clean = new_name.strip()
    if not clean:
        raise ValueError("名称不能为空")
    manifest = load_workspace_manifest(workspace_dir)
    for e in manifest.get("entries", []):
        if e["entry_id"] == entry_id:
            e["display_name"] = clean
            save_workspace_manifest(workspace_dir, manifest)
            return e
    raise KeyError(f"Entry not found: {entry_id}")


def set_workspace_entry_enabled(
    workspace_dir: Path,
    entry_id: str,
    enabled: bool,
    exclusive_slot: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Enable/disable an entry. If `exclusive_slot` is True and enabling, auto-disable competing entries on the same UE4 slot."""
    manifest = load_workspace_manifest(workspace_dir)
    target = None
    for e in manifest.get("entries", []):
        if e["entry_id"] == entry_id:
            target = e
            break
    if target is None:
        raise KeyError(f"Entry not found: {entry_id}")

    auto_disabled: list[str] = []
    target["enabled"] = bool(enabled)
    if enabled and exclusive_slot:
        slot_low = target["target_slot"].lower()
        for e in manifest.get("entries", []):
            if e["entry_id"] != entry_id and e.get("enabled") and e["target_slot"].lower() == slot_low:
                e["enabled"] = False
                auto_disabled.append(e["display_name"])

    manifest["dirty"] = True
    save_workspace_manifest(workspace_dir, manifest)
    return target, auto_disabled


def delete_workspace_entries(
    workspace_dir: Path,
    entry_ids: list[str],
    trash_dir: Path,
) -> int:
    """Safely move selected costume entries to `trash_dir` and remove them from manifest."""
    id_set = set(entry_ids)
    manifest = load_workspace_manifest(workspace_dir)
    kept: list[dict[str, Any]] = []
    removed = 0
    trash_dir.mkdir(parents=True, exist_ok=True)
    for e in manifest.get("entries", []):
        if e["entry_id"] in id_set:
            src_dir = workspace_dir / "entries" / e["entry_id"]
            if src_dir.exists():
                dst_dir = trash_dir / e["entry_id"]
                if dst_dir.exists():
                    dst_dir = trash_dir / f"{e['entry_id']}_{datetime.now().strftime('%H%M%S')}"
                shutil.move(str(src_dir), str(dst_dir))
            removed += 1
        else:
            kept.append(e)

    manifest["entries"] = kept
    manifest["dirty"] = True
    save_workspace_manifest(workspace_dir, manifest)
    return removed


def build_master_costume_pak(
    workspace_dir: Path,
    mods_dir: Path,
    repak_exe: Path,
    sig_source: Path | None = None,
    archive_old_paks_dir: Path | None = None,
) -> dict[str, Any]:
    """Merge `shared_tables/` + all `enabled=True` entries into ONE `zz_04_Costumes_Master_P.pak` + `.sig`."""
    manifest = load_workspace_manifest(workspace_dir)
    entries = manifest.get("entries", [])
    enabled_entries = [e for e in entries if e.get("enabled")]

    cos_dir = mods_dir / "04_Costumes"
    cos_dir.mkdir(parents=True, exist_ok=True)
    out_pak = cos_dir / f"{MASTER_PAK_STEM}.pak"
    out_sig = cos_dir / f"{MASTER_PAK_STEM}.sig"

    # Find a valid .sig file before archiving old paks
    sig_src = sig_source if (sig_source and sig_source.exists()) else None
    if sig_src is None:
        for cand in [out_sig, *mods_dir.rglob("*.sig"), *mods_dir.parent.glob("*.sig")]:
            if cand.exists() and cand.stat().st_size > 0:
                sig_src = cand
                break

    stage_dir = workspace_dir / "_build_stage"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    linked_files = 0
    shared_root = workspace_dir / "shared_tables"
    if shared_root.exists():
        for f in shared_root.rglob("*"):
            if f.is_file():
                rel = f.relative_to(shared_root)
                _link_or_copy(f, stage_dir / rel)
                linked_files += 1

    for e in enabled_entries:
        edir = workspace_dir / "entries" / e["entry_id"]
        if not edir.exists():
            continue
        for f in edir.rglob("*"):
            if f.is_file():
                rel = f.relative_to(edir)
                _link_or_copy(f, stage_dir / rel)
                linked_files += 1

    tmp_pak = cos_dir / f".{MASTER_PAK_STEM}.building.pak"
    if tmp_pak.exists():
        tmp_pak.unlink()

    cmd = [str(repak_exe), "pack", "--version", "V8B", "--compression", "Zlib", str(stage_dir), str(tmp_pak)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"repak pack failed: {proc.stderr or proc.stdout}")

    if out_pak.exists():
        out_pak.unlink()
    shutil.move(str(tmp_pak), str(out_pak))

    if sig_src and sig_src.resolve() != out_sig.resolve():
        shutil.copy2(sig_src, out_sig)

    # Archive old scattered .pak/.sig files if requested
    archived_count = 0
    if archive_old_paks_dir is not None:
        archive_old_paks_dir.mkdir(parents=True, exist_ok=True)
        for old_f in list(cos_dir.rglob("*")):
            if not old_f.is_file():
                continue
            if old_f.stem.lower() == MASTER_PAK_STEM.lower():
                continue
            if old_f.suffix.lower() not in (".pak", ".sig", ".disabled"):
                continue
            rel = old_f.relative_to(cos_dir)
            dst = archive_old_paks_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst.unlink()
            shutil.move(str(old_f), str(dst))
            archived_count += 1
        # Clean empty subdirectories left inside 04_Costumes
        for d in sorted(cos_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()

    # Clean up hardlink build stage immediately (files remain in entries/ & shared_tables/)
    shutil.rmtree(stage_dir, ignore_errors=True)

    manifest["dirty"] = False
    manifest["last_build_pak"] = str(out_pak)
    manifest["last_build_enabled_count"] = len(enabled_entries)
    manifest["last_build_file_count"] = linked_files
    save_workspace_manifest(workspace_dir, manifest)

    return {
        "master_pak": str(out_pak),
        "master_sig": str(out_sig) if out_sig.exists() else "",
        "size_mb": round(out_pak.stat().st_size / (1024 * 1024), 2),
        "enabled_costumes": len(enabled_entries),
        "total_costumes": len(entries),
        "packed_files": linked_files,
        "archived_old_files": archived_count,
    }
