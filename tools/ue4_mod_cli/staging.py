"""Validate Starlit Season staging directories and wrap repak/UnrealPak + .sig pairing."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class StageCheckResult:
    staging_dir: str
    ok: bool
    asset_count: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def validate_staging_dir(
    staging_dir: Path,
    allow_material: bool = False,
    allow_orphan_uexp: bool = False,
) -> StageCheckResult:
    """Validate a UE4 mod staging directory before packing into .pak.

    Expected layout:
      <staging_dir>/StarlitSeason/Content/...
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not staging_dir.exists() or not staging_dir.is_dir():
        return StageCheckResult(
            staging_dir=str(staging_dir),
            ok=False,
            asset_count=0,
            errors=[f"Staging directory does not exist: {staging_dir}"],
        )

    content_root = staging_dir / "StarlitSeason" / "Content"
    if not content_root.exists():
        errors.append("Missing required mount directory: StarlitSeason/Content/")
        return StageCheckResult(
            staging_dir=str(staging_dir),
            ok=False,
            asset_count=0,
            errors=errors,
        )

    uassets: set[Path] = set()
    uexps: set[Path] = set()
    total_files = 0

    for p in content_root.rglob("*"):
        if not p.is_file():
            continue
        total_files += 1
        rel_parts = [part.lower() for part in p.relative_to(content_root).parts]

        # Rule 1: Never ship Base skeleton folder in costume mods
        if len(rel_parts) >= 4 and rel_parts[:4] == ["model", "character", "body", "base"]:
            errors.append(
                f"Forbidden Base skeleton asset found (remove Base/ before packing): {p.relative_to(staging_dir)}"
            )

        # Rule 2: Costume Material folder should normally be excluded so native shaders remain intact
        if (
            not allow_material
            and len(rel_parts) >= 6
            and rel_parts[:4] == ["model", "character", "body", "cos"]
            and "material" in rel_parts[4:]
        ):
            errors.append(
                f"Forbidden Costume Material asset found (remove Material/ or pass --allow-material): {p.relative_to(staging_dir)}"
            )

        if p.suffix.lower() == ".uasset":
            uassets.add(p.with_suffix(""))
        elif p.suffix.lower() == ".uexp":
            uexps.add(p.with_suffix(""))

    if total_files == 0:
        errors.append("StarlitSeason/Content/ contains no files.")

    # Rule 3: Check .uasset <-> .uexp pairing
    for stem in sorted(uassets - uexps):
        warnings.append(f".uasset without companion .uexp: {stem.relative_to(staging_dir)}.uasset")
    for stem in sorted(uexps - uassets):
        msg = f"Orphan .uexp without companion .uasset: {stem.relative_to(staging_dir)}.uexp"
        if allow_orphan_uexp:
            warnings.append(msg)
        else:
            errors.append(msg)

    return StageCheckResult(
        staging_dir=str(staging_dir),
        ok=len(errors) == 0,
        asset_count=total_files,
        errors=errors,
        warnings=warnings,
    )


def pack_staging_dir(
    staging_dir: Path,
    out_pak: Path,
    repak_exe: Path | None = None,
    unrealpak_exe: Path | None = None,
    template_sig: Path | None = None,
    allow_material: bool = False,
    allow_orphan_uexp: bool = False,
) -> Path:
    """Validate staging_dir, pack into out_pak using repak (preferred) or UnrealPak, and pair .sig."""
    check = validate_staging_dir(
        staging_dir,
        allow_material=allow_material,
        allow_orphan_uexp=allow_orphan_uexp,
    )
    if not check.ok:
        raise ValueError("Staging check failed:\n  - " + "\n  - ".join(check.errors))

    out_pak.parent.mkdir(parents=True, exist_ok=True)

    if repak_exe and repak_exe.exists():
        subprocess.run(
            [str(repak_exe), "pack", "--version", "V4", str(staging_dir), str(out_pak)],
            check=True,
        )
    elif unrealpak_exe and unrealpak_exe.exists():
        filelist = out_pak.with_suffix(".filelist.txt")
        content_glob = str((staging_dir / "*").resolve())
        filelist.write_text(f'"{content_glob}" "../../../"\n', encoding="utf-8")
        try:
            subprocess.run(
                [str(unrealpak_exe), str(out_pak), f"-create={filelist}", "-compress"],
                check=True,
            )
        finally:
            if filelist.exists():
                filelist.unlink()
    else:
        raise FileNotFoundError(
            "Neither repak_exe nor unrealpak_exe is configured/found. "
            "See docs/ASSETS_CHECKLIST.md to install repak."
        )

    if template_sig:
        if not template_sig.exists():
            raise FileNotFoundError(f"Template .sig not found: {template_sig}")
        shutil.copy2(template_sig, out_pak.with_suffix(".sig"))

    return out_pak


def deploy_mod(
    source: Path,
    mods_dir: Path,
    template_sig: Path | None = None,
) -> list[Path]:
    """Deploy a .pak (with companion .sig) or a .zip containing .pak/.sig into ~mods."""
    import zipfile

    mods_dir.mkdir(parents=True, exist_ok=True)
    deployed: list[Path] = []

    if source.suffix.lower() == ".pak":
        dest_pak = mods_dir / source.name
        shutil.copy2(source, dest_pak)
        deployed.append(dest_pak)

        src_sig = source.with_suffix(".sig")
        dest_sig = dest_pak.with_suffix(".sig")
        if src_sig.exists():
            shutil.copy2(src_sig, dest_sig)
            deployed.append(dest_sig)
        elif template_sig and template_sig.exists():
            shutil.copy2(template_sig, dest_sig)
            deployed.append(dest_sig)
        else:
            raise FileNotFoundError(
                f"No companion .sig found next to {source} and no valid template_sig provided."
            )
        return deployed

    if source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source, "r") as zf:
            names = set(zf.namelist())
            paks = [n for n in sorted(names) if n.lower().endswith(".pak")]
            if not paks:
                raise ValueError(f"No .pak files found inside {source}")
            for pak_entry in paks:
                pak_name = Path(pak_entry).name
                dest_pak = mods_dir / pak_name
                dest_pak.write_bytes(zf.read(pak_entry))
                deployed.append(dest_pak)

                sig_entry = pak_entry[:-4] + ".sig"
                dest_sig = dest_pak.with_suffix(".sig")
                if sig_entry in names:
                    dest_sig.write_bytes(zf.read(sig_entry))
                    deployed.append(dest_sig)
                elif template_sig and template_sig.exists():
                    shutil.copy2(template_sig, dest_sig)
                    deployed.append(dest_sig)
                else:
                    raise FileNotFoundError(
                        f"No .sig found for {pak_entry} in {source} and no template_sig provided."
                    )
        return deployed

    raise ValueError(f"Unsupported mod source for deploy: {source} (expected .pak or .zip)")

