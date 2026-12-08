@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=%CD%
echo Building engineering dataset and running inspection...
"C:\Users\wanga\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" "%~dp0run_engineering.py"
pause
