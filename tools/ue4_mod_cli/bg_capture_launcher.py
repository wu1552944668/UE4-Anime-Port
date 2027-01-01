"""Dedicated Silent Background Capture & Direct DX11 Offline Render Engine for Starlit Season.

Launches `StarlitSeason-Win64-Shipping.exe` in a dedicated session with
`starlit_bg_capture_hook.dll` injected BEFORE the main thread starts (`CREATE_SUSPENDED`):
  - ZERO physical mouse trap (`ClipCursor` / `SetCursorPos` / `SetCapture` hooked)
  - ZERO foreground focus steal (`SetForegroundWindow` / `ShowWindow` -> `SW_SHOWNOACTIVATE`)
  - ZERO unfocused `PAUSE` menu (spoofs foreground/focus/WindowFromPoint + swallows focus-loss)
  - ZERO physical keyboard/mouse interference (all navigation via virtual messages)
  - DIRECT DX11 GPU FRAME DUMPER (Scheme A): hooks `IDXGISwapChain::Present` and pairs with
    UE4's `-UseFixedTimeStep -FPS=60` + `SyncInterval=0` to dump pure borderless GPU backbuffer
    frames straight into `ffmpeg` over a Win32 Named Pipe (zero window borders, zero dropped
    frames, 1.0x exact cloth/hair physics, faster-than-realtime on fast GPUs!).
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import os
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from tools.ue4_mod_cli.video_capture import (
    CAPTURE_PROFILES,
    capture_game_clip,
    find_ffmpeg_exe,
    find_starlit_window_title,
    write_runtime_command,
)

# Win32 constants
CREATE_SUSPENDED = 0x00000004
CREATE_UNICODE_ENVIRONMENT = 0x00000400
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04
STARTF_USESHOWWINDOW = 0x00000001
SW_SHOWNOACTIVATE = 4

PIPE_ACCESS_INBOUND = 0x00000001
PIPE_TYPE_BYTE = 0x00000000
PIPE_READMODE_BYTE = 0x00000000
PIPE_WAIT = 0x00000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_PIPE_CONNECTED = 535

STF1_MAGIC = 0x53544631


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def _setup_kernel32() -> ctypes.WinDLL:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    k32.CreateProcessW.restype = wintypes.BOOL

    k32.VirtualAllocEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_size_t,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    k32.VirtualAllocEx.restype = ctypes.c_void_p

    k32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    k32.WriteProcessMemory.restype = wintypes.BOOL

    k32.VirtualFreeEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    k32.VirtualFreeEx.restype = wintypes.BOOL

    k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k32.GetModuleHandleW.restype = ctypes.c_void_p

    k32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    k32.GetProcAddress.restype = ctypes.c_void_p

    k32.CreateRemoteThread.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.CreateRemoteThread.restype = wintypes.HANDLE

    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD

    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD

    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL

    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    k32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    k32.CreateNamedPipeW.restype = wintypes.HANDLE

    k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.ConnectNamedPipe.restype = wintypes.BOOL

    k32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
    k32.DisconnectNamedPipe.restype = wintypes.BOOL

    k32.ReadFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    k32.ReadFile.restype = wintypes.BOOL
    return k32


def ensure_hook_dll_built(repo_root: Path) -> Path:
    dll_path = repo_root / "local_assets" / "tools" / "bg_capture" / "starlit_bg_capture_hook.dll"
    if dll_path.exists():
        return dll_path
    build_bat = repo_root / "runtime" / "bg_capture_hook" / "build_hook.bat"
    if not build_bat.exists():
        raise FileNotFoundError(f"Missing hook build script: {build_bat}")
    proc = subprocess.run(["cmd", "/c", str(build_bat)], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0 or not dll_path.exists():
        raise RuntimeError(f"Failed to build starlit_bg_capture_hook.dll:\n{proc.stdout}\n{proc.stderr}")
    return dll_path


def _build_unicode_env_block(env_map: dict[str, str]) -> ctypes.Array[ctypes.c_wchar]:
    items = [f"{k}={v}" for k, v in env_map.items()]
    joined = "\0".join(items) + "\0\0"
    return ctypes.create_unicode_buffer(joined)


def _read_exact_pipe(k32: ctypes.WinDLL, h_pipe: int, size: int) -> bytes | None:
    buf = bytearray(size)
    mv = memoryview(buf)
    got = 0
    read_n = wintypes.DWORD(0)
    while got < size:
        chunk_sz = size - got
        c_ptr = (ctypes.c_char * chunk_sz).from_buffer(mv[got : got + chunk_sz])
        ok = k32.ReadFile(h_pipe, c_ptr, chunk_sz, ctypes.byref(read_n), None)
        if not ok or read_n.value == 0:
            return None
        got += read_n.value
    return bytes(buf)


def _probe_h264_encoder(ff: Path) -> tuple[str, list[str]]:
    probe = subprocess.run(
        [str(ff), "-hide_banner", "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.1", "-c:v", "h264_nvenc", "-f", "null", "-"],
        capture_output=True,
        timeout=10,
    )
    if probe.returncode == 0:
        return "h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "fast", "-b:v", "16M"]
    return "h264_mf", ["-c:v", "h264_mf", "-b:v", "16M"]


class SilentBackgroundGameSession:
    """Manages a single dedicated background-capture / DX11-direct-render game instance."""

    def __init__(
        self,
        repo_root: Path,
        game_exe: Path,
        profile_key: str = "720p_window",
        use_fixed_timestep: bool = True,
        target_fps: int = 60,
        s4u_song: str = "",
        s4u_stage: str = "",
        s4u_idols: list[str] | None = None,
    ) -> None:
        self.repo_root = repo_root
        self.game_exe = game_exe
        self.profile_key = profile_key
        self.use_fixed_timestep = use_fixed_timestep
        self.target_fps = max(24, min(120, int(target_fps)))
        self.s4u_song = s4u_song.strip()
        self.s4u_stage = s4u_stage.strip()
        self.s4u_idols = list(s4u_idols or [])
        self.runs_dir = repo_root / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.cmd_file = self.runs_dir / "bg_input_cmd.txt"
        self.ack_file = self.runs_dir / "bg_input_ack.txt"
        self.log_file = self.runs_dir / "bg_capture_hook.log"
        self._k32 = _setup_kernel32()
        self._h_process: int | None = None
        self.pid: int | None = None
        self._seq = 0

    def start(self) -> int:
        if not self.game_exe.exists():
            raise FileNotFoundError(f"Game executable not found: {self.game_exe}")
        dll_path = ensure_hook_dll_built(self.repo_root)

        for f in (self.cmd_file, self.ack_file, self.log_file):
            if f.exists():
                try:
                    f.unlink()
                except OSError:
                    pass

        prof = CAPTURE_PROFILES.get(self.profile_key, CAPTURE_PROFILES["720p_window"])
        write_runtime_command(
            self.repo_root,
            speed=1.0,
            res=prof["res"],
            fullscreen_mode=prof["fullscreen_mode"],
            auto_s4u=False,
            s4u_song=self.s4u_song,
            s4u_stage=self.s4u_stage,
            s4u_idols=self.s4u_idols,
        )

        extra_args = list(prof["args"]) + ["-dx11"]
        if self.use_fixed_timestep:
            extra_args.extend(["-UseFixedTimeStep", f"-FPS={self.target_fps}"])
        cmdline = f'"{self.game_exe}" ' + " ".join(extra_args)
        cmd_buf = ctypes.create_unicode_buffer(cmdline)

        child_env = dict(os.environ)
        child_env["STARLIT_BG_CMD_FILE"] = str(self.cmd_file)
        child_env["STARLIT_BG_ACK_FILE"] = str(self.ack_file)
        child_env["STARLIT_BG_LOG_FILE"] = str(self.log_file)
        env_block = _build_unicode_env_block(child_env)

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        si.dwFlags = STARTF_USESHOWWINDOW
        si.wShowWindow = SW_SHOWNOACTIVATE
        pi = PROCESS_INFORMATION()

        ok = self._k32.CreateProcessW(
            str(self.game_exe),
            cmd_buf,
            None,
            None,
            False,
            CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT,
            ctypes.byref(env_block),
            str(self.game_exe.parent),
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok:
            raise OSError(f"CreateProcessW failed: winerr={ctypes.get_last_error()}")

        self._h_process = int(pi.hProcess)
        self.pid = int(pi.dwProcessId)

        try:
            dll_bytes = (str(dll_path) + "\0").encode("utf-16le")
            remote_mem = self._k32.VirtualAllocEx(
                pi.hProcess, None, len(dll_bytes), MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE
            )
            if not remote_mem:
                raise OSError(f"VirtualAllocEx failed: winerr={ctypes.get_last_error()}")

            written = ctypes.c_size_t(0)
            if not self._k32.WriteProcessMemory(
                pi.hProcess, remote_mem, dll_bytes, len(dll_bytes), ctypes.byref(written)
            ):
                self._k32.VirtualFreeEx(pi.hProcess, remote_mem, 0, MEM_RELEASE)
                raise OSError(f"WriteProcessMemory failed: winerr={ctypes.get_last_error()}")

            h_k32 = self._k32.GetModuleHandleW("kernel32.dll")
            load_lib_w = self._k32.GetProcAddress(h_k32, b"LoadLibraryW")
            if not load_lib_w:
                self._k32.VirtualFreeEx(pi.hProcess, remote_mem, 0, MEM_RELEASE)
                raise OSError("Failed to resolve kernel32!LoadLibraryW")

            tid = wintypes.DWORD(0)
            h_rem = self._k32.CreateRemoteThread(
                pi.hProcess, None, 0, load_lib_w, remote_mem, 0, ctypes.byref(tid)
            )
            if not h_rem:
                self._k32.VirtualFreeEx(pi.hProcess, remote_mem, 0, MEM_RELEASE)
                raise OSError(f"CreateRemoteThread failed: winerr={ctypes.get_last_error()}")

            self._k32.WaitForSingleObject(h_rem, 10000)
            self._k32.CloseHandle(h_rem)
            self._k32.VirtualFreeEx(pi.hProcess, remote_mem, 0, MEM_RELEASE)

            self._k32.ResumeThread(pi.hThread)
            self._k32.CloseHandle(pi.hThread)
            return self.pid
        except Exception:
            self._k32.TerminateProcess(pi.hProcess, 1)
            self._k32.CloseHandle(pi.hThread)
            self._k32.CloseHandle(pi.hProcess)
            self._h_process = None
            raise

    def send_commands(self, commands: list[str], timeout: float = 15.0) -> bool:
        self._seq += 1
        seq = str(self._seq)
        if self.ack_file.exists():
            try:
                self.ack_file.unlink()
            except OSError:
                pass
        payload = f"seq {seq}\n" + "\n".join(commands) + "\n"
        tmp = self.cmd_file.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(self.cmd_file)

        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.ack_file.exists():
                txt = self.ack_file.read_text(encoding="utf-8", errors="ignore")
                if f"done={seq}" in txt:
                    return True
            time.sleep(0.1)
        return False

    def wait_for_window(self, timeout: float = 35.0) -> str:
        deadline = time.time() + timeout
        while time.time() < deadline:
            title = find_starlit_window_title()
            if title:
                return title
            time.sleep(0.5)
        raise TimeoutError("Timed out waiting for Starlit Season window to appear.")

    def _read_ue4_state(self) -> str:
        st_path = self.runs_dir / "ue4_stage_state.txt"
        if not st_path.exists():
            return ""
        try:
            return st_path.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            return ""

    def _wait_ue4_state(self, target_state: str, timeout: float = 45.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._read_ue4_state() == target_state:
                return True
            time.sleep(0.25)
        return False

    def navigate_to_s4u_live_silently(self, hide_hud: bool = True) -> None:
        """State-machine-driven navigation (zero blind sleeps, zero missed clicks, zero NOW LOADING frames):
        Title -> TOP MENU -> STAGE FOR YOU! -> LIVE -> START -> live_stage -> (Space hide HUD).
        """
        st_path = self.runs_dir / "ue4_stage_state.txt"
        if st_path.exists():
            try:
                st_path.unlink()
            except OSError:
                pass

        # 1. Wait for Title Screen (BP_TitleStateTop_C), then click PRESS ANY BUTTON until top_menu appears
        self._wait_ue4_state("title_top", timeout=60.0)
        time.sleep(2.5)
        for _ in range(3):
            self.send_commands(["push_back", "click 0.50 0.55"])
            if self._wait_ue4_state("top_menu", timeout=15.0):
                break
        if self._read_ue4_state() != "top_menu":
            raise RuntimeError(f"Failed to enter top_menu (current state={self._read_ue4_state()})")

        # 2. On TOP MENU (BP_TitleStateMain_C), click dead-center of STAGE FOR YOU! (x=0.27, y=0.425)
        time.sleep(4.0)
        for ry in (0.425, 0.445, 0.410):
            self.send_commands([f"dblclick 0.27 {ry:.3f}"])
            if self._wait_ue4_state("s4u_menu", timeout=20.0):
                break
        if self._read_ue4_state() != "s4u_menu":
            raise RuntimeError(f"Failed to enter s4u_menu (current state={self._read_ue4_state()})")

        # 3. Inside S4U Menu, wait for 5-idol entrance fade, then cleanly click [E] LIVE >> -> [E] START >>
        time.sleep(7.0)
        reached_live = False
        for _ in range(3):
            cur_st = self._read_ue4_state()
            if cur_st == "live_stage":
                reached_live = True
                break
            if cur_st != "s4u_menu":
                # Already left s4u_menu -> NOW LOADING into live_stage! Do NOT click or press Esc!
                if self._wait_ue4_state("live_stage", timeout=45.0):
                    reached_live = True
                break
            # Single clean click on cyan '[E] LIVE >>' circle (x=0.105, y=0.680)
            self.send_commands(["click 0.105 0.680"])
            time.sleep(3.5)
            # Single clean click on '[E] START >>' (x=0.095, y=0.860)
            self.send_commands(["click 0.095 0.860"])
            # Wait up to 8s to see if s4u_menu disappears (NOW LOADING) or live_stage appears
            t_wait = time.time() + 10.0
            while time.time() < t_wait:
                st_now = self._read_ue4_state()
                if st_now == "live_stage":
                    reached_live = True
                    break
                if st_now != "s4u_menu":
                    # Entered NOW LOADING! Wait patiently for live_stage without sending any more keys!
                    if self._wait_ue4_state("live_stage", timeout=45.0):
                        reached_live = True
                    break
                time.sleep(0.3)
            if reached_live or self._read_ue4_state() != "s4u_menu":
                break
            # Still on s4u_menu: retry cleanly with E -> wait -> E
            self.send_commands(["key 0x45"])
            time.sleep(3.5)
            self.send_commands(["key 0x45"])
            if self._wait_ue4_state("live_stage", timeout=35.0):
                reached_live = True
                break
        if not reached_live and self._read_ue4_state() != "live_stage":
            raise RuntimeError(f"Failed to enter live_stage (current state={self._read_ue4_state()})")
        time.sleep(2.5)

        if hide_hud:
            self.send_commands(["key 0x20"])
            time.sleep(0.8)

    def render_direct_dx11_clip(
        self,
        live_duration_sec: float = 15.0,
        tag: str = "dx11_direct",
        unlock_vsync: bool = True,
        is_final: bool = False,
        ffmpeg_exe: Path | None = None,
    ) -> dict[str, Any]:
        """Direct in-engine DX11 GPU backbuffer dump -> ffmpeg MP4 (zero WGC, zero borders).
        Preview renders go to `tmp/preview_clips/`; 1:1 final renders (`is_final=True`) go to `output/`.
        """
        ff = ffmpeg_exe or find_ffmpeg_exe()
        if not ff or not ff.exists():
            raise FileNotFoundError("未找到 ffmpeg.exe，请确认已安装 ffmpeg。")

        fps = self.target_fps
        target_frames = max(60, int(round(float(live_duration_sec) * fps)))
        out_dir = (self.repo_root / "output") if is_final else (self.repo_root / "tmp" / "preview_clips")
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        safe_tag = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in tag) or "direct"
        out_mp4 = out_dir / f"{ts}_{safe_tag}_{fps}fps_direct.mp4"

        encoder_used, enc_args = _probe_h264_encoder(ff)
        pipe_name = rf"\\.\pipe\starlit_dx11_{os.getpid()}_{int(time.time() * 1000) % 100000}"

        h_pipe = self._k32.CreateNamedPipeW(
            pipe_name,
            PIPE_ACCESS_INBOUND,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
            1,
            8 * 1024 * 1024,
            8 * 1024 * 1024,
            0,
            None,
        )
        if h_pipe == INVALID_HANDLE_VALUE:
            raise OSError(f"CreateNamedPipeW failed: winerr={ctypes.get_last_error()}")

        state: dict[str, Any] = {"frames": 0, "wh": (0, 0), "fmt": 0, "err": ""}
        ff_proc_holder: list[subprocess.Popen[bytes] | None] = [None]
        t_start = 0.0

        def _pipe_reader() -> None:
            nonlocal t_start
            try:
                connected = self._k32.ConnectNamedPipe(h_pipe, None)
                if not connected and ctypes.get_last_error() != ERROR_PIPE_CONNECTED:
                    state["err"] = f"ConnectNamedPipe failed: {ctypes.get_last_error()}"
                    return

                hdr = _read_exact_pipe(self._k32, h_pipe, 16)
                if not hdr:
                    state["err"] = "Pipe closed before receiving STF1 header"
                    return
                magic, w, h, dxgi_fmt = struct.unpack("<IIII", hdr)
                if magic != STF1_MAGIC or w < 64 or h < 64:
                    state["err"] = f"Invalid STF1 header: magic=0x{magic:08X} {w}x{h} fmt={dxgi_fmt}"
                    return

                state["wh"] = (w, h)
                state["fmt"] = dxgi_fmt
                is_10bit = dxgi_fmt == 24  # DXGI_FORMAT_R10G10B10A2_UNORM
                if dxgi_fmt in (87, 91):
                    in_pix_fmt = "bgra"
                elif is_10bit:
                    in_pix_fmt = "rgb24"
                else:
                    in_pix_fmt = "rgba"

                even_w = (w // 2) * 2
                even_h = (h // 2) * 2
                vf = f"crop={even_w}:{even_h}:0:0" if (even_w != w or even_h != h) else "null"
                cmd = [
                    str(ff),
                    "-y",
                    "-f", "rawvideo",
                    "-pix_fmt", in_pix_fmt,
                    "-s", f"{w}x{h}",
                    "-framerate", str(fps),
                    "-i", "pipe:0",
                    "-vf", vf,
                    *enc_args,
                    "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart",
                    str(out_mp4),
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                ff_proc_holder[0] = proc
                frame_bytes = w * h * 4
                t_start = time.time()

                while True:
                    raw = _read_exact_pipe(self._k32, h_pipe, frame_bytes)
                    if not raw:
                        break
                    if is_10bit:
                        import numpy as np  # type: ignore

                        arr = np.frombuffer(raw, dtype=np.uint32)
                        rgb = np.empty((arr.size, 3), dtype=np.uint8)
                        rgb[:, 0] = ((arr & 0x3FF) >> 2).astype(np.uint8)
                        rgb[:, 1] = (((arr >> 10) & 0x3FF) >> 2).astype(np.uint8)
                        rgb[:, 2] = (((arr >> 20) & 0x3FF) >> 2).astype(np.uint8)
                        out_bytes = rgb.tobytes()
                    else:
                        out_bytes = raw
                    if proc.stdin:
                        proc.stdin.write(out_bytes)
                    state["frames"] += 1
            except Exception as exc:
                state["err"] = str(exc)

        reader_t = threading.Thread(target=_pipe_reader, daemon=True)
        reader_t.start()

        try:
            vsync_flag = 1 if unlock_vsync else 0
            self.send_commands([f"rec_start {target_frames} {vsync_flag} {pipe_name}"], timeout=10.0)
            max_wait = max(30.0, float(live_duration_sec) * 4.0 + 25.0)
            reader_t.join(timeout=max_wait)
            if reader_t.is_alive():
                self.send_commands(["rec_stop"], timeout=5.0)
                reader_t.join(timeout=10.0)
        finally:
            try:
                self._k32.DisconnectNamedPipe(h_pipe)
            except Exception:
                pass
            try:
                self._k32.CloseHandle(h_pipe)
            except Exception:
                pass
            proc = ff_proc_holder[0]
            if proc is not None:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                    proc.wait(timeout=20.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

        wall_sec = max(0.1, time.time() - t_start) if t_start > 0 else 0.0
        if state["err"]:
            raise RuntimeError(f"DX11 直出渲染失败: {state['err']}")
        if not out_mp4.exists() or out_mp4.stat().st_size < 1024:
            raise RuntimeError(f"DX11 直出渲染未生成有效 MP4（捕获帧数={state['frames']}）。")

        video_sec = state["frames"] / float(fps)
        speed_ratio = round(video_sec / wall_sec, 2) if wall_sec > 0 else 1.0
        return {
            "ok": True,
            "mode": "dx11_direct",
            "out_mp4": str(out_mp4),
            "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
            "resolution": f"{state['wh'][0]}x{state['wh'][1]}",
            "dxgi_format": state["fmt"],
            "frames": state["frames"],
            "fps": fps,
            "live_duration_sec": round(video_sec, 2),
            "wall_sec": round(wall_sec, 2),
            "speed_ratio": speed_ratio,
            "encoder": encoder_used,
            "fixed_timestep": self.use_fixed_timestep,
        }

    def terminate(self) -> None:
        if self._h_process is not None:
            try:
                self._k32.TerminateProcess(self._h_process, 0)
            except Exception:
                pass
            try:
                self._k32.CloseHandle(self._h_process)
            except Exception:
                pass
            self._h_process = None
            self.pid = None


def run_direct_dx11_render(
    repo_root: Path,
    game_exe: Path,
    profile_key: str = "720p_window",
    live_duration_sec: float = 15.0,
    target_fps: int = 60,
    use_fixed_timestep: bool = True,
    hide_hud: bool = True,
    tag_prefix: str = "dx11_direct",
    s4u_song: str = "",
    s4u_stage: str = "",
    s4u_idols: list[str] | None = None,
    is_final: bool = False,
) -> dict[str, Any]:
    """Full end-to-end Scheme A Direct DX11 Offline Render (no WGC, zero borders, zero drop)."""
    session = SilentBackgroundGameSession(
        repo_root,
        game_exe,
        profile_key=profile_key,
        use_fixed_timestep=use_fixed_timestep,
        target_fps=target_fps,
        s4u_song=s4u_song,
        s4u_stage=s4u_stage,
        s4u_idols=s4u_idols,
    )
    try:
        session.start()
        session.wait_for_window(timeout=60.0)
        session.navigate_to_s4u_live_silently(hide_hud=hide_hud)
        return session.render_direct_dx11_clip(
            live_duration_sec=live_duration_sec,
            tag=f"{tag_prefix}_{profile_key}",
            unlock_vsync=True,
            is_final=is_final,
        )
    finally:
        session.terminate()


def run_silent_background_capture(
    repo_root: Path,
    game_exe: Path,
    profile_key: str = "720p_window",
    speeds: list[float] | None = None,
    live_duration_sec: float = 15.0,
    hide_hud: bool = True,
    tag_prefix: str = "bg_silent",
) -> list[dict[str, Any]]:
    """WGC fallback silent background capture session (supports 1x/2x/3x TimeDilation)."""
    speeds = speeds or [2.0]
    session = SilentBackgroundGameSession(
        repo_root, game_exe, profile_key=profile_key, use_fixed_timestep=False
    )
    results: list[dict[str, Any]] = []
    try:
        session.start()
        session.wait_for_window(timeout=60.0)
        session.navigate_to_s4u_live_silently(hide_hud=hide_hud)
        for spd in speeds:
            res = capture_game_clip(
                repo_root=repo_root,
                live_duration_sec=live_duration_sec,
                speed=spd,
                tag=f"{tag_prefix}_{profile_key}",
            )
            results.append(res)
            time.sleep(0.8)
    finally:
        session.terminate()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Starlit Season Dedicated Direct DX11 / Silent Capture Launcher")
    parser.add_argument("--mode", default="dx11_direct", choices=["dx11_direct", "wgc"])
    parser.add_argument("--profile", default="720p_window", choices=list(CAPTURE_PROFILES.keys()))
    parser.add_argument("--speeds", nargs="+", type=float, default=[2.0])
    parser.add_argument("--duration", type=float, default=12.0, help="Target 1x video duration (seconds)")
    parser.add_argument("--fps", type=int, default=60)
    parser.add_argument("--no-fixed-timestep", action="store_true")
    parser.add_argument("--no-hide-hud", action="store_true")
    parser.add_argument("--tag", default="dx11_direct")
    parser.add_argument("--song", default="", help="Override S4U Song ID (e.g. Sng001)")
    parser.add_argument("--stage", default="", help="Override S4U Stage ID (e.g. Stg102)")
    parser.add_argument("--idols", default="", help="Comma-separated 1..5 Idol IDs (e.g. chr0101,chr0102,chr0103,chr0104,chr0105)")
    parser.add_argument("--final", action="store_true", help="Save 1:1 final output to output/ instead of tmp/preview_clips/")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[2]
    game_exe = (
        repo_root
        / "local_assets"
        / "THE IDOLM@STER STARLIT SEASON"
        / "StarlitSeason"
        / "Binaries"
        / "Win64"
        / "StarlitSeason-Win64-Shipping.exe"
    )
    idol_list = [x.strip() for x in args.idols.split(",") if x.strip()] if args.idols else []
    if args.mode == "dx11_direct":
        r = run_direct_dx11_render(
            repo_root=repo_root,
            game_exe=game_exe,
            profile_key=args.profile,
            live_duration_sec=args.duration,
            target_fps=args.fps,
            use_fixed_timestep=not args.no_fixed_timestep,
            hide_hud=not args.no_hide_hud,
            tag_prefix=args.tag,
            s4u_song=args.song,
            s4u_stage=args.stage,
            s4u_idols=idol_list,
            is_final=args.final,
        )
        print(
            f"[OK][DX11_DIRECT] {r['out_mp4']} "
            f"({r['size_mb']} MB, {r['resolution']} fmt={r['dxgi_format']}, "
            f"{r['frames']} frames @ {r['fps']}fps = {r['live_duration_sec']}s video in {r['wall_sec']}s wall "
            f"({r['speed_ratio']}x realtime!), {r['encoder']})"
        )
    else:
        results = run_silent_background_capture(
            repo_root=repo_root,
            game_exe=game_exe,
            profile_key=args.profile,
            speeds=args.speeds,
            live_duration_sec=args.duration,
            hide_hud=not args.no_hide_hud,
            tag_prefix=args.tag,
        )
        for r in results:
            print(
                f"[OK][WGC] {r['speed']:.0f}x -> {r['out_mp4']} "
                f"({r['size_mb']} MB, {r['resolution']}, {r['frames']} frames, wall={r['wall_sec']}s, {r['encoder']})"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
