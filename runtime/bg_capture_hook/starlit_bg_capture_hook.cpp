// Starlit Season Dedicated Silent Background Capture Hook DLL
// Only injected when launched via the Dedicated Background Recording Launcher.
// Never loaded during normal gameplay.
//
// Features:
//  1. Zero physical mouse trap: hooks ClipCursor, SetCursorPos, ShowCursor, SetCapture.
//  2. Zero foreground focus steal: hooks SetForegroundWindow, SetActiveWindow, SetFocus,
//     and converts ShowWindow(SW_SHOW*) -> SW_SHOWNOACTIVATE.
//  3. Zero unfocused PAUSE menu: spoofs GetForegroundWindow/GetActiveWindow/GetFocus to
//     return the game HWND and swallows WM_KILLFOCUS / WM_ACTIVATE(WA_INACTIVE) / WM_ACTIVATEAPP(FALSE).
//  4. Zero physical input interference: hooks GetCursorPos / GetAsyncKeyState / GetKeyState
//     and executes virtual click/key commands from STARLIT_BG_CMD_FILE directly against the game HWND.

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <atomic>
#include <string>
#include <sstream>
#include <fstream>
#include <vector>

namespace {

std::atomic<HWND> g_gameHwnd{nullptr};
std::atomic<bool> g_stop{false};
std::atomic<bool> g_virtKeyDown[256];
std::atomic<LONG> g_virtClientX{640};
std::atomic<LONG> g_virtClientY{360};
std::atomic<HWND> g_virtCaptureHwnd{nullptr};

WNDPROC g_origWndProc = nullptr;
HANDLE g_workerThread = nullptr;
std::wstring g_cmdFilePath;
std::wstring g_ackFilePath;
std::wstring g_logFilePath;

// Original function pointers saved before IAT patching
using FnClipCursor = BOOL(WINAPI*)(const RECT*);
using FnSetCursorPos = BOOL(WINAPI*)(int, int);
using FnGetCursorPos = BOOL(WINAPI*)(LPPOINT);
using FnShowCursor = int(WINAPI*)(BOOL);
using FnSetCapture = HWND(WINAPI*)(HWND);
using FnGetCapture = HWND(WINAPI*)();
using FnGetForegroundWindow = HWND(WINAPI*)();
using FnGetActiveWindow = HWND(WINAPI*)();
using FnGetFocus = HWND(WINAPI*)();
using FnSetForegroundWindow = BOOL(WINAPI*)(HWND);
using FnSetActiveWindow = HWND(WINAPI*)(HWND);
using FnSetFocus = HWND(WINAPI*)(HWND);
using FnShowWindow = BOOL(WINAPI*)(HWND, int);
using FnGetAsyncKeyState = SHORT(WINAPI*)(int);
using FnGetKeyState = SHORT(WINAPI*)(int);
using FnWindowFromPoint = HWND(WINAPI*)(POINT);

FnClipCursor g_origClipCursor = nullptr;
FnSetCursorPos g_origSetCursorPos = nullptr;
FnGetCursorPos g_origGetCursorPos = nullptr;
FnShowCursor g_origShowCursor = nullptr;
FnSetCapture g_origSetCapture = nullptr;
FnGetCapture g_origGetCapture = nullptr;
FnGetForegroundWindow g_origGetForegroundWindow = nullptr;
FnGetActiveWindow g_origGetActiveWindow = nullptr;
FnGetFocus g_origGetFocus = nullptr;
FnSetForegroundWindow g_origSetForegroundWindow = nullptr;
FnSetActiveWindow g_origSetActiveWindow = nullptr;
FnSetFocus g_origSetFocus = nullptr;
FnShowWindow g_origShowWindow = nullptr;
FnGetAsyncKeyState g_origGetAsyncKeyState = nullptr;
FnGetKeyState g_origGetKeyState = nullptr;
FnWindowFromPoint g_origWindowFromPoint = nullptr;

void LogMsg(const char* msg) {
    if (g_logFilePath.empty()) return;
    FILE* f = _wfopen(g_logFilePath.c_str(), L"a");
    if (!f) return;
    DWORD tick = GetTickCount();
    fprintf(f, "[%lu] %s\n", static_cast<unsigned long>(tick), msg);
    fclose(f);
}

// ---------------- Hooked USER32 APIs ----------------

BOOL WINAPI Hook_ClipCursor(const RECT* /*lpRect*/) {
    return TRUE;
}

BOOL WINAPI Hook_SetCursorPos(int /*X*/, int /*Y*/) {
    return TRUE;
}

BOOL WINAPI Hook_GetCursorPos(LPPOINT lpPoint) {
    if (!lpPoint) return FALSE;
    HWND hwnd = g_gameHwnd.load();
    if (hwnd && IsWindow(hwnd)) {
        POINT pt{g_virtClientX.load(), g_virtClientY.load()};
        if (ClientToScreen(hwnd, &pt)) {
            *lpPoint = pt;
            return TRUE;
        }
    }
    lpPoint->x = g_virtClientX.load();
    lpPoint->y = g_virtClientY.load();
    return TRUE;
}

int WINAPI Hook_ShowCursor(BOOL /*bShow*/) {
    return 1;
}

HWND WINAPI Hook_SetCapture(HWND hWnd) {
    return g_virtCaptureHwnd.exchange(hWnd);
}

HWND WINAPI Hook_GetCapture() {
    HWND cap = g_virtCaptureHwnd.load();
    if (cap) return cap;
    return g_gameHwnd.load();
}

HWND WINAPI Hook_GetForegroundWindow() {
    HWND hwnd = g_gameHwnd.load();
    if (hwnd && IsWindow(hwnd)) return hwnd;
    return g_origGetForegroundWindow ? g_origGetForegroundWindow() : nullptr;
}

HWND WINAPI Hook_GetActiveWindow() {
    HWND hwnd = g_gameHwnd.load();
    if (hwnd && IsWindow(hwnd)) return hwnd;
    return g_origGetActiveWindow ? g_origGetActiveWindow() : nullptr;
}

HWND WINAPI Hook_GetFocus() {
    HWND hwnd = g_gameHwnd.load();
    if (hwnd && IsWindow(hwnd)) return hwnd;
    return g_origGetFocus ? g_origGetFocus() : nullptr;
}

BOOL WINAPI Hook_SetForegroundWindow(HWND /*hWnd*/) {
    return TRUE;
}

HWND WINAPI Hook_SetActiveWindow(HWND hWnd) {
    HWND hwnd = g_gameHwnd.load();
    return hwnd ? hwnd : hWnd;
}

HWND WINAPI Hook_SetFocus(HWND hWnd) {
    HWND hwnd = g_gameHwnd.load();
    return hwnd ? hwnd : hWnd;
}

BOOL WINAPI Hook_ShowWindow(HWND hWnd, int nCmdShow) {
    if (nCmdShow == SW_SHOW || nCmdShow == SW_SHOWNORMAL ||
        nCmdShow == SW_RESTORE || nCmdShow == SW_SHOWDEFAULT) {
        nCmdShow = SW_SHOWNOACTIVATE;
    }
    BOOL res = g_origShowWindow ? g_origShowWindow(hWnd, nCmdShow) : TRUE;
    // Immediately keep it at bottom of Z-order without activating
    SetWindowPos(hWnd, HWND_BOTTOM, 0, 0, 0, 0,
                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
    return res;
}

SHORT WINAPI Hook_GetAsyncKeyState(int vKey) {
    if (vKey >= 0 && vKey < 256 && g_virtKeyDown[vKey].load()) {
        return static_cast<SHORT>(0x8001);
    }
    return 0;
}

SHORT WINAPI Hook_GetKeyState(int nVirtKey) {
    if (nVirtKey >= 0 && nVirtKey < 256 && g_virtKeyDown[nVirtKey].load()) {
        return static_cast<SHORT>(0x8001);
    }
    return 0;
}

HWND WINAPI Hook_WindowFromPoint(POINT pt) {
    HWND hwnd = g_gameHwnd.load();
    if (hwnd && IsWindow(hwnd)) return hwnd;
    return g_origWindowFromPoint ? g_origWindowFromPoint(pt) : nullptr;
}

// ---------------- Subclassed Game WndProc ----------------

LRESULT CALLBACK Hook_WndProc(HWND hWnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
        case WM_KILLFOCUS:
            return 0;
        case WM_ACTIVATE:
            if (LOWORD(wParam) == WA_INACTIVE) {
                return 0;
            }
            break;
        case WM_ACTIVATEAPP:
            if (wParam == FALSE) {
                return 0;
            }
            break;
        case WM_NCACTIVATE:
            if (wParam == FALSE) {
                return TRUE;
            }
            break;
        case WM_MOUSEACTIVATE:
            return MA_NOACTIVATE;
        default:
            break;
    }
    return CallWindowProcW(g_origWndProc, hWnd, msg, wParam, lParam);
}

// ---------------- IAT Patching ----------------

bool PatchIATEntry(HMODULE hMod, const char* targetDll, const char* funcName, void* newFunc, void** outOrig) {
    if (!hMod) return false;
    auto* base = reinterpret_cast<BYTE*>(hMod);
    auto* dos = reinterpret_cast<IMAGE_DOS_HEADER*>(base);
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return false;
    auto* nt = reinterpret_cast<IMAGE_NT_HEADERS*>(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE) return false;

    auto& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress) return false;

