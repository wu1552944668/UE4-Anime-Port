"""Binary patcher & Pak V4 builder for Starlit Season S4U Camera configs.

Cleanly patches retail `S4UPhotoModeConfig` (Free/Photo Camera freedom) and
`S4UCameraConfig` (Live Auto-Director & Fancam cinematics) without requiring UE4Editor,
and packs into a single conflict-free `zz_01_Camera_P.pak` (Pak V4) + `.sig`.
"""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any


LIVE_CAMERA_PRESETS: dict[str, dict[str, Any]] = {
    "cinematic_landscape": {
        "label": "🎬 电影级多角度自动切镜",
        "desc": "均衡平视+微仰拍+侧摇臂 · 丝滑运镜 · 适度浅景深（推荐日常看 Live）",
        "roll_deg": 0.0,
        "pitch_offset": -8.0,
        "yaw_scale": 1.20,
        "distance_scale": 0.72,
        "interp_scale": 1.35,
        "random_time_scale": 1.35,
        "focal_scale": 1.12,
        "aperture": 2.4,
    },
    "low_angle_auto": {
        "label": "⬆️ 低角度仰拍自动切镜",
        "desc": "所有自动切镜整体下压机位（Pitch -22°）· 舞台前排仰视长腿/全身大仰角",
        "roll_deg": 0.0,
        "pitch_offset": -22.0,
        "yaw_scale": 1.25,
        "distance_scale": 0.62,
        "interp_scale": 1.30,
        "random_time_scale": 1.40,
        "focal_scale": 1.08,
        "aperture": 2.2,
    },
    "orbit_side_auto": {
        "label": "🔄 大幅度环绕侧拍切镜",
        "desc": "大幅扩展左右偏航角（Yaw×1.85）· 侧脸/3/4背影/大摇臂环绕自动切换",
        "roll_deg": 0.0,
        "pitch_offset": -6.0,
        "yaw_scale": 1.85,
        "distance_scale": 0.78,
        "interp_scale": 1.50,
        "random_time_scale": 1.30,
        "focal_scale": 1.05,
        "aperture": 2.6,
    },
    "closeup_idol": {
        "label": "💃 贴脸近景特写切镜",
        "desc": "近距离特写追焦 · 强背景虚化（F1.6）· 慢切镜专注看单人表情与细节",
        "roll_deg": 0.0,
        "pitch_offset": -4.0,
        "yaw_scale": 0.85,
        "distance_scale": 0.52,
        "interp_scale": 1.25,
        "random_time_scale": 1.55,
        "focal_scale": 1.30,
        "aperture": 1.6,
    },
    "high_stage_auto": {
        "label": "⬇️ 高机位俯拍全景切镜",
        "desc": "拉高俯视角（Pitch +18°）· 演唱会二楼看台俯拍 5 人队形与完整舞台灯光",
        "roll_deg": 0.0,
        "pitch_offset": 18.0,
        "yaw_scale": 1.35,
        "distance_scale": 1.08,
        "interp_scale": 1.35,
        "random_time_scale": 1.45,
        "focal_scale": 0.92,
        "aperture": 4.0,
    },
    "vertical_fancam": {
        "label": "📱 竖屏 Fancam 直拍切镜",
        "desc": "Roll=90° 竖屏构图 + 微仰拍近景 · 专为竖屏录屏直拍打造",
        "roll_deg": 90.0,
        "pitch_offset": -10.0,
        "yaw_scale": 1.10,
        "distance_scale": 0.68,
        "interp_scale": 1.25,
        "random_time_scale": 1.30,
        "focal_scale": 1.15,
        "aperture": 2.2,
    },
}


def parse_uasset_names(uasset_bytes: bytes) -> list[str]:
    """Read UE4.24 FName table from a cooked .uasset header."""
    off = 20
    cv_cnt, = struct.unpack_from("<i", uasset_bytes, off)
    off += 4 + cv_cnt * 20
    off += 4  # TotalHeaderSize
    flen, = struct.unpack_from("<i", uasset_bytes, off)
    off += 4 + (flen if flen >= 0 else (-flen) * 2)
    _pkg_flags, name_cnt, name_off = struct.unpack_from("<Iii", uasset_bytes, off)
    names: list[str] = []
    p = name_off
    for _ in range(name_cnt):
        slen, = struct.unpack_from("<i", uasset_bytes, p)
        p += 4
        if slen >= 0:
            s = uasset_bytes[p : p + slen - 1].decode("utf-8", errors="replace")
            p += slen
        else:
            s = uasset_bytes[p : p + (-slen) * 2 - 2].decode("utf-16le", errors="replace")
            p += (-slen) * 2
        p += 4  # FName hash
        names.append(s)
    return names


