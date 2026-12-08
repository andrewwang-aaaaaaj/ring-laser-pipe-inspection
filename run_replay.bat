@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=%CD%
echo Starting engineering replay console at http://127.0.0.1:8050/?v=33
echo If the page is blank, close the old tab first, then open the URL above.
"%~dp0.venv-open3d\Scripts\python.exe" -u "%~dp0src\engineering\replay_app.py"
pause