    auto* imp = reinterpret_cast<IMAGE_IMPORT_DESCRIPTOR*>(base + dir.VirtualAddress);
    for (; imp->Name; ++imp) {
        const char* dllName = reinterpret_cast<const char*>(base + imp->Name);
        if (_stricmp(dllName, targetDll) != 0) continue;

        auto* origThunk = reinterpret_cast<IMAGE_THUNK_DATA*>(
            base + (imp->OriginalFirstThunk ? imp->OriginalFirstThunk : imp->FirstThunk));
        auto* firstThunk = reinterpret_cast<IMAGE_THUNK_DATA*>(base + imp->FirstThunk);

        for (; origThunk->u1.AddressOfData; ++origThunk, ++firstThunk) {
            if (IMAGE_SNAP_BY_ORDINAL(origThunk->u1.Ordinal)) continue;
            auto* byName = reinterpret_cast<IMAGE_IMPORT_BY_NAME*>(base + origThunk->u1.AddressOfData);
            if (strcmp(reinterpret_cast<const char*>(byName->Name), funcName) == 0) {
                DWORD oldProt = 0;
                if (VirtualProtect(&firstThunk->u1.Function, sizeof(void*), PAGE_READWRITE, &oldProt)) {
                    if (outOrig && !*outOrig) {
                        *outOrig = reinterpret_cast<void*>(firstThunk->u1.Function);
                    }
                    firstThunk->u1.Function = reinterpret_cast<ULONG_PTR>(newFunc);
                    VirtualProtect(&firstThunk->u1.Function, sizeof(void*), oldProt, &oldProt);
                    return true;
                }
            }
        }
    }
    return false;
}

