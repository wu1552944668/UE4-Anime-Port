"""Inspect UE4 .pak files (standalone or inside .zip archives) without external binaries."""

from __future__ import annotations

import re
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

ASSET_STRING_RE = re.compile(rb"[A-Za-z0-9_/\.\-\+]+\.(?:uasset|uexp|ubulk|ini|umap)")


@dataclass
class PakReport:
    source: str
    pak_name: str
    size_bytes: int
    has_sig: bool
    categories: list[str]
    assets: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def classify_assets(assets: list[str]) -> list[str]:
    cats: set[str] = set()
    for a in assets:
        low = a.lower()
        if "s4ucameraconfig" in low or "s4uphotomodeconfig" in low or "camera" in low:
            cats.add("camera")
        if "physics" in low or "gpa_chr_body" in low:
            cats.add("physics")
        if "datatable" in low or "heighttable" in low or "md/charactermodel" in low:
            cats.add("datatable")
        if "model/character/body/cos" in low and "gpa_" not in low:
            cats.add("costume_mesh")
        if "model/character/head" in low or "face" in low:
            cats.add("character_head")
        if low.endswith(".ini"):
            cats.add("config_ini")
    return sorted(cats) if cats else ["other"]


def scan_pak_bytes(data: bytes) -> list[str]:
    raw_matches = ASSET_STRING_RE.findall(data)
    decoded = {m.decode("ascii", errors="ignore") for m in raw_matches}
    # Filter out tiny false positives like ".uasset"
    return sorted(p for p in decoded if len(p) > 7 and not p.startswith("."))


def inspect_path(target: Path) -> list[PakReport]:
    reports: list[PakReport] = []
    if target.is_dir():
        for child in sorted(target.iterdir()):
            if child.suffix.lower() in {".pak", ".zip"}:
                reports.extend(inspect_path(child))
        return reports

    suffix = target.suffix.lower()
    if suffix == ".pak":
        data = target.read_bytes()
        assets = scan_pak_bytes(data)
        sig_exists = target.with_suffix(".sig").exists()
        reports.append(
            PakReport(
                source=str(target),
                pak_name=target.name,
                size_bytes=len(data),
                has_sig=sig_exists,
                categories=classify_assets(assets),
                assets=assets,
            )
        )
    elif suffix == ".zip":
        with zipfile.ZipFile(target, "r") as zf:
            names = set(zf.namelist())
            for name in sorted(names):
                if name.lower().endswith(".pak"):
                    data = zf.read(name)
                    assets = scan_pak_bytes(data)
                    sig_candidate = name[:-4] + ".sig"
                    has_sig = sig_candidate in names
                    reports.append(
                        PakReport(
                            source=str(target),
                            pak_name=name,
                            size_bytes=len(data),
                            has_sig=has_sig,
                            categories=classify_assets(assets),
                            assets=assets,
                        )
                    )
    else:
        raise ValueError(f"Unsupported file type for inspect: {target}")
    return reports
