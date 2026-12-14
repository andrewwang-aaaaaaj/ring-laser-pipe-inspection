@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%"
call tools\engineering_python.bat -m src.engineering.benchmark --trials 50
if errorlevel 1 goto done
if not exist "outputs_engineering\inspection\ui_data.json" goto done
call tools\engineering_python.bat native\pack.py --out outputs_engineering\current.rscan
:done
set "code=%errorlevel%"
pause
exit /b %code%
