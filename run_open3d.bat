@echo off
cd /d "%~dp0"
set PYTHONPATH=D:\o3d_link
".venv-open3d\Scripts\python.exe" view_open3d.py %*
