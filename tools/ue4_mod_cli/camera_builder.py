"""Binary patcher & Pak V4 builder for Starlit Season S4U Camera configs.

In S4U Live, Mode 1 (AUTO) uses each song's hardcoded MV timeline, while the other
3 live camera slots are driven directly by `S4UCameraConfig.uexp`:
  - Slot A: `NoramlConfig` (常规/定点) -> now turned into an auto-switching angle slot!
  - Slot B: `Track/UpBack/Pan/TargetInterp/AllPan/Pendulum` (跟随/追焦) -> multi-angle auto-orbit/closeup!
  - Slot C: `StageMoveConfig` (舞台移动) -> dynamic crane/sweeping stage camera!

This module patches every struct section independently so all 3 non-AUTO slots in
S4U Live become distinct, lively auto-switching cameras with dramatically different angles.
"""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any


SLOT_ANGLE_STYLES: dict[str, dict[str, Any]] = {
    "diagonal_low_fixed": {
        "label": "📐 斜角低仰拍固定 (参考 斜/01/02 · 75~85%全身)",
        "desc": "复刻 斜/01/02：FOLLOW CAM3 Roll=+48° + Pitch -23° + 距235 + Zoom=0.22 + TargetOffsetZ=-35（头脚均在框内占80%）",
        "fixed": True,
        "use_low_height_table": True,
        "distance": 235.0,
        "pitch_front": -23.0,
        "pitch_bottom": -23.0,
        "pitch_top": -23.0,
        "pitch_side": -23.0,
        "yaw_fixed": 12.0,
        "yaw_side": 42.0,
        "yaw_orbit": 165.0,
        "focal_up": 0.28,
        "focal_mid": 0.22,
        "focal_long": 0.14,
        "aperture": 100.0,
        "interp_time": 999.0,
        "random_time": 999.0,
        "roll_deg": 48.0,
        "target_offset_z": -35.0,
    },
    "stage_fixed_wide": {
        "label": "🎯 舞台全景固定机位",
        "desc": "稳健中远景舞台全景固定视角 · 适合纵览 5 人编队走位与灯光",
        "fixed": True,
        "distance": 680.0,
        "pitch_front": -6.0,
        "pitch_bottom": -6.0,
        "pitch_top": -6.0,
        "pitch_side": -6.0,
        "yaw_fixed": 0.0,
        "yaw_side": 0.0,
        "yaw_orbit": 0.0,
        "focal_up": 0.28,
        "focal_mid": 0.18,
        "focal_long": 0.10,
        "aperture": 3.2,
        "interp_time": 999.0,
        "random_time": 999.0,
        "roll_deg": 0.0,
    },
    "low_angle_auto": {
        "label": "⬆️ 低角度仰拍自动切镜",
        "desc": "下压机位 Pitch -22°~-28° · 近距仰拍全身/长腿 · 每 3.5 秒自动换角度",
        "distance": 460.0,
        "pitch_front": -20.0,
        "pitch_bottom": -28.0,
        "pitch_top": -10.0,
        "pitch_side": -20.0,
        "yaw_side": 42.0,
        "yaw_orbit": 65.0,
        "focal_up": 0.36,
        "focal_mid": 0.24,
        "focal_long": 0.14,
        "aperture": 2.2,
        "interp_time": 4.5,
        "random_time": 3.5,
        "roll_deg": 0.0,
    },
    "orbit_side_auto": {
        "label": "🔄 上/下/左/后 全方位防钻地自动切镜",
        "desc": "融合参考图 上(+42°俯拍) / 下(-23°正仰) / 左(±42°/-22°侧仰) / 后(180°/-24°全身背仰)，75~85%构图",
        "use_low_height_table": True,
        "distance": 255.0,
        "pitch_front": -23.0,
        "pitch_bottom": -26.0,
        "pitch_top": 42.0,
        "pitch_side": -22.0,
        "yaw_side": 42.0,
        "yaw_orbit": 165.0,
        "focal_up": 0.28,
        "focal_mid": 0.13,
        "focal_long": 0.10,
        "aperture": 100.0,
        "interp_time": 5.5,
        "random_time": 3.5,
        "roll_deg": 0.0,
    },
    "closeup_idol": {
        "label": "💃 贴脸近景特写切镜",
        "desc": "超近距特写（距离 260~340）· 强背景虚化 F1.5 · 专注偶像表情与舞姿",
        "distance": 300.0,
        "pitch_front": -4.0,
        "pitch_bottom": -12.0,
        "pitch_top": 6.0,
        "pitch_side": -6.0,
        "yaw_side": 28.0,
        "yaw_orbit": 45.0,
        "focal_up": 0.44,
        "focal_mid": 0.30,
        "focal_long": 0.18,
        "aperture": 1.5,
        "interp_time": 4.0,
        "random_time": 4.0,
        "roll_deg": 0.0,
    },
    "cinematic_crane": {
        "label": "🎬 电影级大摇臂巡航切镜",
        "desc": "中近距丝滑大摇臂推拉 · 兼顾单人特写与 5 人舞台队形层次感",
        "distance": 620.0,
        "pitch_front": -6.0,
        "pitch_bottom": -14.0,
        "pitch_top": 14.0,
        "pitch_side": -8.0,
        "yaw_side": 45.0,
        "yaw_orbit": 75.0,
        "focal_up": 0.32,
        "focal_mid": 0.18,
        "focal_long": 0.10,
        "aperture": 2.6,
        "interp_time": 6.5,
        "random_time": 4.2,
        "roll_deg": 0.0,
    },
    "high_stage_auto": {
        "label": "⬇️ 高机位俯拍全景切镜",
        "desc": "演唱会二楼看台俯拍（Pitch +18°~+28°）· 纵览 5 人走位与灯光",
        "distance": 880.0,
        "pitch_front": 18.0,
        "pitch_bottom": 10.0,
        "pitch_top": 28.0,
        "pitch_side": 18.0,
        "yaw_side": 48.0,
        "yaw_orbit": 75.0,
        "focal_up": 0.28,
        "focal_mid": 0.16,
        "focal_long": 0.08,
        "aperture": 4.0,
        "interp_time": 6.0,
        "random_time": 4.5,
        "roll_deg": 0.0,
    },
    "vertical_fancam": {
        "label": "📱 竖屏 Fancam 直拍切镜",
        "desc": "Roll=90° 竖屏构图 + 微仰拍近景 · 适合竖屏录屏直拍",
        "distance": 360.0,
        "pitch_front": -10.0,
        "pitch_bottom": -18.0,
        "pitch_top": 6.0,
        "pitch_side": -12.0,
        "yaw_side": 35.0,
        "yaw_orbit": 55.0,
        "focal_up": 0.34,
        "focal_mid": 0.20,
        "focal_long": 0.11,
        "aperture": 2.2,
        "interp_time": 5.0,
        "random_time": 3.8,
        "roll_deg": 90.0,
    },
}

