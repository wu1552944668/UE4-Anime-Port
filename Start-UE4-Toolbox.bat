@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo   UE4-Anime-Port Studio (Native Qt6 + OpenGL 3D Maker)
echo ============================================================

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH. Please install Python 3.10+.
    pause
    exit /b 1
)

if not exist "ue4port.config.json" (
    if exist "ue4port.config.example.json" (
        copy /Y "ue4port.config.example.json" "ue4port.config.json" >nul
    )
)

echo [INFO] Launching Native Qt6 + OpenGL 3D Studio...
python -m tools.desktop_app --config ue4port.config.json
if errorlevel 1 (
    echo [ERROR] Studio exited with an error.
    pause
)
endlocal
