"""Route B real-game 720p/HD video capture & Slomo speed-normalization pipeline.

Supports:
  - Launching Starlit Season in 720p small-window fast-test mode, 1080p window, or Fullscreen HD
  - Sending live 1x / 2x / 3x TimeDilation commands to StarlitAutoCaptureMod (zero cmd popups)
  - Capturing the game window via ffmpeg (gdigrab + h264_nvenc with libx264 fallback)
  - Automatically normalizing 2x / 3x accelerated footage back to smooth 1.0x 60fps MP4
"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any


CAPTURE_PROFILES: dict[str, dict[str, Any]] = {
    "720p_window": {
        "label": "720p 小窗快测 (1280×720)",
        "args": ["-ResX=1280", "-ResY=720", "-WINDOWED"],
    },
    "1080p_window": {
        "label": "1080p 窗口 (1920×1080)",
        "args": ["-ResX=1920", "-ResY=1080", "-WINDOWED"],
    },
    "fullscreen_hd": {
        "label": "高画质全屏成品",
        "args": ["-FULLSCREEN"],
    },
}


def find_ffmpeg_exe() -> Path | None:
    """Locate ffmpeg.exe on PATH or standard install folder."""
    which = shutil.which("ffmpeg")
    if which:
        return Path(which)
    for cand in [
        Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
    ]:
        if cand.exists():
            return cand
    return None


def find_starlit_window_title() -> str | None:
    """Find the live Win32 window title of Starlit Season so gdigrab captures only the game window."""
    found: list[str] = []
    EnumWindows = ctypes.windll.user32.EnumWindows
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    GetWindowTextW = ctypes.windll.user32.GetWindowTextW
    GetWindowTextLengthW = ctypes.windll.user32.GetWindowTextLengthW
    IsWindowVisible = ctypes.windll.user32.IsWindowVisible

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not IsWindowVisible(hwnd):
            return True
        length = GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if title.strip().upper().startswith("THE IDOLM@STER STARLIT SEASON"):
            found.append(title)
        return True

    EnumWindows(EnumWindowsProc(_cb), 0)
    return found[0] if found else None


def set_runtime_speed(repo_root: Path, speed: float) -> Path:
    """Send desired TimeDilation (1.0 / 2.0 / 3.0) to StarlitAutoCaptureMod via runs/route_b_cmd.txt."""
    runs_dir = repo_root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    cmd_path = runs_dir / "route_b_cmd.txt"
    cmd_path.write_text(f"speed={speed:.2f}\ntimestamp={int(time.time())}\n", encoding="utf-8")
    return cmd_path


def launch_game_in_capture_profile(game_exe: Path, profile_key: str) -> subprocess.Popen[bytes]:
    """Launch StarlitSeason-Win64-Shipping.exe in 720p window, 1080p window, or fullscreen HD."""
    if not game_exe.exists():
        raise FileNotFoundError(f"Game executable not found: {game_exe}")
    prof = CAPTURE_PROFILES.get(profile_key, CAPTURE_PROFILES["720p_window"])
    cmd = [str(game_exe), *prof["args"]]
    return subprocess.Popen(cmd, cwd=str(game_exe.parent))


def capture_game_clip(
    repo_root: Path,
    live_duration_sec: float = 30.0,
    speed: float = 2.0,
    tag: str = "preview",
    ffmpeg_exe: Path | None = None,
) -> dict[str, Any]:
    """Capture the running Starlit Season window and normalize 2x/3x footage back to 1.0x 60fps MP4."""
    ff = ffmpeg_exe or find_ffmpeg_exe()
    if not ff or not ff.exists():
        raise FileNotFoundError("未找到 ffmpeg.exe，请确认已安装 ffmpeg。")

    win_title = find_starlit_window_title()
    if not win_title:
        raise RuntimeError("未检测到正在运行的星耀季节游戏窗口（请先点启动游戏并进入 S4U，不要最小化）。")

    speed = max(1.0, min(3.0, float(speed)))
    live_duration_sec = max(5.0, min(180.0, float(live_duration_sec)))
    wall_sec = max(3.0, live_duration_sec / speed)

    out_dir = repo_root / "runs" / "preview_clips"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_tag = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in tag) or "clip"
    out_mp4 = out_dir / f"{ts}_{safe_tag}_{speed:.0f}x_to_1x.mp4"

    # Set desired runtime speed via StarlitAutoCaptureMod
    set_runtime_speed(repo_root, speed)
    time.sleep(0.6)

    # Normalize accelerated PTS back to 1.0x smooth 60fps
    vf_chain = f"setpts={speed:.3f}*PTS,fps=60,pad=ceil(iw/2)*2:ceil(ih/2)*2"
    capture_fps = "60" if speed <= 2.0 else "60"

    def _run_ffmpeg(codec_args: list[str]) -> subprocess.CompletedProcess[str]:
        cmd = [
            str(ff),
            "-y",
            "-f", "gdigrab",
            "-framerate", capture_fps,
            "-t", f"{wall_sec:.2f}",
            "-i", f"title={win_title}",
            "-vf", vf_chain,
            *codec_args,
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(out_mp4),
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            stdout, stderr = proc.communicate(timeout=wall_sec + 30.0)
            return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise RuntimeError("ffmpeg 录制超时，已自动终止残留进程。")

    try:
        # Prefer NVIDIA NVENC GPU encoder (compatible with all ffmpeg builds), fallback to Windows MediaFoundation H.264 -> mpeg4
        encoder_chain = [
            ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "fast", "-b:v", "10M"]),
            ("h264_mf", ["-c:v", "h264_mf", "-b:v", "10M"]),
            ("mpeg4", ["-c:v", "mpeg4", "-q:v", "3"]),
        ]
        encoder_used = ""
        last_err = ""
        for enc_name, enc_args in encoder_chain:
            res = _run_ffmpeg(enc_args)
            if res.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size >= 1024:
                encoder_used = enc_name
                break
            last_err = (res.stderr or "")[-500:]
        if not encoder_used:
            raise RuntimeError(f"ffmpeg 录制失败:\n{last_err}")
    finally:
        # Always restore game back to 1.0x normal speed after clip capture!
        set_runtime_speed(repo_root, 1.0)

    return {
        "ok": True,
        "out_mp4": str(out_mp4),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
        "window_title": win_title,
        "speed": speed,
        "wall_sec": round(wall_sec, 1),
        "live_duration_sec": round(live_duration_sec, 1),
        "encoder": encoder_used,
    }
