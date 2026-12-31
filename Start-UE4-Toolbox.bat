@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo   UE4-Anime-Port Toolbox (Starlit Season Mod Manager & Studio)
echo ============================================================

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH. Please install Python 3.10+.
    pause
    exit /b 1
)

if not exist "ue4port.config.json" (
    if exist "ue4port.config.example.json" (
        echo [INFO] ue4port.config.json not found, copying from ue4port.config.example.json...
        copy /Y "ue4port.config.example.json" "ue4port.config.json" >nul
    )
)

echo [INFO] Starting local Web Toolbox at http://127.0.0.1:8765 ...
echo [INFO] Close this window or press Ctrl+C to stop the server.
python -m tools.ue4_mod_cli toolbox --config ue4port.config.json --port 8765 --open
if errorlevel 1 (
    echo [ERROR] Toolbox exited with an error.
    pause
)
endlocal
