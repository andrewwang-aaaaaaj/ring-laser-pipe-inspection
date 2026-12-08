@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=%CD%
"C:\Users\wanga\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" -m src.engineering.benchmark --trials 50
pause
