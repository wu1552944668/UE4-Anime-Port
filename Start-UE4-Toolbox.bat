@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================================
echo   UE4-Anime-Port 3D Maker (Starlit Season)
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

set "URL=http://127.0.0.1:8765"
echo [INFO] Starting Maker backend at %URL% ...

:: Launch frameless desktop app window via Edge or Chrome after 1.5s delay
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" (
    start "" cmd /c "timeout /t 1 /nobreak >nul && start \"\" \"%EDGE%\" --app=%URL% --window-size=1400,860"
) else (
    start "" cmd /c "timeout /t 1 /nobreak >nul && start \"\" %URL%"
)

python -m tools.ue4_mod_cli toolbox --config ue4port.config.json --port 8765
if errorlevel 1 (
    echo [ERROR] Maker exited with an error.
    pause
)
endlocal