void InstallIATHooks() {
    HMODULE exe = GetModuleHandleW(nullptr);
    int patched = 0;
    auto patch = [&](const char* fn, void* hook, void** orig) {
        if (PatchIATEntry(exe, "USER32.dll", fn, hook, orig)) {
            ++patched;
        }
    };
    patch("ClipCursor", reinterpret_cast<void*>(&Hook_ClipCursor), reinterpret_cast<void**>(&g_origClipCursor));
    patch("SetCursorPos", reinterpret_cast<void*>(&Hook_SetCursorPos), reinterpret_cast<void**>(&g_origSetCursorPos));
    patch("GetCursorPos", reinterpret_cast<void*>(&Hook_GetCursorPos), reinterpret_cast<void**>(&g_origGetCursorPos));
    patch("ShowCursor", reinterpret_cast<void*>(&Hook_ShowCursor), reinterpret_cast<void**>(&g_origShowCursor));
    patch("SetCapture", reinterpret_cast<void*>(&Hook_SetCapture), reinterpret_cast<void**>(&g_origSetCapture));
    patch("GetCapture", reinterpret_cast<void*>(&Hook_GetCapture), reinterpret_cast<void**>(&g_origGetCapture));
    patch("GetForegroundWindow", reinterpret_cast<void*>(&Hook_GetForegroundWindow), reinterpret_cast<void**>(&g_origGetForegroundWindow));
    patch("GetActiveWindow", reinterpret_cast<void*>(&Hook_GetActiveWindow), reinterpret_cast<void**>(&g_origGetActiveWindow));
    patch("GetFocus", reinterpret_cast<void*>(&Hook_GetFocus), reinterpret_cast<void**>(&g_origGetFocus));
    patch("SetForegroundWindow", reinterpret_cast<void*>(&Hook_SetForegroundWindow), reinterpret_cast<void**>(&g_origSetForegroundWindow));
    patch("SetActiveWindow", reinterpret_cast<void*>(&Hook_SetActiveWindow), reinterpret_cast<void**>(&g_origSetActiveWindow));
    patch("SetFocus", reinterpret_cast<void*>(&Hook_SetFocus), reinterpret_cast<void**>(&g_origSetFocus));
    patch("ShowWindow", reinterpret_cast<void*>(&Hook_ShowWindow), reinterpret_cast<void**>(&g_origShowWindow));
    patch("GetAsyncKeyState", reinterpret_cast<void*>(&Hook_GetAsyncKeyState), reinterpret_cast<void**>(&g_origGetAsyncKeyState));
    patch("GetKeyState", reinterpret_cast<void*>(&Hook_GetKeyState), reinterpret_cast<void**>(&g_origGetKeyState));
    patch("WindowFromPoint", reinterpret_cast<void*>(&Hook_WindowFromPoint), reinterpret_cast<void**>(&g_origWindowFromPoint));

    char buf[128];
    snprintf(buf, sizeof(buf), "IAT hooks installed: %d/16", patched);
    LogMsg(buf);
}

