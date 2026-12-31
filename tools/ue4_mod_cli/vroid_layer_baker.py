"""VRoid-style real PNG texture layer compositor for Starlit Season 35 idols.

Performs true vectorized HSV color remapping (preserving anime highlights, cel gradients,
and strand shading) on:
- Hair (`T_chr_chrXXXX_hair.png` + `T_chr_chrXXXX_hair_lut.png`)
- Iris (`T_chr_chrXXXX_face_eye.png`)
- Face UV islands (`T_chr_chrXXXX_face.png`: eyebrow / eyelash / skin tone)

Outputs real PNGs used BOTH for 100%-accurate live 3D Studio preview AND for UE4 cooking.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

# (target_hue_deg 0..360, sat_scale 0..2, val_scale 0..2.4)
HAIR_COLOR_PRESETS: dict[str, dict[str, Any]] = {
    "original": {"label": "原版发色", "enabled": False, "hue": 0.0, "sat": 1.0, "val": 1.0},
    "platinum_silver": {"label": "白金银发", "enabled": True, "hue": 225.0, "sat": 0.16, "val": 2.15},
    "honey_blonde": {"label": "蜜糖金发", "enabled": True, "hue": 42.0, "sat": 0.92, "val": 1.85},
    "sakura_pink": {"label": "樱花粉发", "enabled": True, "hue": 338.0, "sat": 0.72, "val": 1.85},
    "sky_blue": {"label": "晴空蓝发", "enabled": True, "hue": 205.0, "sat": 0.85, "val": 1.65},
    "lavender": {"label": "薰衣草紫", "enabled": True, "hue": 272.0, "sat": 0.65, "val": 1.70},
    "crimson_red": {"label": "绯红酒红", "enabled": True, "hue": 352.0, "sat": 1.25, "val": 1.35},
    "jet_black": {"label": "漆黑长直", "enabled": True, "hue": 230.0, "sat": 0.25, "val": 0.48},
}

EYE_COLOR_PRESETS: dict[str, dict[str, Any]] = {
    "original": {"label": "原版瞳色", "enabled": False, "hue": 0.0, "sat": 1.0, "val": 1.0},
    "ruby_red": {"label": "红宝石瞳", "enabled": True, "hue": 352.0, "sat": 1.15, "val": 1.05},
    "sapphire_blue": {"label": "深海蓝瞳", "enabled": True, "hue": 212.0, "sat": 1.12, "val": 1.05},
    "amber_gold": {"label": "琥珀金瞳", "enabled": True, "hue": 40.0, "sat": 1.18, "val": 1.12},
    "amethyst_purple": {"label": "紫水晶瞳", "enabled": True, "hue": 278.0, "sat": 1.08, "val": 1.05},
    "sakura_pink": {"label": "樱花粉瞳", "enabled": True, "hue": 334.0, "sat": 0.92, "val": 1.12},
    "emerald_green": {"label": "翡翠绿瞳", "enabled": True, "hue": 145.0, "sat": 1.10, "val": 1.05},
}

SKIN_TONE_PRESETS: dict[str, dict[str, Any]] = {
    "original": {"label": "原版肤色", "rgb": (1.0, 1.0, 1.0)},
    "porcelain": {"label": "冷白瓷肌", "rgb": (1.03, 1.01, 1.03)},
    "peach": {"label": "粉嫩桃肌", "rgb": (1.02, 0.97, 0.97)},
    "tanned": {"label": "健康小麦", "rgb": (0.90, 0.77, 0.68)},
}


def _rgb_to_hsv_np(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized RGB [0..1] -> HSV (H in [0..360), S in [0..1], V in [0..1])."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    delta = cmax - cmin

    h = np.zeros_like(cmax)
    mask = delta > 1e-6
    rm = mask & (cmax == r)
    gm = mask & (cmax == g)
    bm = mask & (cmax == b)
    h[rm] = (60.0 * (((g[rm] - b[rm]) / delta[rm]) % 6.0))
    h[gm] = (60.0 * (((b[gm] - r[gm]) / delta[gm]) + 2.0))
    h[bm] = (60.0 * (((r[bm] - g[bm]) / delta[bm]) + 4.0))

    s = np.where(cmax > 1e-6, delta / np.maximum(cmax, 1e-6), 0.0)
    return h, s, cmax


def _hsv_to_rgb_np(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Vectorized HSV (H in [0..360), S, V in [0..1]) -> RGB [0..1]."""
    h = np.mod(h, 360.0)
    c = v * s
    x = c * (1.0 - np.abs(np.mod(h / 60.0, 2.0) - 1.0))
    m = v - c

    z = np.zeros_like(h)
    hi = (h / 60.0).astype(np.int32) % 6
    r = np.choose(hi, [c, x, z, z, x, c]) + m
    g = np.choose(hi, [x, c, c, x, z, z]) + m
    b = np.choose(hi, [z, z, x, c, c, x]) + m
    return np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0)


