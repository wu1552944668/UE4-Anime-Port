"""Dedicated Silent Background Capture Launcher for Starlit Season.

Launches `StarlitSeason-Win64-Shipping.exe` in a dedicated recording session with
`starlit_bg_capture_hook.dll` injected BEFORE the main thread starts (`CREATE_SUSPENDED`):
  - ZERO physical mouse trap (`ClipCursor` / `SetCursorPos` / `SetCapture` hooked)
  - ZERO foreground focus steal (`SetForegroundWindow` / `ShowWindow` -> `SW_SHOWNOACTIVATE`)
  - ZERO unfocused `PAUSE` menu (spoofs foreground/focus + swallows `WM_KILLFOCUS` / `WM_ACTIVATE(WA_INACTIVE)`)
  - ZERO physical keyboard/mouse interference (all navigation via virtual messages inside the game process)
  - Normal gameplay (`🚀 实机`) NEVER injects this DLL.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tools.ue4_mod_cli.video_capture import (
    CAPTURE_PROFILES,
    capture_game_clip,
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
INFINITE = 0xFFFFFFFF
STARTF_USESHOWWINDOW = 0x00000001
SW_SHOWNOACTIVATE = 4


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


class SilentBackgroundGameSession:
    """Manages a single dedicated background-capture game instance with guaranteed cleanup."""

    def __init__(
        self,
        repo_root: Path,
        game_exe: Path,
        profile_key: str = "720p_window",
    ) -> None:
        self.repo_root = repo_root
        self.game_exe = game_exe
        self.profile_key = profile_key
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

        # Clean stale IPC files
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
        )

        cmdline = f'"{self.game_exe}" ' + " ".join(prof["args"])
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
            # Inject starlit_bg_capture_hook.dll while main thread is suspended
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

            # Resume main game thread (now fully hooked!)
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

    def navigate_to_s4u_live_silently(self, hide_hud: bool = True) -> None:
        """Navigate Title -> TOP MENU -> STAGE FOR YOU! -> LIVE -> START -> (Space hide HUD)
        with ZERO physical mouse movement and ZERO window focus steal.
        """
        # Wait for Unreal title screen logos to settle
        time.sleep(16.0)
        # 1. Title Screen: click center
        self.send_commands(["push_back", "click 0.50 0.55"])
        time.sleep(4.5)

        # 2. TOP MENU: exact client-area center of 'STAGE FOR YOU!' (rx=0.27, ry=0.450)
        self.send_commands(["dblclick 0.27 0.450"])
        time.sleep(9.0)

        # 3. S4U Menu -> '[E] LIVE >>' (click cyan circle + E key)
        self.send_commands(["dblclick 0.095 0.695", "wait 250", "key 0x45"])
        time.sleep(3.2)

        # 4. LIVE Confirm -> '[E] START >>' (click bottom-left + E key)
        self.send_commands(["dblclick 0.090 0.860", "wait 250", "key 0x45"])
        time.sleep(14.0)

        if hide_hud:
            # Press Space (0x20) inside Live to toggle Guide HUD OFF for clean MV output!
            self.send_commands(["key 0x20"])
            time.sleep(0.8)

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


def run_silent_background_capture(
    repo_root: Path,
    game_exe: Path,
    profile_key: str = "720p_window",
    speeds: list[float] | None = None,
    live_duration_sec: float = 15.0,
    hide_hud: bool = True,
    tag_prefix: str = "bg_silent",
) -> list[dict[str, Any]]:
    """Full end-to-end silent background recording session (starts, enters S4U Live, records, exits)."""
    speeds = speeds or [2.0]
    session = SilentBackgroundGameSession(repo_root, game_exe, profile_key=profile_key)
    results: list[dict[str, Any]] = []
    try:
        session.start()
        session.wait_for_window(timeout=35.0)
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
    parser = argparse.ArgumentParser(description="Starlit Season Dedicated Silent Background Capture Launcher")
    parser.add_argument("--profile", default="720p_window", choices=list(CAPTURE_PROFILES.keys()))
    parser.add_argument("--speeds", nargs="+", type=float, default=[1.0, 2.0, 3.0])
    parser.add_argument("--duration", type=float, default=12.0, help="Target 1x live duration per clip (seconds)")
    parser.add_argument("--no-hide-hud", action="store_true")
    parser.add_argument("--tag", default="bg_silent")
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
            f"[OK] {r['speed']:.0f}x -> {r['out_mp4']} "
            f"({r['size_mb']} MB, {r['resolution']}, {r['frames']} frames, wall={r['wall_sec']}s, {r['encoder']})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
