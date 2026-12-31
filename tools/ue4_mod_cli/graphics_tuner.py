"""Starlit Season (UE 4.24) real-game HiDPI + RTX supersampling graphics tuner.

Fixes the Windows 200% DPI scaling trap (where Borderless UE4 locks to 1280x800)
and applies clean [SystemSettings] presets to Engine.ini & GameUserSettings.ini.
"""

from __future__ import annotations

import configparser
import os
import re
import shutil
from pathlib import Path
from typing import Any

SECTION_BEGIN = "; === UE4-ANIME-PORT GRAPHICS PRESET BEGIN ==="
SECTION_END = "; === UE4-ANIME-PORT GRAPHICS PRESET END ==="

GRAPHICS_PRESETS: dict[str, dict[str, Any]] = {
    "dldsr_225_4k": {
        "label": "DLDSR 2.25x AI 超分 (3840×2400 独占全屏)",
        "screen_percentage": 100,
        "width": 3840,
        "height": 2400,
        "fullscreen_mode": 0,
        "lines": [
            "[SystemSettings]",
            "r.ScreenPercentage=100",
            "r.DefaultFeature.AntiAliasing=2",
            "r.TemporalAA.Upsampling=0",
            "r.TemporalAACurrentFrameWeight=0.25",
            "r.TemporalAASamples=8",
            "r.TemporalAACatmullRom=1",
            "r.Tonemapper.Sharpen=0.35",
            "r.SceneColorFringeQuality=0",
            "r.MotionBlurQuality=0",
            "r.MaxAnisotropy=16",
            "r.MipMapLODBias=-0.5",
            "r.Streaming.PoolSize=8192",
            "r.Streaming.LimitPoolSizeToVRAM=0",
            "r.Streaming.FullyLoadUsedTextures=1",
            "r.Shadow.MaxResolution=4096",
            "r.Shadow.MaxCSMResolution=4096",
            "r.Shadow.CSM.MaxCascades=4",
            "r.Shadow.DistanceScale=1.5",
            "r.ViewDistanceScale=2.0",
            "r.SkeletalMeshLODBias=-1",
            "r.StaticMeshLODDistanceScale=0.5",
            "r.BloomQuality=5",
            "r.AmbientOcclusionLevels=3",
        ],
    },
    "rtx_4k_ultra": {
        "label": "RTX 4K 超采样 (2560×1600 @ 150%)",
        "screen_percentage": 150,
        "lines": [
            "[SystemSettings]",
            "r.ScreenPercentage=150",
            "r.DefaultFeature.AntiAliasing=2",
            "r.TemporalAA.Upsampling=1",
            "r.TemporalAACurrentFrameWeight=0.22",
            "r.TemporalAASamples=8",
            "r.TemporalAACatmullRom=1",
            "r.Tonemapper.Sharpen=0.75",
            "r.SceneColorFringeQuality=0",
            "r.MotionBlurQuality=0",
            "r.MaxAnisotropy=16",
            "r.MipMapLODBias=-0.5",
            "r.Streaming.PoolSize=8192",
            "r.Streaming.LimitPoolSizeToVRAM=0",
            "r.Streaming.FullyLoadUsedTextures=1",
            "r.Shadow.MaxResolution=4096",
            "r.Shadow.MaxCSMResolution=4096",
            "r.Shadow.CSM.MaxCascades=4",
            "r.Shadow.DistanceScale=1.5",
            "r.ViewDistanceScale=2.0",
            "r.SkeletalMeshLODBias=-1",
            "r.StaticMeshLODDistanceScale=0.5",
            "r.BloomQuality=5",
            "r.AmbientOcclusionLevels=3",
        ],
    },
    "native_2k_crisp": {
        "label": "原生 2K 锐利画质 (2560×1600)",
        "screen_percentage": 100,
        "lines": [
            "[SystemSettings]",
            "r.ScreenPercentage=100",
            "r.DefaultFeature.AntiAliasing=2",
            "r.TemporalAACurrentFrameWeight=0.22",
            "r.TemporalAASamples=8",
            "r.TemporalAACatmullRom=1",
            "r.Tonemapper.Sharpen=0.65",
            "r.SceneColorFringeQuality=0",
            "r.MotionBlurQuality=0",
            "r.MaxAnisotropy=16",
            "r.MipMapLODBias=-0.25",
            "r.Streaming.PoolSize=4096",
            "r.Shadow.MaxResolution=2048",
            "r.Shadow.CSM.MaxCascades=4",
            "r.ViewDistanceScale=1.5",
            "r.SkeletalMeshLODBias=-1",
        ],
    },
    "vanilla_default": {
        "label": "恢复游戏原版默认 Engine.ini",
        "screen_percentage": 100,
        "lines": [],
    },
}