// ---------------- Window Discovery & Virtual Input ----------------

struct FindCtx {
    DWORD pid;
    HWND found;
};

BOOL CALLBACK EnumGameWinProc(HWND hWnd, LPARAM lParam) {
    auto* ctx = reinterpret_cast<FindCtx*>(lParam);
    DWORD pid = 0;
    GetWindowThreadProcessId(hWnd, &pid);
    if (pid != ctx->pid) return TRUE;
    if (!IsWindowVisible(hWnd)) return TRUE;

    wchar_t cls[128] = {0};
    GetClassNameW(hWnd, cls, 127);
    if (wcscmp(cls, L"UnrealWindow") == 0) {
        ctx->found = hWnd;
        return FALSE;
    }
    wchar_t title[256] = {0};
    GetWindowTextW(hWnd, title, 255);
    if (wcsstr(title, L"STARLIT SEASON") != nullptr) {
        ctx->found = hWnd;
        return FALSE;
    }
    return TRUE;
}

HWND FindMainGameWindow() {
    FindCtx ctx{GetCurrentProcessId(), nullptr};
    EnumWindows(EnumGameWinProc, reinterpret_cast<LPARAM>(&ctx));
    return ctx.found;
}

void DoVirtualClick(HWND hwnd, double rx, double ry) {
    RECT rc{0, 0, 1280, 720};
    GetClientRect(hwnd, &rc);
    LONG cx = static_cast<LONG>((rc.right - rc.left) * rx);
    LONG cy = static_cast<LONG>((rc.bottom - rc.top) * ry);
    g_virtClientX.store(cx);
    g_virtClientY.store(cy);

    LPARAM lp = MAKELPARAM(cx, cy);
    PostMessageW(hwnd, WM_MOUSEMOVE, 0, lp);
    Sleep(45);
    g_virtKeyDown[VK_LBUTTON].store(true);
    PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lp);
    Sleep(65);
    g_virtKeyDown[VK_LBUTTON].store(false);
    PostMessageW(hwnd, WM_LBUTTONUP, 0, lp);
    Sleep(70);
}

void DoVirtualKey(HWND hwnd, int vk) {
    if (vk <= 0 || vk >= 256) return;
    UINT scan = MapVirtualKeyW(static_cast<UINT>(vk), MAPVK_VK_TO_VSC);
    bool isExt = (vk == VK_UP || vk == VK_DOWN || vk == VK_LEFT || vk == VK_RIGHT ||
                  vk == VK_HOME || vk == VK_END || vk == VK_PRIOR || vk == VK_NEXT ||
                  vk == VK_INSERT || vk == VK_DELETE);
    LPARAM extBit = isExt ? (1LL << 24) : 0;
    LPARAM downLp = 1 | (static_cast<LPARAM>(scan) << 16) | extBit;
    LPARAM upLp = 1 | (static_cast<LPARAM>(scan) << 16) | extBit | (1LL << 30) | (1LL << 31);

    g_virtKeyDown[vk].store(true);
    PostMessageW(hwnd, WM_KEYDOWN, static_cast<WPARAM>(vk), downLp);
    Sleep(95);
    g_virtKeyDown[vk].store(false);
    PostMessageW(hwnd, WM_KEYUP, static_cast<WPARAM>(vk), upLp);
    Sleep(85);
}