# Backwards-compatible alias
LIVE_CAMERA_PRESETS = SLOT_ANGLE_STYLES


def parse_uasset_names(uasset_bytes: bytes) -> list[str]:
    """Read UE4.24 FName table from a cooked .uasset header."""
    off = 20
    cv_cnt, = struct.unpack_from("<i", uasset_bytes, off)
    off += 4 + cv_cnt * 20
    off += 4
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
        p += 4
        names.append(s)
    return names


def scan_float_properties(uasset_bytes: bytes, uexp_bytes: bytes) -> list[tuple[str, float, int]]:
    """Locate every tagged FloatProperty (name, value, byte_offset_in_uexp)."""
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


def _scan_sectioned_props(
    uasset_bytes: bytes,
    uexp_bytes: bytes,
) -> list[tuple[str, str, str, Any, int]]:
    """Walk S4UCameraConfig.uexp sequentially tracking which parent StructProperty section we are in.

    Returns list of (section_name, prop_name, prop_kind, value, offset).
    """
    names = parse_uasset_names(uasset_bytes)
    section_names = {
        "NoramlConfig",
        "TrackConfig",
        "UpBackConfig",
        "PanConfig",
        "TargetInterpConfig",
        "AllPanConfig",
        "PendulumConfig",
        "StageMoveConfig",
        "RandomizeConfig",
    }
    cur_section = "Root"
    out: list[tuple[str, str, str, Any, int]] = []
    idx = 0
    end = len(uexp_bytes)
    while idx + 25 <= end:
        n_idx, n_num, t_idx, t_num = struct.unpack_from("<iiii", uexp_bytes, idx)
        if 0 <= n_idx < len(names) and 0 <= t_idx < len(names) and n_num == 0 and t_num == 0:
            pname, tname = names[n_idx], names[t_idx]
            if tname == "StructProperty":
                vsz, aidx, st_idx, st_num = struct.unpack_from("<iiii", uexp_bytes, idx + 16)
                if aidx == 0 and st_num == 0 and 0 <= st_idx < len(names):
                    stname = names[st_idx]
                    if pname in section_names:
                        cur_section = pname
                        idx += 49
                        continue
                    if stname in ("Vector", "Rotator") and vsz == 12 and idx + 61 <= end:
                        x, y, z = struct.unpack_from("<3f", uexp_bytes, idx + 49)
                        out.append((cur_section, pname, stname, (x, y, z), idx + 49))
                        idx += 61
                        continue
            elif tname == "FloatProperty":
                vsz, aidx = struct.unpack_from("<ii", uexp_bytes, idx + 16)
                if vsz == 4 and aidx == 0 and idx + 29 <= end and uexp_bytes[idx + 24] == 0:
                    val, = struct.unpack_from("<f", uexp_bytes, idx + 25)
                    out.append((cur_section, pname, "float", val, idx + 25))
                    idx += 29
                    continue
        idx += 1
    return out


