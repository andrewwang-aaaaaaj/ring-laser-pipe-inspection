@echo off
setlocal
if not exist "%~dp0..\3D scaner.exe" (
  echo 3D scaner.exe not found. Run build_3d_scaner.bat first.
  pause
  exit /b 1
)
start "" "%~dp0..\3D scaner.exe"
