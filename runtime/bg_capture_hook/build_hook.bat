@echo off
setlocal
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1

set OUT_DIR=%~dp0..\..\local_assets\tools\bg_capture
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

cl /nologo /O2 /LD /EHsc /MT /W3 /D_CRT_SECURE_NO_WARNINGS "%~dp0starlit_bg_capture_hook.cpp" ^
  /Fe:"%OUT_DIR%\starlit_bg_capture_hook.dll" ^
  /Fo:"%OUT_DIR%\starlit_bg_capture_hook.obj" ^
  user32.lib d3d11.lib dxgi.lib

if errorlevel 1 exit /b 1
del /q "%OUT_DIR%\starlit_bg_capture_hook.obj" "%OUT_DIR%\starlit_bg_capture_hook.exp" "%OUT_DIR%\starlit_bg_capture_hook.lib" 2>nul
echo Built: %OUT_DIR%\starlit_bg_capture_hook.dll
