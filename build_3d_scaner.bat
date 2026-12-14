@echo off
setlocal
where.exe pwsh.exe >nul 2>&1
if errorlevel 1 (
  echo Building requires PowerShell 7 on PATH.
  pause
  exit /b 1
)
pwsh.exe -NoProfile -File "%~dp0native\build.ps1" %*
set "code=%errorlevel%"
if not "%code%"=="0" pause
exit /b %code%