def recolor_hsv_png(
    src_png: Path,
    out_png: Path,
    target_hue_deg: float,
    sat_scale: float = 1.0,
    val_scale: float = 1.0,
    preserve_white_highlights: bool = True,
) -> Path:
    """Remap an anime texture's hue/saturation/value while keeping white highlights crisp."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_png) as im:
        rgba = np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0

    rgb = rgba[..., :3]
    alpha = rgba[..., 3:4]
    h, s, v = _rgb_to_hsv_np(rgb)

    # Preserve bright low-saturation white sparkles (especially in iris/eye highlights)
    if preserve_white_highlights:
        color_weight = np.clip((s - 0.04) / 0.14, 0.0, 1.0) * np.clip((0.97 - v) / 0.12 + 0.35, 0.0, 1.0)
    else:
        color_weight = np.ones_like(s)

    # Normalize dark hair/brow luminance gently when lifting to bright colors (e.g. blonde/silver)
    new_v = np.clip(v * val_scale, 0.0, 0.98)
    if val_scale > 1.25:
        # Soft shoulder lift so dark brown hair turns clean pastel/silver instead of clipping flat
        new_v = np.clip(np.power(np.clip(v, 0.0, 1.0), 0.72) * (val_scale * 0.72), 0.0, 0.97)

    # Remap hue toward target while keeping subtle natural hue variation from original
    med_h = float(np.median(h[s > 0.08])) if np.any(s > 0.08) else 0.0
    h_offset = ((h - med_h + 180.0) % 360.0) - 180.0
    new_h = np.mod(target_hue_deg + h_offset * 0.25, 360.0)

    # If target sat_scale is very low (e.g. silver/white), pull saturation down cleanly
    base_s = np.maximum(s, 0.42) if sat_scale >= 0.4 else s
    new_s = np.clip(base_s * sat_scale, 0.0, 0.95)

    recolored = _hsv_to_rgb_np(new_h, new_s, new_v)
    w3 = color_weight[..., None]
    final_rgb = rgb * (1.0 - w3) + recolored * w3

    out_arr = np.clip(np.concatenate([final_rgb, alpha], axis=-1) * 255.0, 0.0, 255.0).astype(np.uint8)
    Image.fromarray(out_arr, mode="RGBA").save(out_png, "PNG")
    return out_png


def recolor_face_eyebrow_png(
    src_face_png: Path,
    out_face_png: Path,
    target_hue_deg: float,
    sat_scale: float = 0.85,
    val_scale: float = 1.25,
    eyelash_darkness: float = 1.0,
) -> Path:
    """Recolor ONLY the eyebrow island (top strip y=0..10% x=34%..85%) and optional eyelash darkening
    on Starlit Season's standard 1024x1024 `T_chr_chrXXXX_face.png` without touching skin or mouth."""
    out_face_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_face_png) as im:
        rgba = np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0

    H, W = rgba.shape[:2]
    # Eyebrow UV island in Starlit Season face atlas: y in [0, 0.095*H], x in [0.34*W, 0.86*W]
    y0, y1 = 0, int(H * 0.095)
    x0, x1 = int(W * 0.34), int(W * 0.86)
    roi = rgba[y0:y1, x0:x1, :3]
    h, s, v = _rgb_to_hsv_np(roi)
    # Only recolor the colored brow arc (ignore near-black background around the brow)
    brow_mask = (v > 0.14) & (s > 0.08)
    if np.any(brow_mask):
        new_h = np.full_like(h, target_hue_deg)
        new_s = np.clip(np.maximum(s, 0.35) * sat_scale, 0.0, 0.92)
        new_v = np.clip(v * val_scale, 0.08, 0.95)
        rec = _hsv_to_rgb_np(new_h, new_s, new_v)
        m3 = brow_mask[..., None]
        rgba[y0:y1, x0:x1, :3] = np.where(m3, rec, roi)

    # Eyelash / eyeline island: y in [0.17*H, 0.24*H], x in [0.55*W, 0.86*W]
    if abs(eyelash_darkness - 1.0) > 0.02:
        ey0, ey1 = int(H * 0.17), int(H * 0.24)
        ex0, ex1 = int(W * 0.55), int(W * 0.86)
        rgba[ey0:ey1, ex0:ex1, :3] = np.clip(rgba[ey0:ey1, ex0:ex1, :3] * eyelash_darkness, 0.0, 1.0)

    out_arr = np.clip(rgba * 255.0, 0.0, 255.0).astype(np.uint8)
    Image.fromarray(out_arr, mode="RGBA").save(out_face_png, "PNG")
    return out_face_png