def patch_photo_mode_uexp(
    uasset_bytes: bytes,
    uexp_bytes: bytes,
    photo_cfg: dict[str, Any],
) -> tuple[bytes, dict[str, float]]:
    """Patch S4UPhotoModeConfig.uexp with free-camera bounds."""
    buf = bytearray(uexp_bytes)
    props = scan_float_properties(uasset_bytes, uexp_bytes)
    hide_dist = 0.0 if photo_cfg.get("disable_close_hide", True) else 60.0
    pitch_limit = float(photo_cfg.get("pitch_limit", 180.0))
    limit_bottom = float(photo_cfg.get("limit_bottom", -180.0))
    zoom_max = float(photo_cfg.get("zoom_max", 500.0))
    direct = {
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
    }
    applied: dict[str, float] = {}
    for name, orig_val, offset in props:
        val = direct.get(name, orig_val)
        struct.pack_into("<f", buf, offset, float(val))
        applied[name] = round(float(val), 3)
    return bytes(buf), applied


def patch_live_camera_uexp(
    uasset_bytes: bytes,
    uexp_bytes: bytes,
    live_cfg: dict[str, Any],
) -> tuple[bytes, dict[str, Any]]:
    """Patch all 3 S4U Live non-AUTO camera slots independently with distinct auto-switching angles!

    - `slot_normal` -> `NoramlConfig` + `Normal*RandomTime`
    - `slot_follow` -> `TrackConfig` / `UpBackConfig` / `PanConfig` / `TargetInterpConfig` / `AllPanConfig` / `PendulumConfig` + `Follow*RandomTime`
    - `slot_stage`  -> `StageMoveConfig`
    """
    s_normal_id = str(live_cfg.get("slot_normal", "orbit_side_auto"))
    s_follow_id = str(live_cfg.get("slot_follow", "diagonal_low_fixed"))
    s_stage_id = str(live_cfg.get("slot_stage", "stage_fixed_wide"))

    st_normal = SLOT_ANGLE_STYLES.get(s_normal_id, SLOT_ANGLE_STYLES["orbit_side_auto"])
    st_follow = SLOT_ANGLE_STYLES.get(s_follow_id, SLOT_ANGLE_STYLES["diagonal_low_fixed"])
    st_stage = SLOT_ANGLE_STYLES.get(s_stage_id, SLOT_ANGLE_STYLES["stage_fixed_wide"])

    # Global fine-tune multipliers from sliders
    pitch_bias = float(live_cfg.get("pitch_bias", 0.0))
    dist_mult = max(0.5, min(1.8, float(live_cfg.get("distance_mult", 1.0))))
    cut_time = max(1.5, min(10.0, float(live_cfg.get("cut_interval_sec", 3.5))))
    aperture_override = float(live_cfg.get("aperture", 0.0))

    buf = bytearray(uexp_bytes)
    entries = _scan_sectioned_props(uasset_bytes, uexp_bytes)

    roll_names = {
        "BeginRollRight", "EndRollRight", "EndRollRigtht",
        "BeginRollLeft", "EndRollLeft",
        "BeginRollTop", "EndRollTop",
        "BeginRollBottom", "EndRollBottom",
    }

    patched_floats = 0
    patched_rotators = 0

    for sec, pname, pkind, val, off in entries:
        if sec == "NoramlConfig":
            st = st_normal
            if pkind == "float":
                nv: float | None = None
                if pname == "Distance":
                    nv = max(180.0, st["distance"] * dist_mult)
                elif pname == "UpFocalLengthRate":
                    nv = st["focal_up"]
                elif pname == "MiddleFocalLengthRate":
                    nv = st["focal_mid"]
                elif pname == "LongFocalLengthRate":
                    nv = st["focal_long"]
                elif pname == "Aperture":
                    nv = aperture_override if aperture_override > 0 else st["aperture"]
                if nv is not None:
                    struct.pack_into("<f", buf, off, float(nv))
                    patched_floats += 1
            elif pkind == "Rotator":
                p, y, r = val
                np_, ny_, nr_ = p, y, st["roll_deg"]
                if st.get("fixed"):
                    np_ = st["pitch_front"] + pitch_bias
                    ny_ = float(st.get("yaw_fixed", 0.0))
                else:
                    if pname == "FrontAngle":
                        np_, ny_ = st["pitch_front"] + pitch_bias, 0.0
                    elif pname == "BottomAngle":
                        np_, ny_ = st["pitch_bottom"] + pitch_bias, 180.0
                    elif pname == "TopAngle":
                        np_, ny_ = st["pitch_top"] + pitch_bias, 0.0
                    elif pname == "RightAngle":
                        np_, ny_ = st["pitch_side"] + pitch_bias, -st["yaw_side"]
                    elif pname == "LeftAngle":
                        np_, ny_ = st["pitch_side"] + pitch_bias, st["yaw_side"]
                struct.pack_into("<3f", buf, off, float(np_), float(ny_), float(nr_))
                patched_rotators += 1

        elif sec in ("TrackConfig", "UpBackConfig", "PanConfig", "TargetInterpConfig", "AllPanConfig", "PendulumConfig"):
            st = st_follow
            # FOLLOW CAM 1 (Track): 下.png 正前低仰拍追焦 (above floor!)
            # FOLLOW CAM 2 (UpBack/Pan): 左.png + 后2.png 侧/后低仰拍 (Roll=0, above floor!)
            # FOLLOW CAM 3 (TargetInterp): 斜.png / 01 / 02 斜角低仰拍固定主槽 (Roll=-48, above floor!)
            # FOLLOW CAM 4 (AllPan/Pendulum): 上.png (+38°俯拍) + 后.png 防钻地
            is_cam3 = sec == "TargetInterpConfig"
            if pkind == "float":
                nv = None
                if pname == "Distance":
                    if sec == "TrackConfig":
                        base_d = 300.0
                    elif sec == "PendulumConfig":
                        base_d = 380.0
                    elif sec == "PanConfig":
                        base_d = 150.0
                    elif sec == "AllPanConfig":
                        base_d = 220.0
                    else:
                        base_d = st["distance"]
                    nv = max(140.0, base_d * dist_mult)
                elif pname == "UpDistance":
                    nv = max(165.0, 195.0 * dist_mult)
                elif pname == "BackDistance":
                    nv = max(195.0, 225.0 * dist_mult)
                elif pname == "Zoom":
                    nv = 22.0 if sec == "PanConfig" else 22.0
                elif pname == "InterpTime":
                    if sec == "TargetInterpConfig":
                        nv = 6.0 if st.get("fixed") else 0.35
                    elif sec == "PendulumConfig":
                        nv = 5.0
                    else:
                        nv = 6.0
                elif pname in roll_names:
                    if is_cam3:
                        # Top/Left/Right keep diagonal Roll (+48°); Bottom (↓) is straight rear low-angle (Roll=0°)
                        nv = 0.0 if "Bottom" in pname else st["roll_deg"]
                    else:
                        nv = 0.0
                elif pname == "Aperture":
                    nv = aperture_override if aperture_override > 0 else st["aperture"]
                elif pname == "UpFocalLengthRate":
                    nv = 0.34 if sec == "TrackConfig" else st["focal_up"]
                elif pname == "MiddleFocalLengthRate":
                    nv = 0.22 if sec == "TrackConfig" else st["focal_mid"]
                elif pname in ("BeginZoom", "EndZoom"):
                    nv = 0.22
                elif pname in ("BeginZoomRate", "EndZoomRate"):
                    nv = 0.24
                elif pname == "RotateRightYaw":
                    nv = -30.0
                elif pname == "RotateLeftYaw":
                    nv = 30.0
                elif pname == "RotateTopPitch":
                    nv = -6.0 + pitch_bias
                elif pname == "RotateBottomPitch":
                    nv = -14.0 + pitch_bias
                if nv is not None:
                    struct.pack_into("<f", buf, off, float(nv))
                    patched_floats += 1
            elif pkind == "Rotator":
                p, y, r = val
                np_, ny_, nr_ = p, y, (st["roll_deg"] if is_cam3 else 0.0)
                if is_cam3 and st.get("fixed"):
                    if pname == "RotateBottom":
                        # FOLLOW CAM 3 + ↓ = exact 后.png rear full-body low-angle!
                        np_, ny_, nr_ = -26.0 + pitch_bias, 180.0, 0.0
                    else:
                        np_ = st["pitch_front"] + pitch_bias
                        ny_ = float(st.get("yaw_fixed", 18.0))
                elif sec in ("UpBackConfig", "PanConfig"):
                    # 下.png (front-low) & 左.png (side-low): steeper upward low-angle (Roll=0)
                    if pname == "RotateRight":
                        np_, ny_ = -24.0 + pitch_bias, -12.0
                    elif pname == "RotateLeft":
                        np_, ny_ = -24.0 + pitch_bias, 12.0
                    elif pname == "MoveRotateInRight":
                        np_, ny_ = -22.0 + pitch_bias, -42.0
                    elif pname == "MoveRotateInLeft":
                        np_, ny_ = -22.0 + pitch_bias, 42.0
                    elif pname == "OffsetRotateInRight":
                        np_, ny_ = -10.0 + pitch_bias, 12.0
                    elif pname == "OffsetRotateInLeft":
                        np_, ny_ = -10.0 + pitch_bias, -12.0
                elif sec == "AllPanConfig":
                    # 后.png / 后2.png: clean rear & rear-quarter low-angle views
                    if pname in ("OffsetRotateInRight", "OffsetRotateInLeft"):
                        np_, ny_, nr_ = -16.0 + pitch_bias, 0.0, 0.0
                    elif pname == "MoveRotateInRight":
                        np_, ny_, nr_ = -17.0 + pitch_bias, -165.0, 0.0
                    elif pname == "MoveRotateInLeft":
                        np_, ny_, nr_ = -17.0 + pitch_bias, 165.0, 0.0
                else:
                    if pname == "RotateRight":
                        np_, ny_ = st["pitch_side"] + pitch_bias, -st["yaw_side"]
                    elif pname == "RotateLeft":
                        np_, ny_ = st["pitch_side"] + pitch_bias, st["yaw_side"]
                    elif pname == "MoveRotateInRight":
                        np_, ny_ = st["pitch_side"] + pitch_bias, -st["yaw_orbit"]
                    elif pname == "MoveRotateInLeft":
                        np_, ny_ = st["pitch_side"] + pitch_bias, st["yaw_orbit"]
                    elif pname == "RotateTop":
                        np_, ny_ = st["pitch_front"] + pitch_bias, 0.0
                    elif pname == "RotateBottom":
                        np_, ny_ = st["pitch_bottom"] + pitch_bias, 180.0
                struct.pack_into("<3f", buf, off, float(np_), float(ny_), float(nr_))
                patched_rotators += 1
            elif pkind == "Vector" and sec == "TargetInterpConfig":
                if pname in ("BeginTargetOffsetTop", "EndTargetOffsetTop"):
                    tz = float(st.get("target_offset_z", -35.0))
                    struct.pack_into("<3f", buf, off, 0.0, 0.0, tz)
                    patched_rotators += 1
                elif pname in ("BeginTargetOffsetBottom", "EndTargetOffsetBottom"):
                    tz = float(st.get("target_offset_z", -35.0)) - 13.0
                    struct.pack_into("<3f", buf, off, 0.0, 0.0, tz)
                    patched_rotators += 1

        elif sec == "StageMoveConfig":
            st = st_stage
            if pkind == "float":
                nv = None
                if pname == "Distance":
                    nv = max(220.0, st["distance"] * dist_mult)
                elif pname == "InterpTime":
                    nv = max(3.5, st["interp_time"])
                elif pname == "MoveDistance":
                    nv = max(350.0, st["distance"] * 1.45)
                elif pname == "UpFocalLengthRate":
                    nv = st["focal_up"]
                elif pname == "MiddleFocalLengthRate":
                    nv = st["focal_mid"]
                elif pname == "Aperture":
                    nv = aperture_override if aperture_override > 0 else st["aperture"]
                if nv is not None:
                    struct.pack_into("<f", buf, off, float(nv))
                    patched_floats += 1
            elif pkind == "Vector":
                # Shift StageMove target height slightly according to pitch_front so low/high angles feel dramatic
                x, y, z = val
                if pname in ("TargetOffsetRtoL", "TargetOffsetLtoR"):
                    nz = max(-60.0, min(90.0, z + (st["pitch_front"] + pitch_bias) * 1.5))
                    struct.pack_into("<3f", buf, off, float(x), float(y), float(nz))
                    patched_rotators += 1

        elif sec == "RandomizeConfig":
            if pkind == "float" and pname.endswith("RandomTime"):
                is_fixed_normal = ("Normal" in pname and st_normal.get("fixed"))
                is_fixed_follow = ("Follow" in pname and st_follow.get("fixed"))
                t_val = 999.0 if (is_fixed_normal or is_fixed_follow) else float(cut_time)
                struct.pack_into("<f", buf, off, t_val)
                patched_floats += 1

        elif sec == "Root":
            if pkind == "float" and pname == "TargetTrackingTime":
                struct.pack_into("<f", buf, off, 0.25)
                patched_floats += 1

    return bytes(buf), {
        "slot_normal": s_normal_id,
        "slot_follow": s_follow_id,
        "slot_stage": s_stage_id,
        "patched_floats": patched_floats,
        "patched_rotators": patched_rotators,
        "cut_interval_sec": cut_time,
    }


