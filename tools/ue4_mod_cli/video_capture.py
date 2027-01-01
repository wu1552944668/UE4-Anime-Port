"""Route B real-game 720p/HD video capture & Slomo speed-normalization pipeline.

Upgraded architecture (zero gdigrab white-box occlusion, zero GraphicSetting.sav hacking):
  1. Uses UE4SS `StarlitAutoCaptureMod` in-engine `UGameUserSettings` to switch seamlessly
     between `1280x720` Windowed, `1920x1080` Windowed, and Fullscreen HD without touching saves.
  2. Uses Windows 10/11 native `Windows.Graphics.Capture` (`windows_capture`) DX11 SwapChain
     single-window capture piped directly to `ffmpeg` (`h264_nvenc` / `h264_mf`) — captures
     100% clean frames with ZERO white boxes even when the game window is behind a browser/IDE!
  3. Supports live `1x / 2x / 3x` UE4 `WorldSettings.TimeDilation` acceleration and automatically
     normalizes timestamps back to smooth `1.0x` 60fps MP4.
"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


CAPTURE_PROFILES: dict[str, dict[str, Any]] = {
    "720p_window": {
        "label": "720p 小窗快测 (1280×720 · 后台防遮挡)",
        "res": (1280, 720),
        "fullscreen_mode": 2,
        "args": ["-ResX=1280", "-ResY=720", "-WINDOWED"],
    },
    "1080p_window": {
        "label": "1080p 窗口 (1920×1080 · 后台防遮挡)",
        "res": (1920, 1080),
        "fullscreen_mode": 2,
        "args": ["-ResX=1920", "-ResY=1080", "-WINDOWED"],
    },
    "fullscreen_hd": {
        "label": "高画质全屏成品 (原分辨率 · 1x推荐)",
        "res": (0, 0),
        "fullscreen_mode": 0,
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
    """Find the exact live Win32 window title of Starlit Season."""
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


def write_runtime_command(
    repo_root: Path,
    speed: float = 1.0,
    res: tuple[int, int] | None = None,
    fullscreen_mode: int | None = None,
    auto_s4u: bool = False,
    s4u_song: str = "",
    s4u_stage: str = "",
    s4u_idols: list[str] | None = None,
) -> Path:
    """Write pure-text command file polled by UE4SS StarlitAutoCaptureMod (zero shell popups)."""
    runs_dir = repo_root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    cmd_path = runs_dir / "route_b_cmd.txt"
    lines = [
        f"speed={speed:.2f}",
        f"timestamp={int(time.time() * 1000)}",
    ]
    if res and res[0] > 0 and res[1] > 0:
        lines.append(f"res={res[0]}x{res[1]}")
    if fullscreen_mode is not None:
        lines.append(f"fsmode={fullscreen_mode}")
    if auto_s4u:
        lines.append("autos4u=1")
    if s4u_song:
        lines.append(f"s4u_song={s4u_song.strip()}")
    if s4u_stage:
        lines.append(f"s4u_stage={s4u_stage.strip()}")
    if s4u_idols:
        cleaned = [c.strip() for c in s4u_idols if c and c.strip()]
        if cleaned:
            lines.append("s4u_idols=" + ",".join(cleaned))
    cmd_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cmd_path


def set_runtime_speed(repo_root: Path, speed: float) -> Path:
    return write_runtime_command(repo_root, speed=speed)


def launch_game_in_capture_profile(
    game_exe: Path,
    profile_key: str,
    repo_root: Path | None = None,
    auto_s4u: bool = False,
) -> subprocess.Popen[bytes]:
    """Pre-configure UE4SS in-engine resolution & launch StarlitSeason-Win64-Shipping.exe."""
    if not game_exe.exists():
        raise FileNotFoundError(f"Game executable not found: {game_exe}")
    prof = CAPTURE_PROFILES.get(profile_key, CAPTURE_PROFILES["720p_window"])
    if repo_root is not None:
        write_runtime_command(
            repo_root,
            speed=1.0,
            res=prof["res"],
            fullscreen_mode=prof["fullscreen_mode"],
            auto_s4u=False,
        )
    cmd = [str(game_exe), *prof["args"]]
    return subprocess.Popen(cmd, cwd=str(game_exe.parent))


def auto_navigate_to_s4u_live(win_title: str, start_live: bool = True) -> bool:
    """Automatically navigate Title ('PRESS ANY BUTTON') -> TOP MENU -> STAGE FOR YOU! -> E (LIVE),
    then immediately restore the user's previous foreground window so recording continues unobtrusively!
    """
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, win_title)
    if not hwnd:
        return False

    prev_fg = user32.GetForegroundWindow()
    VK_MENU = 0x12
    KEYEVENTF_SCANCODE = 0x0008
    KEYEVENTF_KEYUP = 0x0002

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_uint),
            ("time", ctypes.c_uint),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        _fields_ = [("type", ctypes.c_uint), ("ii", _I)]

    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

    def _focus() -> None:
        if user32.GetForegroundWindow() == hwnd:
            return
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.12)

    def _click_only(rx: float, ry: float, double: bool = False) -> None:
        """Click directly on the topmost window at normalized coordinates WITHOUT pressing Alt!"""
        rc = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rc))
        old_pt = (ctypes.c_long * 2)()
        user32.GetCursorPos(ctypes.byref(old_pt))
        tx = int(rc.l + (rc.r - rc.l) * rx)
        ty = int(rc.t + (rc.b - rc.t) * ry)
        user32.SetCursorPos(tx, ty)
        time.sleep(0.08)
        for _ in range(2 if double else 1):
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            time.sleep(0.06)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            time.sleep(0.14)
        user32.SetCursorPos(old_pt[0], old_pt[1])

    # Temporarily keep 720p window topmost during the 4-click sequence so clicks never miss,
    # and NEVER press Alt inside S4U (where Alt opens Unit Name dialog!).
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_SHOWWINDOW = 0x0040
    user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    try:
        # 1. Title Screen: focus once + click PRESS ANY BUTTON
        _focus()
        _click_only(0.50, 0.55)
        time.sleep(4.0)

        # 2. TOP MENU: double-click directly on 'STAGE FOR YOU!' (rx=0.23, ry=0.485)
        _click_only(0.23, 0.485, double=True)
        time.sleep(8.5)

        if start_live:
            # 3. Inside S4U: click cyan '[E] LIVE >>' circle (rx=0.095, ry=0.695) - NO Alt key!
            _click_only(0.095, 0.695, double=True)
            time.sleep(2.8)
            # 4. On LIVE confirm screen: click bottom-left '[E] START >>' (rx=0.090, ry=0.860)
            _click_only(0.090, 0.860, double=True)
    finally:
        # Drop topmost and restore user's previous active window immediately!
        user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        if prev_fg and prev_fg != hwnd:
            user32.keybd_event(VK_MENU, 0, 0, 0)
            user32.SetForegroundWindow(prev_fg)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    return True


def capture_game_clip(
    repo_root: Path,
    live_duration_sec: float = 30.0,
    speed: float = 2.0,
    tag: str = "preview",
    ffmpeg_exe: Path | None = None,
) -> dict[str, Any]:
    """Capture Starlit Season via DX11 Windows.Graphics.Capture (occlusion-proof!) into 60fps MP4."""
    import windows_capture  # type: ignore

    ff = ffmpeg_exe or find_ffmpeg_exe()
    if not ff or not ff.exists():
        raise FileNotFoundError("未找到 ffmpeg.exe，请确认已安装 ffmpeg。")

    win_title = find_starlit_window_title()
    if not win_title:
        raise RuntimeError("未检测到正在运行的星耀季节游戏窗口（请勿最小化窗口；放在其他窗口后面可以被正常捕获）。")

    speed = max(1.0, min(3.0, float(speed)))
    live_duration_sec = max(4.0, min(180.0, float(live_duration_sec)))
    wall_sec = max(2.5, live_duration_sec / speed)

    out_dir = repo_root / "tmp" / "preview_clips"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    safe_tag = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in tag) or "clip"
    out_mp4 = out_dir / f"{ts}_{safe_tag}_{speed:.0f}x_to_1x.mp4"

    set_runtime_speed(repo_root, speed)
    time.sleep(0.5)

    # Probe preferred hardware H.264 encoder once
    encoder_used = "h264_mf"
    enc_args = ["-c:v", "h264_mf", "-b:v", "12M"]
    probe = subprocess.run(
        [str(ff), "-hide_banner", "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.1", "-c:v", "h264_nvenc", "-f", "null", "-"],
        capture_output=True,
        timeout=10,
    )
    if probe.returncode == 0:
        encoder_used = "h264_nvenc"
        enc_args = ["-c:v", "h264_nvenc", "-preset", "fast", "-b:v", "12M"]

    ff_proc: subprocess.Popen[bytes] | None = None
    frame_count = 0
    captured_wh = (0, 0)
    t_start = 0.0
    lock = threading.Lock()

    cap = windows_capture.WindowsCapture(
        cursor_capture=False,
        draw_border=False,
        window_name=win_title,
    )

    @cap.event
    def on_frame_arrived(frame: Any, control: Any) -> None:
        nonlocal ff_proc, frame_count, captured_wh, t_start
        now = time.time()
        with lock:
            if t_start == 0.0:
                t_start = now
            if now - t_start >= wall_sec:
                control.stop()
                return

            w, h = int(frame.width), int(frame.height)
            if ff_proc is None:
                # Auto-crop Windows titlebar & thin frame borders for pure 16:9 borderless MV output
                crop_x, crop_y, crop_w, crop_h = 0, 0, (w // 2) * 2, (h // 2) * 2
                try:
                    u32 = ctypes.windll.user32
                    hwnd_cap = u32.FindWindowW(None, win_title)
                    if hwnd_cap:
                        class _RECT(ctypes.Structure):
                            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
                        class _PT(ctypes.Structure):
                            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
                        wrc = _RECT()
                        crc = _RECT()
                        pt0 = _PT(0, 0)
                        if u32.GetWindowRect(hwnd_cap, ctypes.byref(wrc)) and u32.GetClientRect(hwnd_cap, ctypes.byref(crc)) and u32.ClientToScreen(hwnd_cap, ctypes.byref(pt0)):
                            dx = max(0, int(pt0.x - wrc.l))
                            dy = max(0, int(pt0.y - wrc.t))
                            cw = ((int(crc.r - crc.l)) // 2) * 2
                            ch = ((int(crc.b - crc.t)) // 2) * 2
                            if cw >= 320 and ch >= 240 and dx + cw <= w and dy + ch <= h:
                                crop_x, crop_y, crop_w, crop_h = dx, dy, cw, ch
                except Exception:
                    pass
                captured_wh = (crop_w, crop_h)
                in_fps = int(round(60.0 / max(1.0, speed))) if speed < 1.0 else 60
                # Input arrives at ~60fps wall-clock; scaling PTS by `speed` stretches a 2x/3x clip back to 1.0x!
                vf_chain = f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y},setpts={speed:.3f}*PTS,fps=60"
                cmd = [
                    str(ff),
                    "-y",
                    "-f", "rawvideo",
                    "-pix_fmt", "bgra",
                    "-s", f"{w}x{h}",
                    "-framerate", str(in_fps),
                    "-i", "pipe:0",
                    "-vf", vf_chain,
                    *enc_args,
                    "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart",
                    str(out_mp4),
                ]
                ff_proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

            if ff_proc and ff_proc.stdin:
                try:
                    import numpy as np  # type: ignore

                    raw_buf = np.ascontiguousarray(frame.frame_buffer).tobytes()
                    ff_proc.stdin.write(raw_buf)
                    frame_count += 1
                except Exception:
                    control.stop()

    @cap.event
    def on_closed() -> None:
        pass

    try:
        cap.start()
        if ff_proc is not None:
            try:
                if ff_proc.stdin:
                    ff_proc.stdin.close()
                ff_proc.wait(timeout=20.0)
            except subprocess.TimeoutExpired:
                ff_proc.kill()
                ff_proc.wait()
    finally:
        if ff_proc is not None and ff_proc.poll() is None:
            ff_proc.kill()
            ff_proc.wait()
        set_runtime_speed(repo_root, 1.0)

    if not out_mp4.exists() or out_mp4.stat().st_size < 1024:
        raise RuntimeError(f"DX11 窗口捕获未生成有效视频（共捕获 {frame_count} 帧）。")

    return {
        "ok": True,
        "out_mp4": str(out_mp4),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
        "window_title": win_title,
        "resolution": f"{captured_wh[0]}x{captured_wh[1]}",
        "frames": frame_count,
        "speed": speed,
        "wall_sec": round(wall_sec, 1),
        "live_duration_sec": round(live_duration_sec, 1),
        "encoder": encoder_used,
    }