def scan_float_properties(uasset_bytes: bytes, uexp_bytes: bytes) -> list[tuple[str, float, int]]:
    """Locate every tagged FloatProperty (name, value, byte_offset_in_uexp) safely via FName table."""
    names = parse_uasset_names(uasset_bytes)
    results: list[tuple[str, float, int]] = []
    idx = 0
    end = len(uexp_bytes)
    while idx + 29 <= end:
        n_idx, n_num, t_idx, t_num = struct.unpack_from("<iiii", uexp_bytes, idx)
        if 0 <= n_idx < len(names) and 0 <= t_idx < len(names) and n_num == 0 and t_num == 0:
            if names[t_idx] == "FloatProperty":
                val_size, arr_idx = struct.unpack_from("<ii", uexp_bytes, idx + 16)
                if val_size == 4 and arr_idx == 0 and uexp_bytes[idx + 24] == 0:
                    val, = struct.unpack_from("<f", uexp_bytes, idx + 25)
                    results.append((names[n_idx], val, idx + 25))
                    idx += 29
                    continue
        idx += 1
    return results


def patch_photo_mode_uexp(
    uasset_bytes: bytes,
    uexp_bytes: bytes,
    photo_cfg: dict[str, Any],
) -> tuple[bytes, dict[str, float]]:
    """Patch S4UPhotoModeConfig.uexp with free-camera bounds, speeds, and lens settings."""
    buf = bytearray(uexp_bytes)
    props = scan_float_properties(uasset_bytes, uexp_bytes)

    speed_mult = float(photo_cfg.get("speed_scale", 1.0))
    limit_bottom = float(photo_cfg.get("limit_bottom", -180.0))
    pitch_limit = float(photo_cfg.get("pitch_limit", 180.0))
    zoom_max = float(photo_cfg.get("zoom_max", 500.0))
    focal_len = float(photo_cfg.get("default_focal_length", 50.0))
    aperture = float(photo_cfg.get("default_aperture", 12.0))
    hide_dist = 0.0 if photo_cfg.get("disable_close_hide", True) else 60.0

    direct_overrides: dict[str, float] = {
        "HiddenCharaDistanceXY": hide_dist,
        "LimitYaw": 360.0,
        "LimitPitchUp": abs(pitch_limit),
        "LimitPitchDown": -abs(pitch_limit),
        "LimitZoomMin": 1.0,
        "LimitZoomMax": max(100.0, zoom_max),
        "FreeMoveLimitDistanceXY": 30000.0,
        "FreeMoveLimitHeight": 5000.0,
        "CameraLocationLimitBottom": limit_bottom,
        "CameraTargetLimitBottom": limit_bottom,
        "DefaultFreeFocalLength": max(18.0, min(120.0, focal_len)),
        "DefaultFreeAperture": max(1.2, min(22.0, aperture)),
    }
    vel_keys = {
        "TargetMoveVelocity",
        "CameraMoveRotationVelocity",
        "CameraRollVelocity",
        "CameraZoomVelocity",
    }

    applied: dict[str, float] = {}
    for name, orig_val, offset in props:
        new_val = orig_val
        if name in direct_overrides:
            new_val = direct_overrides[name]
        elif name in vel_keys:
            new_val = max(5.0, orig_val * speed_mult)
        struct.pack_into("<f", buf, offset, float(new_val))
        applied[name] = round(float(new_val), 3)

    return bytes(buf), applied


def scan_rotator_properties(uasset_bytes: bytes, uexp_bytes: bytes) -> list[tuple[str, tuple[float, float, float], int]]:
    """Locate every tagged StructProperty(Rotator) (name, (pitch, yaw, roll), byte_offset_in_uexp)."""
    names = parse_uasset_names(uasset_bytes)
    results: list[tuple[str, tuple[float, float, float], int]] = []
    idx = 0
    end = len(uexp_bytes)
    while idx + 61 <= end:
        n_idx, n_num, t_idx, t_num = struct.unpack_from("<iiii", uexp_bytes, idx)
        if 0 <= n_idx < len(names) and 0 <= t_idx < len(names) and n_num == 0 and t_num == 0:
            if names[t_idx] == "StructProperty":
                vsz, arr_idx, st_idx, st_num = struct.unpack_from("<iiii", uexp_bytes, idx + 16)
                if vsz == 12 and arr_idx == 0 and st_num == 0 and 0 <= st_idx < len(names) and names[st_idx] == "Rotator":
                    p, y, r = struct.unpack_from("<3f", uexp_bytes, idx + 49)
                    results.append((names[n_idx], (p, y, r), idx + 49))
                    idx += 61
                    continue
        idx += 1
    return results