def build_camera_master_pak(
    retail_template_dir: Path,
    mods_dir: Path,
    repak_exe: Path,
    photo_cfg: dict[str, Any],
    live_cfg: dict[str, Any],
    archive_old_dir: Path | None = None,
) -> dict[str, Any]:
    """Build ONE clean Pak V4 `~mods/01_Camera/zz_01_Camera_P.pak` + `.sig`."""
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

    sig_src: Path | None = None
    for cand in [out_sig, *cam_mods_dir.glob("*.sig"), *mods_dir.rglob("*.sig")]:
        if cand.exists() and cand.stat().st_size > 0:
            sig_src = cand
            break

    photo_ua_b = photo_ua.read_bytes()
    photo_ue_b = photo_ue.read_bytes()
    patched_photo_ue, photo_summary = patch_photo_mode_uexp(photo_ua_b, photo_ue_b, photo_cfg)

    cam_ua_b = cam_ua.read_bytes()
    cam_ue_b = cam_ue.read_bytes()
    patched_cam_ue, live_summary = patch_live_camera_uexp(cam_ua_b, cam_ue_b, live_cfg)

    stage_dir = retail_template_dir.parent / "_camera_stage"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    dst_s4u = stage_dir / "StarlitSeason" / "Content" / "Config" / "S4U"
    dst_s4u.mkdir(parents=True, exist_ok=True)

    (dst_s4u / "S4UPhotoModeConfig.uasset").write_bytes(photo_ua_b)
    (dst_s4u / "S4UPhotoModeConfig.uexp").write_bytes(patched_photo_ue)
    (dst_s4u / "S4UCameraConfig.uasset").write_bytes(cam_ua_b)
    (dst_s4u / "S4UCameraConfig.uexp").write_bytes(patched_cam_ue)

    # Include community-proven LowAngleCamera CharacterPartsHeightTable when low-angle slot is active
    low_tbl_dir = retail_template_dir.parent / "low_angle" / "StarlitSeason" / "Content" / "MD" / "CharacterModel"
    need_low_tbl = any(
        SLOT_ANGLE_STYLES.get(str(live_cfg.get(k, "")), {}).get("use_low_height_table")
        for k in ("slot_normal", "slot_follow", "slot_stage")
    )
    if need_low_tbl and (low_tbl_dir / "CharacterPartsHeightTable.uasset").exists():
        dst_md = stage_dir / "StarlitSeason" / "Content" / "MD" / "CharacterModel"
        dst_md.mkdir(parents=True, exist_ok=True)
        shutil.copy2(low_tbl_dir / "CharacterPartsHeightTable.uasset", dst_md / "CharacterPartsHeightTable.uasset")
        shutil.copy2(low_tbl_dir / "CharacterPartsHeightTable.uexp", dst_md / "CharacterPartsHeightTable.uexp")
        live_summary["low_height_table"] = True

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
        "photo_summary": photo_summary,
        "live_summary": live_summary,
        "archived_old": archived,
    }
