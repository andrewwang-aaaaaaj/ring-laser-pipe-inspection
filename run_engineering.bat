@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%"
call tools\engineering_python.bat run_engineering.py
if errorlevel 1 goto done
call tools\engineering_python.bat native\pack.py --out outputs_engineering\current.rscan
:done
set "code=%errorlevel%"
pause
exit /b %code%