def patch_live_camera_uexp(
    uasset_bytes: bytes,
    uexp_bytes: bytes,
    live_cfg: dict[str, Any],
) -> tuple[bytes, dict[str, Any]]:
    """Patch S4UCameraConfig.uexp (StageS/StageM/StageL) angles, distances, timing, and bokeh."""
    preset_id = str(live_cfg.get("preset", "cinematic_landscape"))
    if preset_id == "retail_vanilla":
        return uexp_bytes, {"preset": "retail_vanilla", "patched_count": 0}

    buf = bytearray(uexp_bytes)
    props = scan_float_properties(uasset_bytes, uexp_bytes)
    rotators = scan_rotator_properties(uasset_bytes, uexp_bytes)

    roll_deg = float(live_cfg.get("roll_deg", 0.0))
    pitch_offset = max(-45.0, min(40.0, float(live_cfg.get("pitch_offset", -8.0))))
    yaw_scale = max(0.40, min(2.50, float(live_cfg.get("yaw_scale", 1.20))))
    dist_scale = max(0.35, min(2.0, float(live_cfg.get("distance_scale", 0.72))))
    interp_scale = max(0.40, min(3.0, float(live_cfg.get("interp_scale", 1.35))))
    rand_scale = max(0.40, min(3.0, float(live_cfg.get("random_time_scale", 1.35))))
    focal_scale = max(0.70, min(1.60, float(live_cfg.get("focal_scale", 1.12))))
    aperture_val = float(live_cfg.get("aperture", 2.4))

    roll_names = {
        "BeginRollRight",
        "EndRollRight",
        "EndRollRigtht",  # Bandai typo in retail asset!
        "BeginRollLeft",
        "EndRollLeft",
        "BeginRollTop",
        "EndRollTop",
        "BeginRollBottom",
        "EndRollBottom",
    }
    dist_names = {"Distance", "UpDistance", "BackDistance"}
    interp_names = {"InterpTime", "SubTargetInterpTime", "TargetTrackingTime", "ZoomInterpTime"}
    focal_names = {"UpFocalLengthRate", "MiddleFocalLengthRate", "LongFocalLengthRate"}
    angle_rot_names = {
        "FrontAngle",
        "TopAngle",
        "BottomAngle",
        "RightAngle",
        "LeftAngle",
        "RotateTop",
        "RotateBottom",
        "RotateRight",
        "RotateLeft",
        "MoveRotateInRight",
        "MoveRotateInLeft",
    }

    patched = 0
    for name, orig_val, offset in props:
        new_val: float | None = None
        if name in roll_names:
            new_val = roll_deg
        elif name in dist_names and orig_val > 1.0:
            new_val = max(35.0, orig_val * dist_scale)
        elif name in interp_names and orig_val > 0.01:
            new_val = max(0.08, orig_val * interp_scale)
        elif name.endswith("RandomTime") and orig_val > 0.01:
            new_val = max(0.5, orig_val * rand_scale)
        elif name in focal_names and orig_val > 0.005:
            new_val = max(0.02, min(0.85, orig_val * focal_scale))
        elif name == "Aperture" and aperture_val > 0.0:
            new_val = max(1.2, min(16.0, aperture_val))
        elif name in ("RotateTopPitch", "RotateBottomPitch"):
            new_val = max(-60.0, min(60.0, orig_val + pitch_offset))
        elif name in ("RotateLeftYaw", "RotateRightYaw"):
            new_val = max(-165.0, min(165.0, orig_val * yaw_scale))

        if new_val is not None:
            struct.pack_into("<f", buf, offset, float(new_val))
            patched += 1

    patched_rot = 0
    for name, (p, y, r), offset in rotators:
        if name in angle_rot_names:
            new_p = max(-55.0, min(55.0, p + pitch_offset))
            new_y = max(-165.0, min(165.0, y * yaw_scale))
            struct.pack_into("<3f", buf, offset, float(new_p), float(new_y), float(r))
            patched_rot += 1

    return bytes(buf), {
        "preset": preset_id,
        "patched_count": patched,
        "patched_rotators": patched_rot,
        "pitch_offset": pitch_offset,
        "yaw_scale": yaw_scale,
        "roll_deg": roll_deg,
        "distance_scale": dist_scale,
        "interp_scale": interp_scale,
        "random_time_scale": rand_scale,
        "focal_scale": focal_scale,
        "aperture": aperture_val,
    }