void ProcessCommandFile(HWND hwnd) {
    if (g_cmdFilePath.empty()) return;
    if (GetFileAttributesW(g_cmdFilePath.c_str()) == INVALID_FILE_ATTRIBUTES) return;

    std::ifstream ifs(g_cmdFilePath);
    if (!ifs.is_open()) return;
    std::vector<std::string> lines;
    std::string line;
    while (std::getline(ifs, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (!line.empty()) lines.push_back(line);
    }
    ifs.close();
    DeleteFileW(g_cmdFilePath.c_str());

    std::string seq = "0";
    // Ensure UE4 Slate believes the app is active before dispatching virtual input
    PostMessageW(hwnd, WM_ACTIVATEAPP, TRUE, 0);
    PostMessageW(hwnd, WM_ACTIVATE, WA_ACTIVE, 0);
    PostMessageW(hwnd, WM_SETFOCUS, 0, 0);
    Sleep(40);
    for (const auto& cmd : lines) {
        std::istringstream iss(cmd);
        std::string op;
        iss >> op;
        if (op == "seq") {
            iss >> seq;
        } else if (op == "click") {
            double rx = 0.5, ry = 0.5;
            iss >> rx >> ry;
            DoVirtualClick(hwnd, rx, ry);
            char buf[128];
            snprintf(buf, sizeof(buf), "Executed virtual click (%.3f, %.3f)", rx, ry);
            LogMsg(buf);
        } else if (op == "dblclick") {
            double rx = 0.5, ry = 0.5;
            iss >> rx >> ry;
            DoVirtualClick(hwnd, rx, ry);
            Sleep(130);
            DoVirtualClick(hwnd, rx, ry);
            char buf[128];
            snprintf(buf, sizeof(buf), "Executed virtual dblclick (%.3f, %.3f)", rx, ry);
            LogMsg(buf);
        } else if (op == "key") {
            std::string vkStr;
            iss >> vkStr;
            int vk = static_cast<int>(strtol(vkStr.c_str(), nullptr, 0));
            DoVirtualKey(hwnd, vk);
            char buf[128];
            snprintf(buf, sizeof(buf), "Executed virtual key 0x%X", vk);
            LogMsg(buf);
        } else if (op == "wait") {
            int ms = 100;
            iss >> ms;
            if (ms > 0 && ms <= 30000) Sleep(static_cast<DWORD>(ms));
        } else if (op == "push_back") {
            SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
            LogMsg("Pushed game window to HWND_BOTTOM");
        }
    }

    if (!g_ackFilePath.empty()) {
        std::ofstream ofs(g_ackFilePath, std::ios::trunc);
        if (ofs.is_open()) {
            ofs << "done=" << seq << "\n";
        }
    }
}

DWORD WINAPI WorkerMain(LPVOID /*param*/) {
    LogMsg("Background capture hook worker started");
    bool subclassed = false;

    while (!g_stop.load()) {
        HWND hwnd = g_gameHwnd.load();
        if (!hwnd || !IsWindow(hwnd)) {
            hwnd = FindMainGameWindow();
            if (hwnd) {
                g_gameHwnd.store(hwnd);
                char buf[128];
                snprintf(buf, sizeof(buf), "Discovered game HWND=0x%p", static_cast<void*>(hwnd));
                LogMsg(buf);
            }
        }

        if (hwnd && !subclassed) {
            LONG_PTR prev = SetWindowLongPtrW(hwnd, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(&Hook_WndProc));
            if (prev) {
                g_origWndProc = reinterpret_cast<WNDPROC>(prev);
                subclassed = true;
                LogMsg("Subclassed game WndProc (swallowing focus-loss / PAUSE)");
                // Keep window behind user's foreground windows and tell UE4 it is active
                SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
                PostMessageW(hwnd, WM_ACTIVATEAPP, TRUE, 0);
                PostMessageW(hwnd, WM_ACTIVATE, WA_ACTIVE, 0);
                PostMessageW(hwnd, WM_SETFOCUS, 0, 0);
            }
        }

        if (hwnd && subclassed) {
            ProcessCommandFile(hwnd);
        }

        Sleep(100);
    }
    return 0;
}

void InitPathsFromEnv() {
    wchar_t buf[MAX_PATH] = {0};
    if (GetEnvironmentVariableW(L"STARLIT_BG_CMD_FILE", buf, MAX_PATH) > 0) {
        g_cmdFilePath = buf;
    }
    if (GetEnvironmentVariableW(L"STARLIT_BG_ACK_FILE", buf, MAX_PATH) > 0) {
        g_ackFilePath = buf;
    }
    if (GetEnvironmentVariableW(L"STARLIT_BG_LOG_FILE", buf, MAX_PATH) > 0) {
        g_logFilePath = buf;
    }
}

}  // namespace

BOOL APIENTRY DllMain(HMODULE hModule, DWORD ul_reason_for_call, LPVOID /*lpReserved*/) {
    if (ul_reason_for_call == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
        for (int i = 0; i < 256; ++i) g_virtKeyDown[i].store(false);
        InitPathsFromEnv();
        InstallIATHooks();
        g_workerThread = CreateThread(nullptr, 0, WorkerMain, nullptr, 0, nullptr);
    } else if (ul_reason_for_call == DLL_PROCESS_DETACH) {
        g_stop.store(true);
        if (g_workerThread) {
            CloseHandle(g_workerThread);
            g_workerThread = nullptr;
        }
    }
    return TRUE;
}