def default_starlit_config_dir() -> Path:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    return local_app / "StarlitSeason" / "Saved" / "Config" / "WindowsNoEditor"


def discover_starlit_executables(extra_game_root: Path | None = None) -> list[Path]:
    """Locate all StarlitSeason-Win64-Shipping.exe binaries (local workspace + Steam libraries)."""
    found: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if p.exists():
            key = str(p.resolve()).lower()
            if key not in seen:
                seen.add(key)
                found.append(p.resolve())

    rel_exes = [
        Path("StarlitSeason/Binaries/Win64/StarlitSeason-Win64-Shipping.exe"),
        Path("StarlitSeason.exe"),
    ]
    if extra_game_root:
        for rel in rel_exes:
            _add(extra_game_root / rel)

    # Discover Steam libraries from Windows registry + libraryfolders.vdf
    steam_roots: list[Path] = []
    try:
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for sub in (r"Software\Valve\Steam", r"Software\WOW6432Node\Valve\Steam"):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        for vname in ("SteamPath", "InstallPath"):
                            try:
                                sp, _ = winreg.QueryValueEx(k, vname)
                                if sp:
                                    steam_roots.append(Path(sp))
                            except OSError:
                                pass
                except OSError:
                    pass
    except Exception:
        pass

    for sr in list(steam_roots):
        vdf = sr / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            txt = vdf.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                steam_roots.append(Path(m.group(1).replace("\\\\", "\\")))

    folder_names = ("StarlitSeason", "THE IDOLM@STER STARLIT SEASON")
    for base in steam_roots + [Path("C:/Program Files (x86)/Steam"), Path("D:/steam"), Path("D:/SteamLibrary"), Path("E:/SteamLibrary")]:
        for fname in folder_names:
            for rel in rel_exes:
                _add(base / "steamapps/common" / fname / rel)

    return found


def apply_windows_dpi_and_gpu_flags(exe_paths: list[Path]) -> list[str]:
    """Set ~ HIGHDPIAWARE and High-Performance Discrete GPU preference for each StarlitSeason exe."""
    applied: list[str] = []
    try:
        import winreg
    except ImportError:
        return applied

    for exe in exe_paths:
        exe_str = str(exe.resolve())
        # 1. Disable Windows 200% DPI virtualization so UE4 sees native 2560x1600!
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
        ) as k:
            winreg.SetValueEx(k, exe_str, 0, winreg.REG_SZ, "~ HIGHDPIAWARE")

        # 2. Force High-Performance Discrete GPU (RTX 5090) in Windows Graphics Settings
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\DirectX\UserGpuPreferences"
        ) as k:
            winreg.SetValueEx(k, exe_str, 0, winreg.REG_SZ, "GpuPreference=2;")

        applied.append(exe_str)
    return applied


