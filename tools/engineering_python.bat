@echo off
setlocal
if defined PIPE_SIM_PYTHON goto run
set "PIPE_SIM_PYTHON=%~dp0..\.venv-sim\Scripts\python.exe"
if exist "%PIPE_SIM_PYTHON%" goto run
set "PIPE_SIM_PYTHON=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if exist "%PIPE_SIM_PYTHON%" goto run
set "PIPE_SIM_PYTHON=python"
:run
"%PIPE_SIM_PYTHON%" -c "import numpy, PIL" >nul 2>&1
if errorlevel 1 (
  echo Set PIPE_SIM_PYTHON to a python.exe with numpy and Pillow.
  exit /b 1
)
"%PIPE_SIM_PYTHON%" %*
exit /b %errorlevel%