def build_camera_master_pak(
    retail_template_dir: Path,
    mods_dir: Path,
    repak_exe: Path,
    photo_cfg: dict[str, Any],
    live_cfg: dict[str, Any],
    archive_old_dir: Path | None = None,
) -> dict[str, Any]:
    """Build ONE clean Pak V4 `~mods/01_Camera/zz_01_Camera_P.pak` + `.sig` and archive conflicting old camera paks."""
    s4u_src = retail_template_dir / "StarlitSeason" / "Content" / "Config" / "S4U"
    photo_ua = s4u_src / "S4UPhotoModeConfig.uasset"
    photo_ue = s4u_src / "S4UPhotoModeConfig.uexp"
    cam_ua = s4u_src / "S4UCameraConfig.uasset"
    cam_ue = s4u_src / "S4UCameraConfig.uexp"
    for req in (photo_ua, photo_ue, cam_ua, cam_ue):
        if not req.exists():
            raise FileNotFoundError(f"Missing retail camera template: {req}")

    cam_mods_dir = mods_dir / "01_Camera"
    cam_mods_dir.mkdir(parents=True, exist_ok=True)
    out_pak = cam_mods_dir / "zz_01_Camera_P.pak"
    out_sig = cam_mods_dir / "zz_01_Camera_P.sig"

    # Find valid .sig template before archiving old paks
    sig_src: Path | None = None
    for cand in [out_sig, *cam_mods_dir.glob("*.sig"), *mods_dir.rglob("*.sig")]:
        if cand.exists() and cand.stat().st_size > 0:
            sig_src = cand
            break

    # Patch PhotoMode & Live Camera assets
    photo_ua_b = photo_ua.read_bytes()
    photo_ue_b = photo_ue.read_bytes()
    patched_photo_ue, photo_summary = patch_photo_mode_uexp(photo_ua_b, photo_ue_b, photo_cfg)

    cam_ua_b = cam_ua.read_bytes()
    cam_ue_b = cam_ue.read_bytes()
    patched_cam_ue, live_summary = patch_live_camera_uexp(cam_ua_b, cam_ue_b, live_cfg)

    # Stage into temp dir
    stage_dir = retail_template_dir.parent / "_camera_stage"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    dst_s4u = stage_dir / "StarlitSeason" / "Content" / "Config" / "S4U"
    dst_s4u.mkdir(parents=True, exist_ok=True)

    (dst_s4u / "S4UPhotoModeConfig.uasset").write_bytes(photo_ua_b)
    (dst_s4u / "S4UPhotoModeConfig.uexp").write_bytes(patched_photo_ue)
    include_live = str(live_cfg.get("preset", "cinematic_landscape")) != "retail_vanilla"
    if include_live:
        (dst_s4u / "S4UCameraConfig.uasset").write_bytes(cam_ua_b)
        (dst_s4u / "S4UCameraConfig.uexp").write_bytes(patched_cam_ue)

    tmp_pak = cam_mods_dir / ".zz_01_Camera_P.building.pak"
    if tmp_pak.exists():
        tmp_pak.unlink()

    proc = subprocess.run(
        [str(repak_exe), "pack", "--version", "V4", str(stage_dir), str(tmp_pak)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"repak V4 pack failed: {proc.stderr or proc.stdout}")

    if out_pak.exists():
        out_pak.unlink()
    tmp_pak.rename(out_pak)
    if sig_src and sig_src.resolve() != out_sig.resolve():
        shutil.copy2(sig_src, out_sig)

    # Archive any old conflicting camera paks in 01_Camera/
    archived: list[str] = []
    if archive_old_dir is not None:
        archive_old_dir.mkdir(parents=True, exist_ok=True)
        for old in list(cam_mods_dir.glob("*.pak*")):
            if old.name.startswith("zz_01_Camera_P."):
                continue
            dst = archive_old_dir / old.name
            if dst.exists():
                dst.unlink()
            shutil.move(str(old), str(dst))
            archived.append(old.name)
            old_sig = old.with_suffix(".sig")
            if old.name.lower().endswith(".pak.disabled"):
                old_sig = old.with_name(old.name[:-13] + ".sig")
            if old_sig.exists():
                dst_s = archive_old_dir / old_sig.name
                if dst_s.exists():
                    dst_s.unlink()
                shutil.move(str(old_sig), str(dst_s))

    return {
        "ok": True,
        "out_pak": str(out_pak),
        "out_sig": str(out_sig),
        "pak_bytes": out_pak.stat().st_size,
        "include_live": include_live,
        "photo_summary": photo_summary,
        "live_summary": live_summary,
        "archived_old": archived,
    }