def update_game_user_settings_ini(
    config_dir: Path,
    width: int = 2560,
    height: int = 1600,
    fullscreen_mode: int = 1,
) -> Path:
    """Update GameUserSettings.ini to native monitor resolution and max scalability groups."""
    config_dir.mkdir(parents=True, exist_ok=True)
    ini_path = config_dir / "GameUserSettings.ini"
    bak_path = config_dir / "GameUserSettings.ini.bak"
    if ini_path.exists() and not bak_path.exists():
        shutil.copy2(ini_path, bak_path)

    text = ini_path.read_text(encoding="utf-8", errors="ignore") if ini_path.exists() else ""
    updates = {
        "sg.ResolutionQuality": "100.000000",
        "sg.ViewDistanceQuality": "3",
        "sg.AntiAliasingQuality": "3",
        "sg.ShadowQuality": "3",
        "sg.PostProcessQuality": "3",
        "sg.TextureQuality": "3",
        "sg.EffectsQuality": "3",
        "sg.FoliageQuality": "3",
        "sg.ShadingQuality": "3",
        "ResolutionSizeX": str(width),
        "ResolutionSizeY": str(height),
        "LastUserConfirmedResolutionSizeX": str(width),
        "LastUserConfirmedResolutionSizeY": str(height),
        "DesiredScreenWidth": str(width),
        "DesiredScreenHeight": str(height),
        "LastUserConfirmedDesiredScreenWidth": str(width),
        "LastUserConfirmedDesiredScreenHeight": str(height),
        "FullscreenMode": str(fullscreen_mode),
        "LastConfirmedFullscreenMode": str(fullscreen_mode),
        "PreferredFullscreenMode": str(fullscreen_mode),
        "bUseDynamicResolution": "False",
    }

    if text.strip():
        lines = text.splitlines()
        out_lines: list[str] = []
        seen_keys: set[str] = set()
        for ln in lines:
            if "=" in ln and not ln.strip().startswith(("[", ";")):
                k = ln.split("=", 1)[0].strip()
                if k in updates:
                    out_lines.append(f"{k}={updates[k]}")
                    seen_keys.add(k)
                    continue
            out_lines.append(ln)
        text = "\n".join(out_lines) + "\n"
    else:
        text = (
            "[ScalabilityGroups]\n"
            + "\n".join(f"{k}={v}" for k, v in updates.items() if k.startswith("sg."))
            + "\n\n[/Script/Engine.GameUserSettings]\n"
            + "\n".join(f"{k}={v}" for k, v in updates.items() if not k.startswith("sg."))
            + "\n"
        )

    ini_path.write_text(text, encoding="utf-8")
    return ini_path


def update_engine_ini_preset(config_dir: Path, preset_key: str = "rtx_4k_ultra") -> Path:
    """Write or clear the managed [SystemSettings] graphics preset block in Engine.ini."""
    if preset_key not in GRAPHICS_PRESETS:
        raise ValueError(f"Unknown preset: {preset_key}")
    config_dir.mkdir(parents=True, exist_ok=True)
    ini_path = config_dir / "Engine.ini"
    bak_path = config_dir / "Engine.ini.bak"
    if ini_path.exists() and not bak_path.exists():
        shutil.copy2(ini_path, bak_path)

    raw = ini_path.read_text(encoding="utf-8", errors="ignore") if ini_path.exists() else ""
    # Strip any previous managed block
    cleaned = re.sub(
        rf"\n?{re.escape(SECTION_BEGIN)}.*?{re.escape(SECTION_END)}\n?",
        "\n",
        raw,
        flags=re.DOTALL,
    ).strip()

    preset_lines = GRAPHICS_PRESETS[preset_key]["lines"]
    if preset_lines:
        block = "\n".join([SECTION_BEGIN, *preset_lines, SECTION_END])
        final_text = f"{cleaned}\n\n{block}\n" if cleaned else f"{block}\n"
    else:
        final_text = f"{cleaned}\n" if cleaned else ""

    ini_path.write_text(final_text, encoding="utf-8")
    return ini_path


def apply_real_game_graphics_preset(
    preset_key: str = "rtx_4k_ultra",
    width: int = 2560,
    height: int = 1600,
    extra_game_root: Path | None = None,
    config_dir: Path | None = None,
) -> dict[str, Any]:
    """End-to-end real-game graphics upgrade: HiDPI + Discrete GPU + GameUserSettings + Engine.ini."""
    cfg_dir = config_dir or default_starlit_config_dir()
    meta = GRAPHICS_PRESETS[preset_key]
    eff_w = int(meta.get("width", width))
    eff_h = int(meta.get("height", height))
    eff_fs = int(meta.get("fullscreen_mode", 1))
    exes = discover_starlit_executables(extra_game_root=extra_game_root)
    dpi_applied = apply_windows_dpi_and_gpu_flags(exes)
    gus_path = update_game_user_settings_ini(cfg_dir, width=eff_w, height=eff_h, fullscreen_mode=eff_fs)
    eng_path = update_engine_ini_preset(cfg_dir, preset_key=preset_key)
    return {
        "preset": preset_key,
        "preset_label": meta["label"],
        "resolution": f"{eff_w}x{eff_h}",
        "fullscreen_mode": eff_fs,
        "executables_patched": dpi_applied,
        "game_user_settings_ini": str(gus_path),
        "engine_ini": str(eng_path),
    }
